// Pure Data (.pd) source parser.
//
// Produces a canvas tree that is shared by the SVG renderer (pd-canvas.js) and the
// live libpd runtime (pd-runtime.js). Object indices follow Pd's own glist order so
// "#X connect" records resolve exactly as they do in Pd.

/** Split .pd source into records terminated by an unescaped ';'. */
export function splitRecords(src) {
  const recs = [];
  let cur = '';
  let start = 0;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (c === '\\' && i + 1 < src.length) {
      cur += c + src[i + 1];
      i++;
      continue;
    }
    if (c === ';') {
      recs.push({ raw: cur, start, end: i + 1 });
      cur = '';
      start = i + 1;
      continue;
    }
    cur += c;
  }
  if (cur.trim()) recs.push({ raw: cur, start, end: src.length });
  return recs;
}

/** Tokenise a record on unescaped whitespace; escapes (\, \; \$) are kept verbatim. */
export function tokenize(raw) {
  const toks = [];
  let cur = '';
  for (let i = 0; i < raw.length; i++) {
    const c = raw[i];
    if (c === '\\' && i + 1 < raw.length) {
      cur += c + raw[i + 1];
      i++;
      continue;
    }
    if (c === ' ' || c === '\n' || c === '\t' || c === '\r') {
      if (cur) toks.push(cur);
      cur = '';
      continue;
    }
    if (c === ',') {
      // An unescaped comma only appears in the ", f <width>" box-width suffix.
      if (cur) toks.push(cur);
      cur = '';
      toks.push(',');
      continue;
    }
    cur += c;
  }
  if (cur) toks.push(cur);
  return toks;
}

/** Strip a trailing ", f N" width suffix. Returns [tokens, width|null]. */
function takeWidth(toks) {
  const n = toks.length;
  if (n >= 3 && toks[n - 3] === ',' && toks[n - 2] === 'f' && /^\d+$/.test(toks[n - 1])) {
    return [toks.slice(0, n - 3), parseInt(toks[n - 1], 10)];
  }
  return [toks, null];
}

/** Unescape a single atom: "\$1" -> "$1", "\," -> ",". */
export function unescapeAtom(t) {
  return t.replace(/\\(.)/g, '$1');
}

/**
 * Text as Pd displays it inside a box: escaped commas/semicolons hug the preceding
 * atom and a semicolon starts a new line (Pd >= 0.46 behaviour).
 */
export function displayText(tokens) {
  let s = '';
  for (const t of tokens) {
    if (t === '\\,') {
      s += ',';
      continue;
    }
    if (t === '\\;') {
      s += ';\n';
      continue;
    }
    if (s && !s.endsWith('\n')) s += ' ';
    s += unescapeAtom(t);
  }
  return s;
}

function newCanvas(toks, id, rec) {
  // root: #N canvas x y w h font     sub: #N canvas x y w h name vis
  return {
    id,
    rec,
    x: +toks[2] || 0,
    y: +toks[3] || 0,
    w: +toks[4] || 450,
    h: +toks[5] || 300,
    font: id === 0 ? +toks[6] || 12 : null,
    name: id === 0 ? null : unescapeAtom(toks[6] || '(subpatch)'),
    nodes: [],
    connects: [],
    arrays: [],
    coords: null,
    count: 0, // Pd glist object count (includes non-rendered gobjs like garrays)
    endPos: null,
    parent: null,
  };
}

const BOX_KINDS = new Set(['obj', 'msg', 'text', 'floatatom', 'symbolatom', 'listbox']);

/**
 * Parse .pd source.
 * @returns {{root: object, canvases: object[]}}
 */
