import { h, loadData, fmt, obj, num, comment, hsl, bng, flashBng, win, menubar, runLabel, modelHref, footer, msg } from './ui.js';
import { loadBuffer, playBuffer, drawWave, drawSpec, spectrogram, attachPlayhead, stopAll, nowPlaying, startScope, onTransport, audio, hasAudio } from './audio.js';
import { LivePatch } from './patchview.js';

const app = document.getElementById('app');
document.body.prepend(menubar(null));

const params = new URLSearchParams(location.search);
let data;
let run;
let task;
let live = null;
let stopScope = null;
const slots = {};

function rank(r) {
  return data.runs.indexOf(r) + 1;
}

function header() {
  const w = win(`${run.slug}.pd`, `~/sound-design-bench/results`);
  const nT1 = data.tasks.filter((t) => t.tier === 'tier-1').length;
  const nT2 = data.tasks.length - nT1;
  let tierFilter = 'all';
  const tabs = h('div', { class: 'tabs' });
  const tabEls = [];
  for (const t of data.tasks) {
    const res = run.results[t.id];
    const v = res?.rewards?.reward;
    const prefix = t.id.replace(/^(t\d)_(\d+)_.*/, '$1·$2');
    const b = obj([h('span', { class: 'dim' }, prefix), h('span', {}, t.short), h('span', { class: 'sc' }, v == null ? '—' : fmt.score(v))], {
      href: modelHref(run, t.id),
      sel: t === task,
      title: `${t.title} (${t.tier}, ${t.difficulty})`,
    });
    b.dataset.task = t.id;
    b.dataset.tier = t.tier;
    b.addEventListener('click', (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      selectTask(t);
    });
    tabEls.push(b);
    tabs.append(b);
  }
  const tierBtns = new Map();
  const applyTierFilter = (tf) => {
    tierFilter = tf;
    for (const [k, btn] of tierBtns) btn.classList.toggle('sel', k === tf);
    for (const el of tabEls) {
      el.classList.toggle('hide', tf !== 'all' && el.dataset.tier !== tf);
    }
  };
  const tierBar = h(
    'div',
    { class: 'row filter-bar', style: { marginBottom: '8px' } },
    h('span', { class: 'dim' }, 'tasks (← → to switch)'),
    ...[
      ['all', `all (${data.tasks.length})`],
      ['tier-1', `tier-1 · pd (${nT1})`],
      ['tier-2', `tier-2 · cc0 (${nT2})`],
    ].map(([k, lbl]) => {
      const btn = h('button', { type: 'button', class: `o ${k === tierFilter ? 'sel' : ''}`, onclick: () => applyTierFilter(k) }, lbl);
      tierBtns.set(k, btn);
      return btn;
    }),
  );
  slots.tabs = tabs;
  const others = data.runs.filter((r) => r !== run);
  const subMeans =
    run.tier1_mean_reward != null || run.tier2_mean_reward != null
      ? [
          h('dt', {}, 'tier-1 / tier-2'),
          h('dd', {}, `${run.tier1_mean_reward != null ? fmt.score4(run.tier1_mean_reward) : '—'} (pd) · ${run.tier2_mean_reward != null ? fmt.score4(run.tier2_mean_reward) : '—'} (cc0)`),
        ]
      : [];
  w.body.append(
    h('div', { class: 'row', style: { gap: '16px', marginBottom: '14px' } }, obj(run.display_name, { big: true }), run.reasoning_effort ? obj(`reasoning ${run.reasoning_effort}`, { mid: true, noin: true }) : null),
    h(
      'div',
      { class: 'grid2' },
      h(
        'dl',
        { class: 'kv' },
        h('dt', {}, 'mean reward'),
        h('dd', {}, h('span', { class: 'row', style: { gap: '10px' } }, num(fmt.score4(run.mean_reward)), hsl(run.mean_reward), h('span', { class: 'dim' }, `rank ${rank(run)} of ${data.runs.length}`))),
        ...subMeans,
        h('dt', {}, 'model'),
        h('dd', {}, run.model),
        h('dt', {}, 'agent'),
        h('dd', {}, [run.agent, run.provider].filter(Boolean).join(' via ') || '—'),
        h('dt', {}, 'cost · turns'),
        h('dd', {}, `${fmt.usd(run.total_cost_usd)} · ${fmt.int(run.total_turns)} turns · ${run.n_completed}/${data.tasks.length} tasks`),
      ),
      others.length
        ? h(
            'div',
            { class: 'stack', style: { gap: '6px' } },
            h('span', { class: 'dim' }, 'other runs'),
            h('div', { class: 'row', style: { gap: '10px' } }, others.map((r) => msg(`${runLabel(r)} ${fmt.score(r.mean_reward)}`, { href: modelHref(r, task?.id), cls: 'other-run' }))),
          )
        : h('span'),
    ),
    h('hr', { class: 'pd' }),
    tierBar,
    tabs,
  );
  return w.root;
}

