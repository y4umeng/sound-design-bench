// Unit tests for the in-browser Pd patch parser / iolet resolver.
// Run with:  node --test site/tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { parsePd, injectReceivers, tokenize } from '../assets/js/pd/parse.js';
import { resolveIolets } from '../assets/js/pd/objects.js';

const here = dirname(fileURLToPath(import.meta.url));
const repo = join(here, '..', '..');

const SRC = `#N canvas 0 50 450 300 12;
#X obj 10 10 inlet;
#N canvas 0 0 300 200 env 0;
#X obj 10 10 inlet;
#X msg 10 40 1 \\, 0 250;
#X obj 10 70 vline~;
#X obj 10 100 outlet~;
#X connect 0 0 1 0;
#X connect 1 0 2 0;
#X connect 2 0 3 0;
#X restore 10 40 pd env;
#X obj 10 80 osc~ 440;
#X obj 10 110 *~;
#X text 100 10 a comment \\, with comma, f 20;
#X msg 100 40 \\; pd dsp 1;
#X obj 10 140 t b b f;
#X obj 10 170 expr~ $v1 * $f2;
#X connect 0 0 1 0;
#X connect 2 0 3 0;
#X connect 1 0 3 1;
`;

test('parses canvases, subpatches and node indices', () => {
  const p = parsePd(SRC);
  assert.equal(p.canvases.length, 2);
  assert.equal(p.root.nodes.length, 8);
  assert.equal(p.root.count, 8);
  const sub = p.root.nodes[1];
  assert.equal(sub.cls, 'pd');
  assert.equal(sub.canvas.name, 'env');
  assert.equal(sub.index, 1);
});

test('display text handles escaped commas, semicolons and , f widths', () => {
  const p = parsePd(SRC);
  const txt = p.root.nodes[4];
  assert.equal(txt.width, 20);
  assert.equal(txt.text, 'a comment, with comma');
  assert.equal(p.root.nodes[5].text, ';\npd dsp 1');
});

test('tokenize keeps escaped separators inside atoms', () => {
  const t = tokenize('msg 10 40 1 \\, 0 250');
  assert.ok(t.length >= 6);
});

test('resolves iolet kinds (signal vs control)', () => {
  const p = parsePd(SRC);
  const sp = resolveIolets(p.root);
  assert.equal(sp.get(1).join('|'), 'c|s', 'subpatch iolets from inner inlet/outlet~');
  assert.equal(sp.get(6).join('|'), 'c|ccc', 't b b f outlets');
  assert.equal(sp.get(7).join('|'), 'sc|s', 'expr~ inlets');
});

test('injectReceivers wires a hidden [r] to each wanted node', () => {
  const p = parsePd(SRC);
  const inj = injectReceivers(SRC, p, (n) => n.kind === 'msg');
  const p2 = parsePd(inj.text);
  assert.equal(inj.receivers.size, 2);
  assert.equal(p2.canvases[1].nodes.length, 5);
  assert.equal(p2.canvases[1].connects.at(-1).dst, 1);
  assert.equal(p2.root.connects.at(-1).src, 8);
  assert.equal(p2.root.connects.at(-1).dst, 5);
});

test('every seed_tasks oracle.pd parses with strictly in-range connections', () => {
  const seeds = join(repo, 'seed_tasks');
  if (!existsSync(seeds)) return;
  let count = 0;
  for (const task of readdirSync(seeds, { withFileTypes: true })) {
    const f = join(seeds, task.name, 'oracle.pd');
    if (!task.isDirectory() || !existsSync(f)) continue;
    const p = parsePd(readFileSync(f, 'utf8'));
    assert.ok(p.root.nodes.length > 0, `${task.name}: non-empty oracle`);
    for (const c of p.canvases) {
      resolveIolets(c);
      for (const k of c.connects) {
        assert.ok(
          k.src >= 0 && k.dst >= 0 && k.src < c.count && k.dst < c.count,
          `${task.name}: connect ${k.src}->${k.dst} in range [0, ${c.count})`,
        );
      }
    }
    count++;
  }
  assert.ok(count > 0, 'at least one oracle.pd checked');
});

test('every committed submission.pd parses, resolves iolets, and injects receivers cleanly', () => {
  const results = join(repo, 'results');
  if (!existsSync(results)) return;
  let count = 0;
  for (const run of readdirSync(results, { withFileTypes: true })) {
    if (!run.isDirectory() || run.name === 'v1_pilot') continue;
    for (const task of readdirSync(join(results, run.name), { withFileTypes: true })) {
      const f = join(results, run.name, task.name, 'submission.pd');
      if (!task.isDirectory() || !existsSync(f)) continue;
      const src = readFileSync(f, 'utf8');
      const p = parsePd(src);
      assert.ok(p.canvases.length >= 1, `${run.name}/${task.name}: at least one canvas`);
      assert.ok(p.root.nodes.length > 0, `${run.name}/${task.name}: non-empty root canvas`);
      for (const c of p.canvases) {
        const specs = resolveIolets(c);
        assert.equal(specs.size, c.nodes.length);
        for (const k of c.connects) {
          assert.ok(Number.isInteger(k.src) && Number.isInteger(k.dst), `${run.name}/${task.name}: integer connect indices`);
        }
      }
      const inj = injectReceivers(src, p, (n) => n.kind === 'msg');
      assert.ok(parsePd(inj.text).canvases.length === p.canvases.length);
      count++;
    }
  }
  assert.ok(count > 0, 'at least one committed submission.pd checked');
});

