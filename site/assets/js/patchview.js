// Live, clickable Pd patch: renders the agent's submission.pd (plus a small harness
// that mirrors the verifier's driver) and runs it in the browser with libpd-wasm.

import { parsePd, injectReceivers } from './pd/parse.js';
import { renderCanvas } from './pd/canvas.js';
import { ioletSpec, iemSendReceive } from './pd/objects.js';
import { PdEngine } from './pd/runtime.js';
import { audio, claimTransport, releaseTransport, stopAll, nowPlaying } from './audio.js';
import { h } from './ui.js';

let enginePromise = null;
function engine() {
  if (!enginePromise) {
    const { ctx, master } = audio();
    enginePromise = PdEngine.create(ctx)
      .then((pd) => {
        pd.node.connect(master);
        return pd;
      })
      .catch((e) => {
        enginePromise = null;
        throw e;
      });
  }
  return enginePromise;
}

/** Harness patch shown above the submission; mirrors the verifier's _sdb_driver.pd. */
function harnessSource(durationSec) {
  const ms = Math.round(durationSec * 1000);
  return `#N canvas 0 50 520 250 12;
#X obj 24 18 bng 25 250 50 0 empty sdb_play empty 0 -8 0 12 #fcfcfc #000000 #000000;
#X text 60 22 click: reload patch \\, bang [inlet] at t=0;
#X obj 24 62 t b b;
#X msg 150 96 1 \\, 0 20 ${ms};
#X msg 300 96 0;
#X text 324 97 <- stop;
#X obj 150 128 vline~;
#X obj 24 128 submission;
#X obj 24 174 *~;
#X obj 92 174 *~;
#X obj 24 214 dac~;
#X text 214 128 render window: ${durationSec.toFixed(2)} s;
#X connect 0 0 2 0;
#X connect 2 0 7 0;
#X connect 2 1 3 0;
#X connect 3 0 6 0;
#X connect 4 0 6 0;
#X connect 7 0 8 0;
#X connect 7 1 9 0;
#X connect 6 0 8 1;
#X connect 6 0 9 1;
#X connect 8 0 10 0;
#X connect 9 0 10 1;
`;
}
const HARNESS_VLINE_INDEX = 6;

const IEM_INTERACTIVE = new Set(['bng', 'tgl', 'toggle', 'hsl', 'vsl', 'hslider', 'vslider', 'nbx', 'my_numbox', 'hradio', 'vradio', 'hdl', 'vdl']);

function wantsReceiver(n) {
  if (n.kind === 'msg' || n.kind === 'floatatom') return true;
  if (n.kind === 'obj' && IEM_INTERACTIVE.has(n.cls)) return !iemSendReceive(n.cls, n.tokens.slice(1)).receive;
  return false;
}

export class LivePatch {
  /**
   * @param {object} o
   * @param {string} o.source          submission.pd text
   * @param {number} o.durationSec     render window
   * @param {string} o.transportId     id used for playheads (matches the rendered clip view)
   * @param {HTMLElement} o.harnessEl  where the harness canvas goes
   * @param {HTMLElement} o.canvasEl   scrollable container for submission canvas
   * @param {HTMLElement} o.consoleEl  <pre> console
   * @param {(on:boolean)=>void} [o.onDsp]
   */
  constructor(o) {
    Object.assign(this, o);
    this.zoom = 1;
    this.loaded = false;
    this.entry = null;
    this.printBuf = '';
    this.parsed = parsePd(o.source);
    const inj = injectReceivers(o.source, this.parsed, wantsReceiver, '__sdb');
    this.runtimeSource = inj.text;
    this.receivers = inj.receivers;

    this.harnessText = harnessSource(o.durationSec);
    this.harness = parsePd(this.harnessText);
    const hinj = injectReceivers(this.harnessText, this.harness, (n) => n.kind === 'msg', '__sdbh');
    const gateIdx = this.harness.root.count + hinj.receivers.size;
    this.harnessRuntime = `${hinj.text}#X obj 400 20 r sdb_gate;\n#X connect ${gateIdx} 0 ${HARNESS_VLINE_INDEX} 0;\n`;
    this.harnessReceivers = hinj.receivers;

    const subNode = { kind: 'obj', cls: 'pd', canvas: this.parsed.root, tokens: ['pd'] };
    this.harnessOverrides = { submission: ioletSpec(subNode) };
    this.atomValues = new Map();
    this.sliderState = new Map();
    this.subwins = [];
    this.render();
    this.log('libpd-wasm 0.1.6 (Pd 0.56-2) · AudioWorklet · 48000 Hz', 'dim');
    this.log('click [bng] to render the patch live, or click message boxes in run mode', 'dim');
  }

  // ------------------------------------------------------------- rendering

  render() {
    this.harnessEl.replaceChildren();
    this.harnessView = renderCanvas(this.harness.root, {
      overrides: this.harnessOverrides,
      margin: 8,
      clickable: (n) => n.cls === 'bng' || n.kind === 'msg' || n.cls === 'submission',
      onClick: (n) => this.onHarnessClick(n),
    });
    this.harnessEl.appendChild(this.harnessView.svg);
    this.renderSubmission();
  }

