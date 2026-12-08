import { h, loadData, fmt, obj, num, comment, hsl, bng, win, menubar, runLabel, modelHref, footer } from './ui.js';
import { parsePd } from './pd/parse.js';
import { renderCanvas } from './pd/canvas.js';
import { loadBuffer, playBuffer, drawWave, attachPlayhead, stopAll, nowPlaying } from './audio.js';

const app = document.getElementById('app');
const afterMount = [];
document.body.prepend(menubar(location.hash.slice(1) || null));

function pipelinePatch(best) {
  const src = `#N canvas 0 50 640 270 12;
#X obj 150 14 target.wav;
#X obj 20 66 agent;
#X obj 20 120 submission.pd;
#X obj 20 178 sdb-verify --reference;
#X floatatom 20 230 6 0 0 0 - - - 0;
#X text 250 14 48 kHz stereo clip \\, 1.5-4 s, f 30;
#X text 250 58 offline sandbox: python dsp tools \\, sdb-render previews \\, no web, f 30;
#X text 250 120 pd-vanilla abstraction: [inlet] -> 2x [outlet~], f 30;
#X text 250 170 lint \\, then clean-room pd -batch render without the target, f 30;
#X text 250 230 reward: 5-metric dsp similarity in [0 \\, 1], f 30;
#X connect 0 0 1 0;
#X connect 1 0 2 0;
#X connect 2 0 3 0;
#X connect 2 1 3 0;
#X connect 0 0 3 1;
#X connect 3 0 4 0;
`;
  const parsed = parsePd(src);
  const atom = parsed.root.nodes.find((n) => n.kind === 'floatatom');
  const view = renderCanvas(parsed.root, {
    margin: 6,
    overrides: {
      'target.wav': ['', 's'],
      agent: ['s', 'c'],
      'submission.pd': ['c', 'ss'],
      'sdb-verify': ['ss', 'c'],
    },
    atomValues: new Map([[atom, best != null ? best.toFixed(3) : '0']]),
  });
  view.svg.style.maxWidth = '100%';
  view.svg.style.height = 'auto';
  return view.svg;
}

function intro(data) {
  const best = data.runs[0];
  const w = win('sound-design-bench.pd', '~/sound-design-bench', { id: 'about' });
  const nT1 = data.tasks.filter((t) => t.tier === 'tier-1').length;
  const nT2 = data.tasks.length - nT1;
  w.body.append(
    h('div', { class: 'row', style: { marginBottom: '18px', gap: '18px' } }, obj('sound-design-bench v1', { big: true }), comment('can a coding agent reverse-engineer a sound?', { cls: 'dim lede' })),
    h(
      'div',
      { class: 'intro-grid' },
      h(
        'div',
        { class: 'stack' },
        comment(
          'Each task hands an AI coding agent a short target clip (target.wav) and an offline Linux sandbox with Pure Data and Python DSP tools. The agent has to build a Pure Data (pd-vanilla) patch that recreates the sound: oscillators, filters, envelopes, delays, wired up as a signal-flow graph.',
          { cls: 'lede' },
        ),
        comment(
          'A separate verifier statically lints the patch (no sample loading, no PCM smuggling), re-renders it from scratch without access to the target, and scores the render against the ground truth with five DSP similarity metrics.',
          { cls: 'lede' },
        ),
        comment(
          `${data.tasks.length} tasks: ${nT1} tier-1 sounds synthesised in Pd itself (exact matches are possible) and ${nT2} tier-2 sounds generated outside Pd with physical / SciPy DSP (only approximations are possible). Every patch on this site runs live in your browser through libpd compiled to WebAssembly.`,
          { cls: 'lede dim' },
        ),
        h(
          'div',
          { class: 'row', style: { marginTop: '6px' } },
          obj(h('span', {}, 'leaderboard'), { href: '#leaderboard' }),
          obj('tasks', { href: '#tasks' }),
          obj('method', { href: '#method' }),
          best ? obj(h('span', {}, `top: ${runLabel(best)}  `, num(fmt.score(best.mean_reward))), { href: modelHref(best) }) : null,
        ),
      ),
      h('div', { class: 'pipeline' }, pipelinePatch(best?.mean_reward)),
    ),
  );
  return w.root;
}

