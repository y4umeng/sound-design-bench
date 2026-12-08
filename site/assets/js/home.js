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
#X text 250 14 48 kHz stereo clip \\, 2.2-4.0 s, f 30;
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
    h('div', { class: 'row', style: { marginBottom: '18px', gap: '18px' } }, obj(`sound-design-bench ${data.version || 'v2'}`, { big: true }), comment('can a coding agent reverse-engineer a sound?', { cls: 'dim lede' })),
    h(
      'div',
      { class: 'intro-grid' },
      h(
        'div',
        { class: 'stack' },
        comment(
          'Each task hands an AI coding agent a short target clip (target.wav) with blind instructions (no spoiler title or hints) and an offline Linux sandbox with Pure Data and Python DSP tools. The agent has to build a Pure Data (pd-vanilla) patch that recreates the sound from scratch.',
          { cls: 'lede' },
        ),
        comment(
          'A separate verifier statically lints the patch (no sample loading, no PCM smuggling), re-renders it cleanly without access to the target, and scores the render against the ground truth with five DSP similarity metrics.',
          { cls: 'lede' },
        ),
        comment(
          `${data.tasks.length} tasks: ${nT1} tier-1 sounds synthesised in Pure Data (exact matches are possible) and ${nT2} tier-2 real-world CC0 / Public Domain audio recordings with no Pure Data ground truth (creative procedural approximations only). Every patch on this site runs live in your browser through libpd compiled to WebAssembly.`,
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
  const nT1 = data.tasks.filter((t) => t.tier === 'tier-1').length;
  const nT2 = data.tasks.length - nT1;
  const bestMean = data.runs.length ? Math.max(...data.runs.map((r) => r.mean_reward)) : -1;
  const bestT1 = data.runs.length ? Math.max(...data.runs.map((r) => r.tier1_mean_reward ?? -1)) : -1;
  const bestT2 = data.runs.length ? Math.max(...data.runs.map((r) => r.tier2_mean_reward ?? -1)) : -1;
  const head = h(
    'tr',
    {},
    h('th', {}, '#'),
    h('th', {}, 'model'),
    h('th', {}, 'reasoning'),
    h('th', {}, `overall (${data.tasks.length})`),
    h('th', { class: 'num' }, `tier-1 · pd (${nT1})`),
    h('th', { class: 'num' }, `tier-2 · cc0 (${nT2})`),
    h('th', { class: 'num' }, 'completed'),
    h('th', { class: 'num' }, 'cost'),
    h('th', { class: 'num' }, 'turns'),
  );
  const rows = data.runs.map((r, i) => {
    const t1 = r.tier1_mean_reward;
    const t2 = r.tier2_mean_reward;
    const multi = data.runs.length > 1;
    const tr = h(
      'tr',
      { class: 'run', onclick: (e) => !e.target.closest('a') && (location.href = modelHref(r)) },
      h('td', { class: 'rank' }, String(i + 1)),
      h('td', {}, obj(r.display_name, { href: modelHref(r) })),
      h('td', { class: 'dim' }, r.reasoning_effort || '—'),
      h(
        'td',
        {},
        h('div', { class: 'score-cell' }, num(fmt.score(r.mean_reward), { cls: multi && Math.abs(r.mean_reward - bestMean) < 1e-9 ? 'best' : '' }), hsl(r.mean_reward, { cls: 'thin', title: fmt.score4(r.mean_reward) })),
      ),
      h(
        'td',
        { class: 'num' },
        t1 == null ? h('span', { class: 'dim' }, '—') : h('span', { class: multi && Math.abs(t1 - bestT1) < 1e-9 ? 'best' : '' }, fmt.score(t1)),
      ),
      h(
        'td',
        { class: 'num' },
        t2 == null ? h('span', { class: 'dim' }, '—') : h('span', { class: multi && Math.abs(t2 - bestT2) < 1e-9 ? 'best' : '' }, fmt.score(t2)),
      ),
      h('td', { class: 'num dim' }, `${r.n_completed}/${data.tasks.length}`),
      h('td', { class: 'num' }, fmt.usd(r.total_cost_usd)),
      h('td', { class: 'num dim' }, fmt.int(r.total_turns)),
    );
    return tr;
  });
  w.body.append(
    comment(`mean reward over ${data.tasks.length} tasks (${nT1} tier-1 Pd + ${nT2} tier-2 CC0; missing tasks count as 0) · click a row to inspect per-task audio & patches`, { cls: 'dim' }),
    h('div', { class: 'spacer-v' }),
    h('div', { class: 'scroll-x' }, h('table', { class: 'lb' }, h('thead', {}, head), h('tbody', {}, rows))),
  );
  if (!data.runs.length) {
    const note = data.v1_pilot_archived
      ? 'no v2 (50-task) runs published yet: add results/<run>/summary.json and rebuild. (6-task v1 pilot results are archived in results/v1_pilot/.)'
      : 'no results yet: add results/<run>/summary.json and rebuild.';
    w.body.append(h('div', { class: 'spacer-v' }), comment(note, { cls: 'dim' }));
  }
  return w.root;
}

function taskCards(data) {
  const w = win('tasks.pd', '~/sound-design-bench/tasks', { id: 'tasks' });
  const nT1 = data.tasks.filter((t) => t.tier === 'tier-1').length;
  const nT2 = data.tasks.length - nT1;
  const nMed = data.tasks.filter((t) => t.difficulty === 'medium').length;
  const nHard = data.tasks.filter((t) => t.difficulty === 'hard').length;

  const filters = [
    { key: 'all', label: `all (${data.tasks.length})`, pred: () => true },
    { key: 'tier-1', label: `tier-1 · pd (${nT1})`, pred: (t) => t.tier === 'tier-1' },
    { key: 'tier-2', label: `tier-2 · cc0 (${nT2})`, pred: (t) => t.tier === 'tier-2' },
    ...(nMed ? [{ key: 'medium', label: `medium (${nMed})`, pred: (t) => t.difficulty === 'medium' }] : []),
    ...(nHard ? [{ key: 'hard', label: `hard (${nHard})`, pred: (t) => t.difficulty === 'hard' }] : []),
  ];

  let activeFilter = 'all';
  const filterButtons = new Map();
  const cardItems = [];

  const grid = h('div', { class: 'tasks' });

  // Lazy-decode waveforms only as cards scroll into view (avoids fetching 50 WAVs up front).
  const waveObs =
    typeof IntersectionObserver !== 'undefined'
      ? new IntersectionObserver(
          (entries) => {
            for (const ent of entries) {
              if (!ent.isIntersecting) continue;
              const draw = ent.target._drawWave;
              if (draw) {
                waveObs.unobserve(ent.target);
                draw();
              }
            }
          },
          { rootMargin: '320px 0px' },
        )
      : null;

  for (const t of data.tasks) {
    const graph = h('div', { class: 'graph wave', style: { height: '64px' } }, h('canvas'), h('span', { class: 'label' }, t.tier === 'tier-2' ? 'target · cc0' : 'target · pd'));
    const id = `target:${t.id}`;
    let buf = null;
    let loading = null;
    const ensure = () => {
      if (buf) return Promise.resolve(buf);
      if (!loading) {
        loading = loadBuffer(t.target).then((b) => {
          buf = b;
          return b;
        });
      }
      return loading;
    };
    const drawIfLoaded = () => {
      if (buf) drawWave(graph.querySelector('canvas'), buf);
    };
    const loadAndDraw = () => ensure().then((b) => drawWave(graph.querySelector('canvas'), b));

    const play = async (offset = 0) => {
      const b = await ensure();
      drawIfLoaded();
      if (nowPlaying()?.id === id && offset === 0) return stopAll();
      playBuffer(b, id, offset);
    };
    graph.addEventListener('click', async (e) => {
      const r = graph.getBoundingClientRect();
      const b = await ensure();
      drawIfLoaded();
      play(((e.clientX - r.left) / r.width) * b.duration);
    });
    attachPlayhead(graph, [id], () => t.duration_sec);
    afterMount.push(drawIfLoaded);

    const runs = [...data.runs]
      .filter((r) => r.results[t.id])
      .sort((a, b) => (b.results[t.id].rewards.reward ?? 0) - (a.results[t.id].rewards.reward ?? 0));
    const minis = runs.length
      ? h(
          'div',
          { class: 'minis' },
          runs.map((r) => {
            const v = r.results[t.id].rewards.reward;
            return h('a', { href: modelHref(r, t.id) }, h('span', { class: 'name' }, runLabel(r)), hsl(v, { cls: 'thin', title: fmt.score4(v) }), num(fmt.score(v)));
          }),
        )
      : null;

    const prov = t.source
      ? h(
          'div',
          { class: 'prov dim' },
          h('span', {}, `${t.source.license || 'CC0-1.0'} · ${t.source.author || t.source.repository} · `),
          h('a', { href: t.source.url, target: '_blank', rel: 'noreferrer' }, t.source.repository),
        )
      : null;

    const card = h(
      'div',
      { class: 'task-card' },
      h(
        'div',
        { class: 'head' },
        bng(() => play(0), { title: `play ${t.id} target` }),
        h('div', { class: 'stack', style: { gap: '2px' } }, h('strong', {}, t.title), h('span', { class: 'meta' }, `${t.id} · ${t.tier} · ${t.difficulty} · ${fmt.sec(t.duration_sec)}`)),
      ),
      comment(t.description, { cls: 'dim' }),
      prov,
      graph,
      minis,
    );
    card._drawWave = loadAndDraw;
    if (waveObs) waveObs.observe(card);
    else afterMount.push(loadAndDraw);

    cardItems.push({ task: t, el: card, redraw: drawIfLoaded });
    grid.append(card);
  }

  const applyFilter = (key) => {
    activeFilter = key;
    const f = filters.find((x) => x.key === key) || filters[0];
    for (const [k, btn] of filterButtons) btn.classList.toggle('sel', k === activeFilter);
    for (const item of cardItems) {
      const show = f.pred(item.task);
      item.el.classList.toggle('hide', !show);
      if (show) item.redraw();
    }
  };

  const filterBar = h(
    'div',
    { class: 'row filter-bar' },
    ...filters.map((f) => {
      const btn = h('button', { type: 'button', class: `o ${f.key === activeFilter ? 'sel' : ''}`, onclick: () => applyFilter(f.key) }, f.label);
      filterButtons.set(f.key, btn);
      return btn;
    }),
  );

  w.body.append(
    comment('click [bng] or the array to hear each ground-truth clip (agents receive target.wav blindly with no title or description)', { cls: 'dim' }),
    h('div', { class: 'spacer-v' }),
    filterBar,
    h('div', { class: 'spacer-v' }),
    grid,
  );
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
        comment('Submissions are plain-text .pd graphs. The linter rejects file / network / OS objects (readsf~, soundfiler, text, netsend, shell …), dynamic patching, path traversal and externals, and caps size (128 KB), objects (400), subpatches (12), inline array floats (512) and numeric literals (2,048), so raw audio cannot be smuggled into the patch.', { cls: 'dim' }),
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
    const redrawLoaded = () => afterMount.forEach((f) => f());
    let rt;
    window.addEventListener('resize', () => {
      clearTimeout(rt);
      rt = setTimeout(redrawLoaded, 150);
    });
    if (location.hash) document.querySelector(location.hash)?.scrollIntoView();
  } catch (e) {
    app.append(h('pre', { class: 'err-text' }, String(e)));
    console.error(e);
  }
  window.__ready = true;
}
main();
