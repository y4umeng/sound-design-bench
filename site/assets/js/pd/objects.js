// Inlet/outlet layout for Pd-vanilla objects.
//
// Pd draws every iolet as a small filled rectangle; what matters visually is how many
// there are (they are spread across the box width) and whether an outlet carries
// signal (thick 2px cords) or control (thin 1px cords). Specs are strings of
// 's' (signal) / 'c' (control) characters: [inlets, outlets].

import { unescapeAtom } from './parse.js';

const BIN = ['cc', 'c'];
const UN = ['c', 'c'];

const FIXED = {
  // ---- control ----
  bang: UN, b: UN, float: BIN, f: BIN, int: BIN, i: BIN, symbol: BIN, value: UN, v: UN,
  '+': BIN, '-': BIN, '*': BIN, '/': BIN, pow: BIN, max: BIN, min: BIN, mod: BIN, div: BIN,
  '%': BIN, '==': BIN, '!=': BIN, '>': BIN, '<': BIN, '>=': BIN, '<=': BIN, '&&': BIN,
  '||': BIN, '&': BIN, '|': BIN, '<<': BIN, '>>': BIN, atan2: BIN, log: BIN,
  mtof: UN, ftom: UN, dbtorms: UN, rmstodb: UN, powtodb: UN, dbtopow: UN, sqrt: UN, exp: UN,
  abs: UN, sin: UN, cos: UN, tan: UN, atan: UN, wrap: UN, clip: ['ccc', 'c'],
  random: BIN, metro: BIN, delay: BIN, del: BIN, line: ['ccc', 'c'], timer: BIN, cputime: BIN,
  realtime: BIN, loadbang: ['', 'c'], print: ['c', ''], spigot: BIN, moses: ['cc', 'cc'],
  change: UN, swap: ['cc', 'cc'], until: ['cc', 'c'], makenote: ['ccc', 'cc'],
  stripnote: ['cc', 'cc'], tabread: BIN, tabwrite: ['cc', ''], tabread4: BIN,
  bag: ['cc', 'c'], poly: ['ccc', 'ccc'], key: ['', 'c'], keyup: ['', 'c'], keyname: ['', 'cc'],
  netsend: ['c', 'c'], soundfiler: ['c', 'cc'], openpanel: ['c', 'c'], savepanel: ['c', 'c'],
  'list': ['cc', 'c'], 'array': ['cc', 'c'], text: ['cc', 'c'], float_: BIN, namecanvas: ['', ''],
  // ---- signal ----
  'osc~': ['sc', 's'], 'phasor~': ['sc', 's'], 'cos~': ['s', 's'], 'noise~': ['c', 's'],
  'sig~': ['c', 's'], 'line~': ['cc', 's'], 'vline~': ['ccc', 's'], 'lop~': ['sc', 's'],
  'hip~': ['sc', 's'], 'bp~': ['scc', 's'], 'vcf~': ['ssc', 'ss'], 'rpole~': ['ss', 's'],
  'rzero~': ['ss', 's'], 'rzero_rev~': ['ss', 's'], 'cpole~': ['ssss', 'ss'],
  'czero~': ['ssss', 'ss'], 'czero_rev~': ['ssss', 'ss'], 'biquad~': ['sc', 's'],
  'slop~': ['sssss', 's'], 'bob~': ['sscc', 's'], 'delwrite~': ['s', ''], 'delread~': ['c', 's'],
  'delread4~': ['s', 's'], 'vd~': ['s', 's'], 'tabread~': ['sc', 's'], 'tabread4~': ['scc', 's'],
  'tabosc4~': ['sc', 's'], 'tabwrite~': ['sc', ''], 'tabplay~': ['c', 'sc'],
  'tabreceive~': ['c', 's'], 'tabsend~': ['s', ''], 'env~': ['s', 'c'], 'snapshot~': ['s', 'c'],
  'vsnapshot~': ['s', 'c'], 'threshold~': ['scc', 'cc'], 'bang~': ['c', 'c'],
  'samphold~': ['ss', 's'], 'clip~': ['scc', 's'], 'wrap~': ['s', 's'], 'abs~': ['s', 's'],
  'sqrt~': ['s', 's'], 'q8_sqrt~': ['s', 's'], 'rsqrt~': ['s', 's'], 'q8_rsqrt~': ['s', 's'],
  'exp~': ['s', 's'], 'log~': ['ss', 's'], 'pow~': ['ss', 's'], 'mtof~': ['s', 's'],
  'ftom~': ['s', 's'], 'dbtorms~': ['s', 's'], 'rmstodb~': ['s', 's'], 'dbtopow~': ['s', 's'],
  'powtodb~': ['s', 's'], 'samplerate~': ['c', 'c'], 'send~': ['s', ''], 's~': ['s', ''],
  'receive~': ['c', 's'], 'r~': ['c', 's'], 'throw~': ['s', ''], 'catch~': ['c', 's'],
  'print~': ['s', ''], 'inlet': ['', 'c'], 'inlet~': ['', 's'], 'outlet': ['c', ''],
  'outlet~': ['s', ''], 'fft~': ['ss', 'ss'], 'ifft~': ['ss', 'ss'], 'rfft~': ['s', 'ss'],
  'rifft~': ['ss', 's'], 'framp~': ['s', 'ss'], 'lrshift~': ['sc', 's'], 'block~': ['c', ''],
  'switch~': ['c', ''], 'sigmund~': ['s', 'cc'], 'bonk~': ['s', 'cc'], 'fiddle~': ['s', 'cccc'],
  'readsf~': ['c', 'ssc'], 'writesf~': ['ss', ''], 'hilbert~': ['s', 'ss'],
  'complex-mod~': ['ss', 'ss'], 'output~': ['ss', ''], 'expr': ['c', 'c'],
};