function leaderboard(data) {
  const w = win('leaderboard.pd', '~/sound-design-bench/results', { id: 'leaderboard' });
  const bestPerTask = {};
  for (const t of data.tasks) {
    bestPerTask[t.id] = Math.max(...data.runs.map((r) => r.results[t.id]?.rewards?.reward ?? -1));
  }
  const bestMean = Math.max(...data.runs.map((r) => r.mean_reward));
  const head = h(
    'tr',
    {},
    h('th', {}, '#'),
    h('th', {}, 'model'),
    h('th', {}, 'reasoning'),
    h('th', {}, 'mean reward'),
    ...data.tasks.map((t) =>
      h('th', { class: 'tk', title: `${t.title} (${t.tier}, ${t.difficulty})` }, h('div', {}, t.id.replace(/^(t\d)_(\d+)_.*/, '$1·$2')), h('div', { class: 'dim', style: { whiteSpace: 'normal', maxWidth: '10ch', marginLeft: 'auto' } }, t.short.replace(/_/g, ' '))),
    ),
    h('th', { class: 'num' }, 'cost'),
    h('th', { class: 'num' }, 'turns'),
  );
  const rows = data.runs.map((r, i) => {
    const tr = h(
      'tr',
      { class: 'run', onclick: (e) => !e.target.closest('a') && (location.href = modelHref(r)) },
      h('td', { class: 'rank' }, String(i + 1)),
      h('td', {}, obj(r.display_name, { href: modelHref(r) })),
      h('td', { class: 'dim' }, r.reasoning_effort || '—'),
      h(
        'td',
        {},
        h('div', { class: 'score-cell' }, num(fmt.score(r.mean_reward), { cls: r.mean_reward === bestMean ? 'best' : '' }), hsl(r.mean_reward, { cls: 'thin', title: fmt.score4(r.mean_reward) })),
        r.n_completed < data.tasks.length ? h('div', { class: 'dim' }, `${r.n_completed}/${data.tasks.length} tasks`) : null,
      ),
      ...data.tasks.map((t) => {
        const v = r.results[t.id]?.rewards?.reward;
        return h(
          'td',
          { class: 'num' },
          v == null
            ? h('span', { class: 'dim' }, '—')
            : h('a', { class: `taskscore ${Math.abs(v - bestPerTask[t.id]) < 1e-9 && data.runs.length > 1 ? 'best' : ''}`, href: modelHref(r, t.id), title: `${t.title}: ${fmt.score4(v)}` }, fmt.score(v)),
        );
      }),
      h('td', { class: 'num' }, fmt.usd(r.total_cost_usd)),
      h('td', { class: 'num dim' }, fmt.int(r.total_turns)),
    );
    return tr;
  });
  w.body.append(
    comment(`mean reward over ${data.tasks.length} tasks (missing tasks count as 0) · bold = best per column · click a row to listen to its patches`, { cls: 'dim' }),
    h('div', { class: 'spacer-v' }),
    h('div', { class: 'scroll-x' }, h('table', { class: 'lb' }, h('thead', {}, head), h('tbody', {}, rows))),
  );
  if (!data.runs.length) w.body.append(comment('no results yet: add results/<run>/summary.json and rebuild.', { cls: 'dim' }));
  return w.root;
}

