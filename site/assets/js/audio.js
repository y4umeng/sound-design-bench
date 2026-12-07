// Shared Web Audio transport, Pd-array-style waveform views and spectrograms.

const SR = 48000;
let ctx = null;
let master = null;
let analyser = null;
const bufferCache = new Map();
const transportListeners = new Set();
let current = null; // { kind, id, buffer?, t0, duration, stop() }

/** Lazily create the single 48 kHz AudioContext (must follow a user gesture). */
export function audio() {
  if (!ctx) {
    ctx = new AudioContext({ sampleRate: SR, latencyHint: 'interactive' });
    master = ctx.createGain();
    master.gain.value = 0.9;
    analyser = ctx.createAnalyser();
    analyser.fftSize = 2048;
    master.connect(analyser);
    analyser.connect(ctx.destination);
  }
  if (ctx.state === 'suspended') ctx.resume();
  return { ctx, master, analyser };
}

export function hasAudio() {
  return !!ctx;
}

/** Decode a clip once (decoded at 48 kHz on an OfflineAudioContext; no gesture needed). */
export function loadBuffer(url) {
  if (!bufferCache.has(url)) {
    bufferCache.set(
      url,
      fetch(url)
        .then((r) => {
          if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
          return r.arrayBuffer();
        })
        .then((ab) => new OfflineAudioContext(2, 1, SR).decodeAudioData(ab)),
    );
  }
  return bufferCache.get(url);
}

export function onTransport(cb) {
  transportListeners.add(cb);
  return () => transportListeners.delete(cb);
}
function emit() {
  for (const cb of transportListeners) cb(current);
}

export function nowPlaying() {
  return current;
}

/** Position (seconds) of the current transport, or null. */
export function position() {
  if (!current || !ctx) return null;
  return ctx.currentTime - current.t0;
}

export function stopAll() {
  if (current) {
    const c = current;
    current = null;
    try {
      c.stop();
    } catch {
      /* already stopped */
    }
    emit();
  }
}

/** Play a decoded buffer through the master bus. `id` identifies the source view(s). */
export function playBuffer(buffer, id, offset = 0) {
  const { ctx: ac, master: out } = audio();
  stopAll();
  const src = ac.createBufferSource();
  src.buffer = buffer;
  src.connect(out);
  const t = ac.currentTime + 0.01;
  src.start(t, Math.max(0, Math.min(offset, buffer.duration - 0.01)));
  const entry = {
    kind: 'buffer',
    id,
    t0: t - offset,
    duration: buffer.duration,
    stop: () => src.stop(),
  };
  src.onended = () => {
    if (current === entry) {
      current = null;
      emit();
    }
  };
  current = entry;
  emit();
  return entry;
}

/** Register an externally driven source (the live libpd patch) with the transport. */
export function claimTransport(id, duration, stop) {
  const { ctx: ac } = audio();
  stopAll();
  current = { kind: 'live', id, t0: ac.currentTime, duration, stop };
  emit();
  return current;
}

export function releaseTransport(entry) {
  if (current === entry) {
    current = null;
    emit();
  }
}

// ---------------------------------------------------------------- views

function setupCanvas(canvas) {
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, Math.round(canvas.clientWidth * dpr));
  const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  const g = canvas.getContext('2d');
  return { g, w, h, dpr };
}

/** Stereo min/max waveform drawn like two stacked Pd arrays. */
export function drawWave(canvas, buffer) {
  const { g, w, h, dpr } = setupCanvas(canvas);
  g.fillStyle = '#fff';
  g.fillRect(0, 0, w, h);
  const chans = Math.min(2, buffer.numberOfChannels);
  const laneH = h / chans;
  g.fillStyle = '#000';
  for (let c = 0; c < chans; c++) {
    const data = buffer.getChannelData(c);
    const mid = laneH * c + laneH / 2;
    const amp = laneH / 2 - 2 * dpr;
    const per = data.length / w;
    for (let x = 0; x < w; x++) {
      let lo = 1;
      let hi = -1;
      const s0 = Math.floor(x * per);
      const s1 = Math.min(data.length, Math.floor((x + 1) * per));
      for (let i = s0; i < s1; i++) {
        const v = data[i];
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
      if (hi < lo) continue;
      const y1 = mid - hi * amp;
      const y2 = mid - lo * amp;
      g.fillRect(x, y1, 1, Math.max(dpr, y2 - y1));
    }
    if (c > 0) {
      g.fillStyle = '#c9c9c9';
      g.fillRect(0, Math.round(laneH * c), w, Math.max(1, Math.round(dpr * 0.5)));
      g.fillStyle = '#000';
    }
  }
  g.font = `${10 * dpr}px 'DejaVu Sans Mono', monospace`;
  g.fillStyle = '#6e6e6e';
  if (chans === 2) {
    g.fillText('L', w - 10 * dpr, 12 * dpr);
    g.fillText('R', w - 10 * dpr, laneH + 12 * dpr);
  }
}

// ---- FFT / spectrogram

function fftInPlace(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wr = Math.cos(ang);
    const wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1;
      let ci = 0;
      for (let j = 0; j < len / 2; j++) {
        const a = i + j;
        const b = a + len / 2;
        const xr = re[b] * cr - im[b] * ci;
        const xi = re[b] * ci + im[b] * cr;
        re[b] = re[a] - xr;
        im[b] = im[a] - xi;
        re[a] += xr;
        im[a] += xi;
        const t = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = t;
      }
    }
  }
}

const specCache = new WeakMap();