function clipColumn(label, url, id, duration, specRef) {
  const graph = h('div', { class: 'graph wave' }, h('canvas'), h('span', { class: 'label' }, label));
  const spec = h('div', { class: 'graph spec' }, h('canvas'), h('span', { class: 'label' }, 'spectrogram'));
  const b = bng(() => toggle(0), { title: `play ${label}` });
  const timeBox = num('0.00');
  let buf = null;
  const ensure = async () => (buf ||= await loadBuffer(url));
  const toggle = async (offset) => {
    const bf = await ensure();
    if (nowPlaying()?.id === id && offset === 0) return stopAll();
    playBuffer(bf, id, offset);
  };
  for (const g of [graph, spec]) {
    g.addEventListener('click', async (e) => {
      const r = g.getBoundingClientRect();
      const bf = await ensure();
      flashBng(b);
      toggle(((e.clientX - r.left) / r.width) * bf.duration);
    });
    attachPlayhead(g, [id, ...(id.startsWith('render:') ? [`live:${id.slice(7)}`] : [])], () => duration);
  }
  const col = h(
    'div',
    { class: 'audio-col' },
    h('div', { class: 'row', style: { gap: '10px' } }, b, h('span', {}, label), h('span', { class: 'right dim' }, fmt.sec(duration))),
    graph,
    spec,
  );
  col._load = ensure;
  col._draw = (refMax) => {
    if (!buf) return;
    drawWave(graph.querySelector('canvas'), buf);
    drawSpec(spec.querySelector('canvas'), spectrogram(buf), refMax);
  };
  col._toggle = toggle;
  col._time = timeBox;
  return col;
}

function metricsBlock(res) {
  const grid = h('div', { class: 'metrics' });
  for (const m of data.metrics) {
    const v = res.rewards[m.key];
    grid.append(obj(m.label, { title: m.description }), hsl(v ?? 0, { cls: 'wide', title: m.description }), num(fmt.score(v)), h('span', { class: 'w' }, `× ${m.weight}`));
  }
  grid.append(h('strong', { class: 'total' }, 'reward'), hsl(res.rewards.reward ?? 0, { cls: 'wide' }), num(h('strong', {}, fmt.score4(res.rewards.reward))), h('span'));
  const r = res.rewards;
  const stats = h(
    'dl',
    { class: 'kv', style: { marginTop: '14px' } },
    h('dt', {}, 'patch'),
    h('dd', {}, `${fmt.int(r.patch_objects)} objects · ${fmt.int(r.patch_bytes)} bytes · ${fmt.int(r.patch_array_floats)} array floats · ${r.valid_patch ? 'valid' : 'INVALID'}`),
    h('dt', {}, 'agent'),
    h('dd', {}, `${fmt.int(res.turns)} turns · ${fmt.usd(res.cost_usd)}`),
  );
  return h('div', {}, grid, stats);
}