function taskCards(data) {
  const w = win('tasks.pd', '~/sound-design-bench/tasks', { id: 'tasks' });
  const grid = h('div', { class: 'tasks' });
  for (const t of data.tasks) {
    const graph = h('div', { class: 'graph wave', style: { height: '64px' } }, h('canvas'), h('span', { class: 'label' }, 'target'));
    const id = `target:${t.id}`;
    let buf = null;
    const ensure = async () => (buf ||= await loadBuffer(t.target));
    const play = async (offset = 0) => {
      const b = await ensure();
      if (nowPlaying()?.id === id && offset === 0) return stopAll();
      playBuffer(b, id, offset);
    };
    graph.addEventListener('click', async (e) => {
      const r = graph.getBoundingClientRect();
      const b = await ensure();
      play(((e.clientX - r.left) / r.width) * b.duration);
    });
    attachPlayhead(graph, [id], () => t.duration_sec);
    afterMount.push(() => ensure().then((b) => drawWave(graph.querySelector('canvas'), b)));

    const runs = [...data.runs]
      .filter((r) => r.results[t.id])
      .sort((a, b) => (b.results[t.id].rewards.reward ?? 0) - (a.results[t.id].rewards.reward ?? 0));
    const minis = h(
      'div',
      { class: 'minis' },
      runs.map((r) => {
        const v = r.results[t.id].rewards.reward;
        return h('a', { href: modelHref(r, t.id) }, h('span', { class: 'name' }, runLabel(r)), hsl(v, { cls: 'thin', title: fmt.score4(v) }), num(fmt.score(v)));
      }),
    );
    grid.append(
      h(
        'div',
        { class: 'task-card' },
        h(
          'div',
          { class: 'head' },
          bng(() => play(0), { title: `play ${t.id} target` }),
          h('div', { class: 'stack', style: { gap: '2px' } }, h('strong', {}, t.title), h('span', { class: 'meta' }, `${t.id} · ${t.tier} · ${t.difficulty} · ${fmt.sec(t.duration_sec)}`)),
        ),
        comment(t.description, { cls: 'dim' }),
        graph,
        minis,
      ),
    );
  }
  w.body.append(comment('click [bng] or the array to hear the ground-truth clip', { cls: 'dim' }), h('div', { class: 'spacer-v' }), grid);
  return w.root;
}

function method(data) {
  const w = win('method.pd', '~/sound-design-bench/src/sound_design_bench/metrics', { id: 'method' });
  const maxW = Math.max(...data.metrics.map((m) => m.weight));
  const grid = h('div', { class: 'metrics method-metrics' });
  for (const m of data.metrics) {
    grid.append(obj(m.label), hsl(m.weight / maxW, { title: `weight ${m.weight}` }), num(m.weight.toFixed(4)), h('span', { class: 'w' }, m.description));
  }
  w.body.append(
    h(
      'div',
      { class: 'grid2' },
      h(
        'div',
        { class: 'stack' },
        h('strong', {}, 'reward = weighted sum of 5 dsp similarities'),
        comment('All metrics are mapped to [0, 1] after a ±3 ms micro-alignment. NaN, Inf, silent or invalid patches score 0. Spectral metrics use RMS-normalised audio so a correct timbre that is slightly quieter keeps most of its score, and loudness is graded separately.', { cls: 'dim' }),
        grid,
      ),
      h(
        'div',
        { class: 'stack' },
        h('strong', {}, 'anti-cheat'),
        comment('Submissions are plain-text .pd graphs. The linter rejects file / network / OS objects (readsf~, soundfiler, text, netsend, shell …), dynamic patching, path traversal and externals, and caps size (64 KB), objects (250), inline array floats (512) and numeric literals (1024), so raw audio cannot be smuggled into the patch.', { cls: 'dim' }),
        h('strong', {}, 'in-browser playback'),
        comment('Model pages load submission.pd into libpd-wasm through a small harness that mirrors the verifier driver: reload, bang the [inlet] at t = 0, gate the output to the render window. The live output matches the verifier\u2019s offline render.', { cls: 'dim' }),
      ),
    ),
  );
  return w.root;
}

async function main() {
  try {
    const data = await loadData();
    app.append(intro(data), leaderboard(data), taskCards(data), method(data), footer(data));
    const drawAll = () => afterMount.forEach((f) => f());
    requestAnimationFrame(drawAll);
    let rt;
    window.addEventListener('resize', () => {
      clearTimeout(rt);
      rt = setTimeout(drawAll, 150);
    });
    if (location.hash) document.querySelector(location.hash)?.scrollIntoView();
  } catch (e) {
    app.append(h('pre', { class: 'err-text' }, String(e)));
    console.error(e);
  }
  window.__ready = true;
}
main();