const ALIASES = { trigger: 't', select: 'sel', send: 's', receive: 'r' };

const IEM = new Set(['bng', 'tgl', 'hsl', 'vsl', 'nbx', 'hradio', 'vradio', 'hdl', 'vdl', 'vu', 'cnv', 'my_canvas', 'my_numbox', 'hslider', 'vslider', 'toggle']);

function rep(ch, n) {
  return n > 0 ? ch.repeat(n) : '';
}

/** Highest $f/$i/$s/$v/$x index referenced in an expr body, and its kinds. */
function exprInlets(args, signalFamily) {
  const body = args.map(unescapeAtom).join(' ');
  const kinds = [];
  for (const m of body.matchAll(/\$([fisvxy])(\d+)/g)) {
    const idx = +m[2] - 1;
    const k = m[1];
    if (k === 'y') continue;
    const sig = k === 'v' || k === 'x';
    kinds[idx] = kinds[idx] === 's' || sig ? 's' : 'c';
  }
  let ins = '';
  const n = Math.max(1, kinds.length);
  for (let i = 0; i < n; i++) ins += kinds[i] || (i === 0 && signalFamily ? 's' : 'c');
  const nOut = Math.max(1, args.filter((a) => a === '\\;').length + 1);
  return [ins, rep(signalFamily ? 's' : 'c', nOut)];
}

/** Return [inletSpec, outletSpec] for a parsed node. */
export function ioletSpec(node, overrides = {}) {
  if (overrides[node.cls]) return overrides[node.cls];
  switch (node.kind) {
    case 'msg':
      return ['c', 'c'];
    case 'text':
    case 'graph':
      return ['', ''];
    case 'floatatom':
    case 'symbolatom':
    case 'listbox': {
      // #X floatatom x y width min max flag label receive send
      const t = node.tokens;
      const rcv = t[5];
      const snd = t[6];
      const has = (s) => s && s !== '-' && s !== 'empty';
      return [has(rcv) ? '' : 'c', has(snd) ? '' : 'c'];
    }
    default:
      break;
  }

  const cls = ALIASES[node.cls] || node.cls;
  const args = node.tokens.slice(1);
  const nargs = args.length;

  if (cls === 'pd' && node.canvas) return subpatchSpec(node.canvas);
  if (IEM.has(cls)) return iemSpec(cls, args);

  switch (cls) {
    case 't':
      return ['c', rep('c', nargs || 2)];
    case 'sel':
    case 'route':
      return [nargs <= 1 ? 'cc' : 'c', rep('c', Math.max(1, nargs) + 1)];
    case 'pack':
      return [rep('c', Math.max(2, nargs)), 'c'];
    case 'unpack':
      return ['c', rep('c', Math.max(2, nargs))];
    case 's':
      return [nargs ? 'c' : 'cc', ''];
    case 'r':
      return [nargs ? '' : 'c', 'c'];
    case 'pipe':
      return [rep('c', Math.max(2, nargs)), rep('c', Math.max(1, nargs - 1))];
    case 'dac~':
      return [rep('s', nargs || 2), ''];
    case 'adc~':
      return ['c', rep('s', nargs || 2)];
    case '+~':
    case '-~':
    case '*~':
    case '/~':
    case 'max~':
    case 'min~':
      return [nargs ? 'sc' : 'ss', 's'];
    case 'expr':
      return exprInlets(args, false);
    case 'expr~':
    case 'fexpr~':
      return exprInlets(args, true);
    default:
      break;
  }
  if (FIXED[cls]) return FIXED[cls];
  // Unknown (abstraction / external): infer later from connections.
  return null;
}