  renderSubmission() {
    this.canvasEl.querySelectorAll(':scope > svg').forEach((s) => s.remove());
    this.view = this.renderInteractive(this.parsed.root);
    this.canvasEl.prepend(this.view.svg);
  }

  renderInteractive(canvas) {
    const view = renderCanvas(canvas, {
      zoom: this.zoom,
      atomValues: this.atomValues,
      clickable: (n) => this.receivers.has(n) || (n.kind === 'obj' && n.cls === 'pd' && n.canvas) || (n.kind === 'obj' && IEM_INTERACTIVE.has(n.cls)),
      onClick: (n, ev) => this.onNodeClick(n, ev, view),
      onDrag: (n, d) => this.onNodeDrag(n, d, view),
    });
    if (this.broken) for (const n of canvas.nodes) if (this.broken.has(n.text)) view.nodeEls.get(n)?.classList.add('pd-broken');
    return view;
  }

  setZoom(z) {
    this.zoom = z;
    this.renderSubmission();
  }

  // ------------------------------------------------------------- console

  log(text, cls) {
    const line = h('span', { class: cls || null }, `${text}\n`);
    this.consoleEl.appendChild(line);
    this.consoleEl.scrollTop = this.consoleEl.scrollHeight;
  }

  onPrint(chunk) {
    this.printBuf += chunk;
    let i;
    while ((i = this.printBuf.indexOf('\n')) >= 0) {
      const line = this.printBuf.slice(0, i);
      this.printBuf = this.printBuf.slice(i + 1);
      if (!line.trim()) continue;
      const bad = /error|couldn't create|bad arguments|no method|not found|stack overflow/i.test(line);
      this.log(line, bad ? 'err' : null);
      if (/couldn't create/.test(line) && this.lastLine) {
        (this.broken ||= new Set()).add(this.lastLine.trim());
        for (const n of this.parsed.root.nodes) if (n.text === this.lastLine.trim()) this.view.nodeEls.get(n)?.classList.add('pd-broken');
      }
      this.lastLine = line;
    }
  }

  // ------------------------------------------------------------- engine

  async boot() {
    if (!this.pd) {
      this.log('starting libpd…', 'dim');
      this.pd = await engine();
      this.unprint = this.pd.onPrint((t) => this.onPrint(t));
      this.onDsp?.(true);
    }
    return this.pd;
  }

  async load() {
    const pd = await this.boot();
    await pd.load({ ...(this.subpatches || {}), 'main.pd': this.harnessRuntime, 'submission.pd': this.runtimeSource }, 'main.pd');
    this.loaded = true;
    this.atomValues.clear();
  }

  stopLive() {
    if (!this.pd) return;
    this.pd.sendFloat('sdb_gate', 0);
    const pd = this.pd;
    setTimeout(() => {
      if (!this.entry) {
        pd.closePatch();
        this.loaded = false;
      }
    }, 60);
  }

  /** Reload the patch (fresh DSP state) and bang its inlet; gate closes after the render window. */
  async play() {
    stopAll();
    try {
      await this.load();
    } catch (e) {
      this.log(`error: ${e.message}`, 'err');
      return;
    }
    const entry = claimTransport(this.transportId, this.durationSec, () => {
      if (this.entry === entry) this.entry = null;
      this.stopLive();
    });
    this.entry = entry;
    this.pd.sendBang('sdb_play');
    this.harnessView.flash(this.harness.root.nodes[0], 250);
    this.log(`bang -> [submission] · rendering ${this.durationSec.toFixed(2)} s`, 'dim');
    clearTimeout(this.endTimer);
    this.endTimer = setTimeout(() => {
      if (nowPlaying() === entry) {
        this.entry = null;
        releaseTransport(entry);
        this.stopLive();
      }
    }, this.durationSec * 1000 + 150);
  }

  /** Make sure the patch is running with the gate open (for run-mode clicks). */
  async ensureFreeRun() {
    const c = nowPlaying();
    if (this.loaded && c && (c.id === this.transportId || c.id === `${this.transportId}:free`)) return;
    stopAll();
    await this.load();
    const entry = claimTransport(`${this.transportId}:free`, Infinity, () => {
      if (this.entry === entry) this.entry = null;
      this.stopLive();
    });
    this.entry = entry;
    this.pd.sendFloat('sdb_gate', 1);
    this.log('patch loaded (free-running; click [0( or another clip to stop)', 'dim');
  }

  stop() {
    stopAll();
  }

  // ------------------------------------------------------------- interaction

  async onHarnessClick(n) {
    if (n.cls === 'bng') return this.play();
    if (n.cls === 'submission') {
      this.canvasEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      this.view.svg.animate([{ outline: '2px solid #0000ff' }, { outline: '2px solid transparent' }], { duration: 700 });
      return;
    }
    if (n.kind === 'msg') {
      this.harnessView.flash(n);
      if (n.text.trim() === '0') this.stop();
      else this.play();
    }
  }