function taskWindow() {
  const res = run.results[task.id];
  const w = win(`${task.id}.pd`, `~/sound-design-bench/tasks/${task.id}`);
  const prov = task.source
    ? h(
        'span',
        { class: 'dim' },
        `${task.source.license || 'CC0-1.0'} · ${task.source.author || task.source.repository} · `,
        h('a', { href: task.source.url, target: '_blank', rel: 'noreferrer' }, task.source.repository),
      )
    : null;
  w.body.append(
    h('div', { class: 'stack', style: { gap: '4px', marginBottom: '14px' } }, h('strong', {}, task.title), comment(task.description), h('span', { class: 'dim' }, `${task.tier} · ${task.difficulty} · ${fmt.sec(task.duration_sec)} · ${task.tags.join(' ')}`), prov),
  );
  if (!res) {
    w.body.append(comment('this run has no result for this task.', { cls: 'dim' }));
    return { root: w.root };
  }
  const target = clipColumn('target.wav', task.target, `target:${task.id}`, task.duration_sec);
  const rendered = res.rendered ? clipColumn(`rendered.wav · ${run.display_name}`, res.rendered, `render:${task.id}`, task.duration_sec) : h('div', { class: 'dim' }, 'no render');
  const compare = data.runs
    .filter((r) => r !== run && r.results[task.id])
    .map((r) => msg(`${runLabel(r)} ${fmt.score(r.results[task.id].rewards.reward)}`, { href: modelHref(r, task.id) }));
  w.body.append(
    h('div', { class: 'grid2' }, target, rendered),
    h('hr', { class: 'pd' }),
    h('div', { class: 'grid2' }, metricsBlock(res), h('div', { class: 'stack' }, comment('spectrograms share the target\u2019s dB reference (80 dB range, log frequency 30 Hz-20 kHz) so level differences stay visible. click an array to play from that point.', { cls: 'dim' }), compare.length ? h('span', { class: 'dim' }, 'same task, other runs') : null, compare.length ? h('div', { class: 'row' }, compare) : null)),
  );
  const redraw = () =>
    Promise.all([target._load(), rendered._load?.()]).then(([b]) => {
      const ref = spectrogram(b).max;
      target._draw(ref);
      rendered._draw?.(ref);
    });
  redraw();
  return { root: w.root, target, rendered, redraw };
}

async function patchWindow() {
  const res = run.results[task.id];
  const w = win('submission.pd', `~/sound-design-bench/results/${run.slug}/${task.id}`, { menu: true });
  const pdw = win('Pd', null, { tight: true, bodyClass: 'pdwin-body' });
  if (!res?.patch) {
    w.body.append(comment('no patch submitted.', { cls: 'dim' }));
    return { root: h('div', {}, w.root) };
  }
  const source = await (await fetch(res.patch)).text();
  const subpatches = {};
  if (res.subpatches) {
    await Promise.all(
      Object.entries(res.subpatches).map(async ([name, url]) => {
        subpatches[name] = await (await fetch(url)).text();
      }),
    );
  }

  const harnessEl = h('div', { class: 'harness' });
  const scope = h('div', { class: 'graph scope' }, h('canvas'), h('span', { class: 'label' }, 'dac~'));
  const canvasEl = h('div', { class: 'patch-area' });
  const consoleEl = h('pre', { class: 'console' });
  const dsp = h('button', { class: 'tgl', type: 'button', title: 'DSP on/off' });
  const dspLabel = h('label', {}, dsp, 'DSP');
  const playBtn = h('button', { type: 'button' }, 'play');
  const stopBtn = h('button', { type: 'button' }, 'stop');
  const zoomOut = h('button', { type: 'button', title: 'zoom out (ctrl -)' }, 'zoom 1');
  const zoomIn = h('button', { type: 'button', title: 'zoom in (ctrl +)' }, 'zoom 2');
  const save = h('a', { href: res.patch, download: `${run.slug}__${task.id}.pd` }, 'save .pd');
  const copy = h('button', { type: 'button' }, 'copy');
  w.menu.append(playBtn, stopBtn, zoomOut, zoomIn, save, copy, h('span', { class: 'spacer' }), h('span', {}, `${res.rewards.patch_objects ?? '?'} objects · run mode`));

  w.body.append(
    h(
      'div',
      { class: 'harness-wrap' },
      harnessEl,
      h(
        'div',
        { class: 'harness-side' },
        scope,
        comment('[bng] reloads the patch in libpd (WebAssembly) and bangs its [inlet] at t = 0, like the verifier driver. message boxes, atoms and sliders in the patch respond to clicks; [pd ...] subpatches open in their own window.', { cls: 'dim' }),
      ),
    ),
    h('hr', { class: 'pd' }),
    canvasEl,
  );
  pdw.body.append(h('div', { class: 'pdwin-head' }, dspLabel, h('span', { class: 'dim' }, 'audio: 48000 Hz · 2 out · AudioWorklet'), h('span', { class: 'right dim' }, 'libpd-wasm')), consoleEl);
  pdw.body.style.padding = '0';

  live?.destroy();
  live = new LivePatch({
    source,
    subpatches,
    durationSec: task.duration_sec,
    transportId: `live:${task.id}`,
    harnessEl,
    canvasEl,
    consoleEl,
    onDsp: (on) => dsp.classList.toggle('on', on),
  });
  playBtn.addEventListener('click', () => live.play());
  stopBtn.addEventListener('click', () => live.stop());
  zoomOut.addEventListener('click', () => live.setZoom(1));
  zoomIn.addEventListener('click', () => live.setZoom(2));
  copy.addEventListener('click', async () => {
    await navigator.clipboard.writeText(source);
    copy.textContent = 'copied';
    setTimeout(() => (copy.textContent = 'copy'), 1200);
  });
  dsp.addEventListener('click', async () => {
    const { ctx } = audio();
    if (dsp.classList.contains('on') && ctx.state === 'running') {
      stopAll();
      await ctx.suspend();
      dsp.classList.remove('on');
      live.log('dsp off', 'dim');
    } else {
      await ctx.resume();
      await live.boot();
      dsp.classList.add('on');
      live.log('dsp on', 'dim');
    }
  });
  stopScope?.();
  stopScope = startScope(scope.querySelector('canvas'));
  return { root: h('div', {}, w.root, pdw.root) };
}