function subpatchSpec(canvas) {
  const ins = canvas.nodes.filter((n) => n.cls === 'inlet' || n.cls === 'inlet~').sort((a, b) => a.x - b.x);
  const outs = canvas.nodes.filter((n) => n.cls === 'outlet' || n.cls === 'outlet~').sort((a, b) => a.x - b.x);
  return [ins.map((n) => (n.cls === 'inlet~' ? 's' : 'c')).join(''), outs.map((n) => (n.cls === 'outlet~' ? 's' : 'c')).join('')];
}

/** Send/receive symbol positions within IEM GUI argument lists. */
export function iemSendReceive(cls, args) {
  const at = {
    bng: [4, 5], tgl: [2, 3], toggle: [2, 3], hsl: [6, 7], vsl: [6, 7], hslider: [6, 7],
    vslider: [6, 7], nbx: [6, 7], my_numbox: [6, 7], hradio: [4, 5], vradio: [4, 5],
    hdl: [4, 5], vdl: [4, 5], cnv: [3, 4], my_canvas: [3, 4], vu: [null, 2],
  }[cls];
  if (!at) return { send: null, receive: null };
  const pick = (i) => {
    if (i == null) return null;
    const v = args[i];
    return v && v !== 'empty' && v !== '-' ? unescapeAtom(v) : null;
  };
  return { send: pick(at[0]), receive: pick(at[1]) };
}

function iemSpec(cls, args) {
  if (cls === 'cnv' || cls === 'my_canvas') return ['', ''];
  const { send, receive } = iemSendReceive(cls, args);
  if (cls === 'vu') return [receive ? '' : 'cc', 'cc'];
  return [receive ? '' : 'c', send ? '' : 'c'];
}

/**
 * Resolve iolet specs for every node of a canvas, widening them where a connection
 * references an iolet that the static table doesn't know about.
 */
export function resolveIolets(canvas, overrides = {}) {
  const specs = new Map();
  for (const n of canvas.nodes) {
    const s = ioletSpec(n, overrides);
    specs.set(n.index, s ? [s[0], s[1]] : null);
  }
  const byIndex = new Map(canvas.nodes.map((n) => [n.index, n]));
  for (const c of canvas.connects) {
    const src = byIndex.get(c.src);
    const dst = byIndex.get(c.dst);
    if (src) {
      let s = specs.get(c.src) || ['', ''];
      if (s[1].length <= c.outlet) {
        const sig = src.cls.endsWith('~') ? 's' : 'c';
        s = [s[0], s[1] + rep(sig, c.outlet + 1 - s[1].length)];
      }
      specs.set(c.src, s);
    }
    if (dst) {
      let s = specs.get(c.dst) || ['', ''];
      if (s[0].length <= c.inlet) s = [s[0] + rep('c', c.inlet + 1 - s[0].length), s[1]];
      specs.set(c.dst, s);
    }
  }
  for (const n of canvas.nodes) {
    if (!specs.get(n.index)) {
      const sig = n.cls.endsWith('~');
      specs.set(n.index, [sig ? 's' : 'c', sig ? 's' : 'c']);
    }
  }
  return specs;
}