  async onNodeClick(n, ev, view) {
    if (n.kind === 'obj' && n.cls === 'pd' && n.canvas) return this.openSubpatch(n, ev);
    const recv = this.receivers.get(n) || (n.kind === 'obj' ? iemSendReceive(n.cls, n.tokens.slice(1)).receive : null);
    if (!recv) return;
    try {
      await this.ensureFreeRun();
    } catch (e) {
      this.log(`error: ${e.message}`, 'err');
      return;
    }
    if (n.kind === 'msg' || n.cls === 'bng') {
      view.flash(n);
      this.pd.sendBang(recv);
    } else if (n.cls === 'tgl' || n.cls === 'toggle') {
      const on = !this.sliderState.get(n);
      this.sliderState.set(n, on);
      view.setToggle(n, on);
      const nz = +n.tokens[14] || 1;
      this.pd.sendFloat(recv, on ? nz : 0);
    } else if (n.kind === 'floatatom') {
      this.pd.sendFloat(recv, +(this.atomValues.get(n) ?? 0));
    }
  }

  async onNodeDrag(n, d, view) {
    const recv = this.receivers.get(n) || (n.kind === 'obj' ? iemSendReceive(n.cls, n.tokens.slice(1)).receive : null);
    if (!recv) return;
    if (!this.loaded) {
      try {
        await this.ensureFreeRun();
      } catch {
        return;
      }
    }
    if (n.kind === 'floatatom' || n.cls === 'nbx') {
      const step = d.e.shiftKey ? 0.01 : 1;
      let v = +(this.atomValues.get(n) ?? 0) + d.dy * step;
      v = Math.round(v * 100) / 100;
      const t = n.kind === 'floatatom' ? n.tokens : n.tokens.slice(1);
      const lo = n.kind === 'floatatom' ? +t[1] : +t[2];
      const hi = n.kind === 'floatatom' ? +t[2] : +t[3];
      if (lo !== 0 || hi !== 0) v = Math.min(hi, Math.max(lo, v));
      this.atomValues.set(n, v);
      view.setAtom(n, v);
      this.pd.sendFloat(recv, v);
    } else if (['hsl', 'vsl', 'hslider', 'vslider'].includes(n.cls)) {
      const g = d.geo;
      const horiz = n.cls.startsWith('h');
      const span = horiz ? g.x2 - g.x1 : g.y2 - g.y1;
      let f = (this.sliderState.get(n) ?? 0) + (horiz ? d.dx : d.dy) / span;
      f = Math.min(1, Math.max(0, f));
      this.sliderState.set(n, f);
      view.setSlider(n, f);
      const lo = +n.tokens[3] || 0;
      const hi = +n.tokens[4] || 127;
      this.pd.sendFloat(recv, lo + f * (hi - lo));
    }
  }

  openSubpatch(n, ev) {
    const existing = this.subwins.find((w) => w.node === n);
    if (existing) {
      existing.el.style.zIndex = String(30 + this.subwins.length);
      return;
    }
    const body = h('div', { class: 'body' });
    const close = h('button', { class: 'close', type: 'button', title: 'close' }, '×');
    const tb = h('div', { class: 'titlebar' }, h('span', {}, n.canvas.name || 'subpatch'), h('span', { class: 'path' }, '- submission.pd'), close);
    const el = h('div', { class: 'subwin' }, tb, body);
    const area = this.canvasEl;
    const rect = area.getBoundingClientRect();
    const px = (ev?.e?.clientX ?? rect.left + 40) - rect.left + area.scrollLeft + 16;
    const py = (ev?.e?.clientY ?? rect.top + 40) - rect.top + area.scrollTop + 10;
    el.style.left = `${Math.max(8, Math.min(px, area.scrollWidth - 320))}px`;
    el.style.top = `${Math.max(8, py)}px`;
    const view = this.renderInteractive(n.canvas);
    body.appendChild(view.svg);
    area.appendChild(el);
    const rec = { node: n, el };
    this.subwins.push(rec);
    close.addEventListener('click', () => {
      el.remove();
      this.subwins = this.subwins.filter((w) => w !== rec);
    });
    // drag by titlebar
    tb.addEventListener('pointerdown', (e) => {
      if (e.target === close) return;
      const sx = e.clientX;
      const sy = e.clientY;
      const ox = el.offsetLeft;
      const oy = el.offsetTop;
      tb.setPointerCapture(e.pointerId);
      const move = (m) => {
        el.style.left = `${ox + m.clientX - sx}px`;
        el.style.top = `${oy + m.clientY - sy}px`;
      };
      const up = () => {
        tb.removeEventListener('pointermove', move);
        tb.removeEventListener('pointerup', up);
      };
      tb.addEventListener('pointermove', move);
      tb.addEventListener('pointerup', up);
    });
  }

  destroy() {
    clearTimeout(this.endTimer);
    if (this.entry) stopAll();
    this.unprint?.();
  }
}