async function renderTask() {
  slots.tabs?.querySelectorAll('.o').forEach((o) => o.classList.toggle('sel', o.dataset.task === task.id));
  document.querySelectorAll('.other-run').forEach((a, i) => {
    const r = data.runs.filter((x) => x !== run)[i];
    if (r) a.href = modelHref(r, task.id);
  });
  document.title = `${task.short} · ${runLabel(run)} · Sound Design Bench`;
  const tw = taskWindow();
  slots.task.replaceChildren(tw.root);
  slots.redraw = tw.redraw;
  slots.patch.replaceChildren(h('div', { class: 'dim', style: { padding: '8px' } }, 'loading patch…'));
  try {
    const pw = await patchWindow();
    slots.patch.replaceChildren(pw.root);
  } catch (e) {
    slots.patch.replaceChildren(h('pre', { class: 'err-text' }, String(e)));
    console.error(e);
  }
}

function selectTask(t) {
  if (t === task) return;
  stopAll();
  task = t;
  history.replaceState(null, '', modelHref(run, t.id));
  renderTask();
}

async function main() {
  try {
    data = await loadData();
    run = data.runs.find((r) => r.slug === params.get('m')) || data.runs[0];
    if (!run) throw new Error('no runs in data/results.json');
    const tq = params.get('t') || '';
    task =
      data.tasks.find((t) => t.id === tq) ||
      (tq && data.tasks.find((t) => t.id.startsWith(tq + '_') || t.id.endsWith('_' + tq))) ||
      data.tasks.find((t) => run.results[t.id]) ||
      data.tasks[0];
    slots.task = h('div');
    slots.patch = h('div');
    app.append(header(), slots.task, slots.patch, footer(data));
    await renderTask();
  } catch (e) {
    app.append(h('pre', { class: 'err-text' }, String(e)));
    console.error(e);
  }
  window.__ready = true;
}

document.addEventListener('keydown', (e) => {
  if (!data || e.target.closest('input,textarea') || e.metaKey || e.ctrlKey || e.altKey) return;
  const i = data.tasks.indexOf(task);
  if (e.key === 'ArrowRight' && i < data.tasks.length - 1) selectTask(data.tasks[i + 1]);
  else if (e.key === 'ArrowLeft' && i > 0) selectTask(data.tasks[i - 1]);
  else if (e.key === ' ' && live) {
    e.preventDefault();
    const c = nowPlaying();
    if (c && c.id.startsWith('live:')) live.stop();
    else live.play();
  }
});

let rt;
window.addEventListener('resize', () => {
  clearTimeout(rt);
  rt = setTimeout(() => slots.redraw?.(), 150);
});

main();