export function parsePd(src) {
  const recs = splitRecords(src);
  const canvases = [];
  const stack = [];
  let root = null;
  let cur = null;

  for (const rec of recs) {
    const toks = tokenize(rec.raw);
    if (toks.length < 2) continue;
    const [chunk, type] = toks;

    if (chunk === '#N' && type === 'canvas') {
      const c = newCanvas(toks, canvases.length, rec);
      canvases.push(c);
      if (!root) root = c;
      else {
        c.parent = cur;
        stack.push(cur);
      }
      cur = c;
      continue;
    }
    if (!cur) continue;

    if (chunk === '#A') {
      const arr = cur.arrays[cur.arrays.length - 1];
      if (arr) {
        const start = +toks[1] || 0;
        for (let i = 2; i < toks.length; i++) arr.data[start + i - 2] = +toks[i];
      }
      continue;
    }
    if (chunk !== '#X') continue;

    if (type === 'restore') {
      const sub = cur;
      sub.endPos = rec.start;
      cur = stack.pop() || sub;
      if (cur === sub) continue;
      const [rest, width] = takeWidth(toks.slice(4));
      const isGraph = rest[0] === 'graph';
      sub.isGraph = isGraph;
      if (!isGraph && rest[0] === 'pd' && rest[1]) sub.name = unescapeAtom(rest[1]);
      cur.nodes.push({
        kind: isGraph ? 'graph' : 'obj',
        cls: isGraph ? 'graph' : 'pd',
        x: +toks[2] || 0,
        y: +toks[3] || 0,
        tokens: rest,
        text: displayText(rest),
        width,
        canvas: sub,
        index: cur.count++,
        owner: cur,
      });
      continue;
    }

    if (BOX_KINDS.has(type)) {
      const [body, width] = takeWidth(toks.slice(4));
      const node = {
        kind: type,
        cls: type === 'obj' ? unescapeAtom(body[0] || '') : type,
        x: +toks[2] || 0,
        y: +toks[3] || 0,
        tokens: body,
        text: type === 'floatatom' || type === 'symbolatom' || type === 'listbox' ? '' : displayText(body),
        width,
        index: cur.count++,
        owner: cur,
      };
      cur.nodes.push(node);
      continue;
    }

    switch (type) {
      case 'connect':
        cur.connects.push({ src: +toks[2], outlet: +toks[3], dst: +toks[4], inlet: +toks[5] });
        break;
      case 'coords':
        cur.coords = toks.slice(2).map(Number);
        break;
      case 'array':
        // A garray is a gobj inside its graph's glist.
        cur.arrays.push({
          name: unescapeAtom(toks[2] || 'array'),
          size: +toks[3] || 0,
          flags: +toks[5] || 0,
          data: [],
        });
        cur.count++;
        break;
      case 'scalar':
        cur.count++;
        break;
      case 'f': {
        // Legacy separate width record: "#X f 40;"
        const last = cur.nodes[cur.nodes.length - 1];
        if (last) last.width = +toks[2] || null;
        break;
      }
      default:
        break;
    }
  }

  if (!root) root = newCanvas(['#N', 'canvas', 0, 0, 450, 300, 12], 0, null);
  if (root.endPos == null) root.endPos = src.length;
  for (const c of canvases) c.font = root.font;
  if (!canvases.length) canvases.push(root);
  return { root, canvases };
}

/** Map of node index -> node for a canvas. */
export function nodeIndex(canvas) {
  const m = new Map();
  for (const n of canvas.nodes) m.set(n.index, n);
  return m;
}

/** True if a canvas is a graph (array container) rather than a subpatch. */
export function isGraphCanvas(canvas) {
  return !!canvas.isGraph;
}

/**
 * Inject hidden [r <name>] objects wired to the inlet of every node accepted by
 * `wants(node)`, so the browser can "click" message boxes / bangs / atoms through
 * libpd exactly like Pd's run mode. Existing object indices are unchanged because
 * the receivers are appended at the end of each canvas.
 *
 * @returns {{text: string, receivers: Map<object, string>}}
 */
export function injectReceivers(src, parsed, wants, prefix = '__sdb') {
  const inserts = [];
  const receivers = new Map();
  for (const c of parsed.canvases) {
    if (c.endPos == null || isGraphCanvas(c)) continue;
    let next = c.count;
    let add = '';
    for (const node of c.nodes) {
      if (!wants(node)) continue;
      const name = `${prefix}_${c.id}_${node.index}`;
      add += `\n#X obj 0 0 r ${name};\n#X connect ${next} 0 ${node.index} 0;`;
      next++;
      receivers.set(node, name);
    }
    if (add) inserts.push({ pos: c.endPos, text: add });
  }
  inserts.sort((a, b) => b.pos - a.pos);
  let text = src;
  for (const ins of inserts) text = text.slice(0, ins.pos) + ins.text + text.slice(ins.pos);
  if (inserts.some((i) => i.pos === src.length) && !text.endsWith('\n')) text += '\n';
  return { text, receivers };
}