/** Magnitude spectrogram (dB) of the mono mix: {frames, bins, data, max, sr, fft}. */
export function spectrogram(buffer, fft = 2048, hop = 256) {
  if (specCache.has(buffer)) return specCache.get(buffer);
  const n = buffer.length;
  const mono = new Float32Array(n);
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const d = buffer.getChannelData(c);
    for (let i = 0; i < n; i++) mono[i] += d[i] / buffer.numberOfChannels;
  }
  const win = new Float32Array(fft);
  for (let i = 0; i < fft; i++) win[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / fft);
  const bins = fft / 2;
  const frames = Math.max(1, Math.floor((n - fft) / hop) + 1);
  const data = new Float32Array(frames * bins);
  const re = new Float32Array(fft);
  const im = new Float32Array(fft);
  let max = -Infinity;
  for (let f = 0; f < frames; f++) {
    const off = f * hop;
    for (let i = 0; i < fft; i++) {
      re[i] = (mono[off + i] || 0) * win[i];
      im[i] = 0;
    }
    fftInPlace(re, im);
    for (let b = 0; b < bins; b++) {
      const db = 10 * Math.log10(re[b] * re[b] + im[b] * im[b] + 1e-12);
      data[f * bins + b] = db;
      if (db > max) max = db;
    }
  }
  const out = { frames, bins, data, max, sr: buffer.sampleRate, fft, hop, duration: buffer.duration };
  specCache.set(buffer, out);
  return out;
}

/**
 * Draw a log-frequency monochrome spectrogram (ink on paper). `refMax` lets two
 * spectrograms share one dB reference so loudness differences stay visible.
 */
export function drawSpec(canvas, spec, refMax = spec.max, { fmin = 30, fmax = 20000, range = 80 } = {}) {
  const { g, w, h, dpr } = setupCanvas(canvas);
  const img = g.createImageData(w, h);
  const binHz = spec.sr / spec.fft;
  const rowBin = new Float32Array(h);
  for (let y = 0; y < h; y++) {
    const f = fmin * Math.pow(fmax / fmin, 1 - y / (h - 1));
    rowBin[y] = Math.min(spec.bins - 1, f / binHz);
  }
  for (let x = 0; x < w; x++) {
    const fr = Math.min(spec.frames - 1, Math.floor((x / w) * spec.frames));
    const base = fr * spec.bins;
    for (let y = 0; y < h; y++) {
      const b = rowBin[y];
      const b0 = Math.floor(b);
      const t = b - b0;
      const db = spec.data[base + b0] * (1 - t) + spec.data[base + Math.min(spec.bins - 1, b0 + 1)] * t;
      let v = (db - (refMax - range)) / range;
      v = v < 0 ? 0 : v > 1 ? 1 : v;
      const ink = Math.round(255 * (1 - Math.pow(v, 1.15)));
      const i = (y * w + x) * 4;
      img.data[i] = ink;
      img.data[i + 1] = ink;
      img.data[i + 2] = ink;
      img.data[i + 3] = 255;
    }
  }
  g.putImageData(img, 0, 0);
  // frequency ticks
  g.font = `${9 * dpr}px 'DejaVu Sans Mono', monospace`;
  for (const [f, lab] of [[100, '100'], [1000, '1k'], [10000, '10k']]) {
    const y = (1 - Math.log(f / fmin) / Math.log(fmax / fmin)) * (h - 1);
    g.fillStyle = 'rgba(0,0,255,0.55)';
    g.fillRect(0, Math.round(y), 5 * dpr, Math.max(1, Math.round(dpr)));
    g.fillStyle = 'rgba(255,255,255,0.8)';
    g.fillRect(w - 26 * dpr, y - 9 * dpr, 26 * dpr, 11 * dpr);
    g.fillStyle = '#6e6e6e';
    g.fillText(lab, w - 24 * dpr, y);
  }
}

/** Live oscilloscope from the master analyser, drawn like a Pd array. */
export function startScope(canvas) {
  let raf = 0;
  const buf = new Float32Array(2048);
  const frame = () => {
    raf = requestAnimationFrame(frame);
    const { g, w, h, dpr } = setupCanvas(canvas);
    g.fillStyle = '#fff';
    g.fillRect(0, 0, w, h);
    g.strokeStyle = '#000';
    g.lineWidth = dpr;
    g.beginPath();
    if (analyser && current) {
      analyser.getFloatTimeDomainData(buf);
      for (let x = 0; x < w; x++) {
        const v = buf[Math.floor((x / w) * buf.length)];
        const y = h / 2 - v * (h / 2 - 2 * dpr);
        if (x === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
    } else {
      g.moveTo(0, h / 2);
      g.lineTo(w, h / 2);
    }
    g.stroke();
  };
  frame();
  return () => cancelAnimationFrame(raf);
}

/**
 * A clickable Pd-array style graph bound to a transport id. Clicking seeks/plays,
 * the playhead follows whichever source claims one of `ids`.
 */
export function attachPlayhead(graphEl, ids, getDuration) {
  const head = document.createElement('div');
  head.className = 'playhead';
  graphEl.appendChild(head);
  let raf = 0;
  const tick = () => {
    const c = nowPlaying();
    if (!c || !ids.includes(c.id)) {
      head.style.display = 'none';
      raf = 0;
      return;
    }
    const pos = position();
    const dur = getDuration() || c.duration;
    if (pos == null || pos > dur) {
      head.style.display = 'none';
    } else {
      head.style.display = 'block';
      head.style.left = `${Math.max(0, (pos / dur) * 100)}%`;
    }
    raf = requestAnimationFrame(tick);
  };
  onTransport(() => {
    if (!raf) raf = requestAnimationFrame(tick);
  });
}
