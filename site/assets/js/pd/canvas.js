// SVG renderer that draws a parsed Pd canvas the way Pd-vanilla does:
// black 1px boxes, flag-shaped message boxes, notched atom boxes, plain comments,
// 7px filled iolets, 1px control cords and 2px signal cords.

import { resolveIolets, iemSendReceive } from './objects.js';
import { unescapeAtom } from './parse.js';

const NS = 'http://www.w3.org/2000/svg';
const IOW = 7; // IOWIDTH
const IOH = 3; // IHEIGHT / OHEIGHT
const IOMID = 3; // IOMIDDLE
const DEFAULT_WRAP = 60; // Pd wraps box text at 60 characters by default

// [char width, line height] per Pd font size (zoom 1). DejaVu Sans Mono glyphs are
// ~0.6em wide, so the actual SVG font-size is derived from the cell width.
const FONT_METRICS = { 8: [5, 10], 10: [6, 13], 12: [7, 16], 16: [10, 19], 24: [14, 29], 36: [22, 44] };

export function fontMetrics(size = 12) {
  const keys = Object.keys(FONT_METRICS).map(Number);
  const k = keys.reduce((best, s) => (Math.abs(s - size) < Math.abs(best - size) ? s : best), 12);
  const [cw, lh] = FONT_METRICS[k];
  return { cw, lh, px: cw / 0.602 };
}

function el(name, attrs = {}, parent) {
  const e = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

/** Word-wrap text the way Pd's rtext does (break on spaces, hard-break long atoms). */
export function wrapText(text, width) {
  const out = [];
  for (const para of text.split('\n')) {
    if (para === '') {
      out.push('');
      continue;
    }
    let line = '';
    for (const word of para.split(' ')) {
      let w = word;
      while (w.length > width) {
        if (line) {
          out.push(line);
          line = '';
        }
        out.push(w.slice(0, width));
        w = w.slice(width);
      }
      if (!line) line = w;
      else if (line.length + 1 + w.length <= width) line += ' ' + w;
      else {
        out.push(line);
        line = w;
      }
    }
    out.push(line);
  }
  if (out.length > 1 && out[out.length - 1] === '' && text.endsWith('\n')) out.pop();
  return out;
}

function iemColor(v, fallback) {
  if (typeof v === 'string' && /^#[0-9a-fA-F]{6}$/.test(v)) return v;
  return fallback;
}

/** Geometry for every node: box rect, wrapped lines, iolet x positions. */
function layout(canvas, metrics, specs, opts) {
  const geo = new Map();
  for (const n of canvas.nodes) {
    const [ins, outs] = specs.get(n.index) || ['', ''];
    let g = null;
    const t = n.tokens;
    if (n.kind === 'graph' || (n.kind === 'obj' && n.cls === 'pd' && n.canvas && n.canvas.coords && n.canvas.coords[6] > 0)) {
      const c = n.canvas.coords || [0, 1, 100, -1, 200, 140, 1];
      const w = c[4] || 200;
      const h = c[5] || 140;
      g = { x1: n.x, y1: n.y, x2: n.x + w, y2: n.y + h, lines: [], shape: n.kind === 'graph' ? 'graph' : 'gop' };
    } else if (n.kind === 'obj' && ['bng', 'tgl', 'toggle'].includes(n.cls)) {
      const s = +t[1] || 15;
      g = { x1: n.x, y1: n.y, x2: n.x + s, y2: n.y + s, shape: n.cls === 'bng' ? 'bng' : 'tgl' };
    } else if (n.kind === 'obj' && ['hsl', 'vsl', 'hslider', 'vslider'].includes(n.cls)) {
      const w = +t[1] || (n.cls.startsWith('h') ? 128 : 15);
      const h = +t[2] || (n.cls.startsWith('h') ? 15 : 128);
      g = { x1: n.x, y1: n.y, x2: n.x + w, y2: n.y + h, shape: n.cls.startsWith('h') ? 'hsl' : 'vsl' };
    } else if (n.kind === 'obj' && ['hradio', 'vradio', 'hdl', 'vdl'].includes(n.cls)) {
      const s = +t[1] || 15;
      const num = +t[4] || 8;
      const horiz = n.cls[0] === 'h';
      g = { x1: n.x, y1: n.y, x2: n.x + (horiz ? s * num : s), y2: n.y + (horiz ? s : s * num), shape: 'radio', num, horiz, cell: s };
    } else if (n.kind === 'obj' && (n.cls === 'cnv' || n.cls === 'my_canvas')) {
      const w = +t[2] || 100;
      const h = +t[3] || 60;
      g = { x1: n.x, y1: n.y, x2: n.x + w, y2: n.y + h, shape: 'cnv' };
    } else if (n.kind === 'obj' && n.cls === 'vu') {
      const w = +t[1] || 15;
      const h = +t[2] || 120;
      g = { x1: n.x, y1: n.y, x2: n.x + w, y2: n.y + h, shape: 'vu' };
    } else if (n.kind === 'obj' && (n.cls === 'nbx' || n.cls === 'my_numbox')) {
      const digits = +t[1] || 5;
      const h = +t[2] || 14;
      const w = Math.round(digits * metrics.cw + h / 2 + 4);
      g = { x1: n.x, y1: n.y, x2: n.x + w, y2: n.y + h, shape: 'nbx', label: '0' };
    } else if (n.kind === 'floatatom' || n.kind === 'symbolatom' || n.kind === 'listbox') {
      const width = +t[0] || (n.kind === 'floatatom' ? 5 : 10);
      const val = opts.atomValues?.get?.(n) ?? (n.kind === 'floatatom' ? '0' : n.kind === 'symbolatom' ? 'symbol' : '');
      g = {
        x1: n.x,
        y1: n.y,
        x2: n.x + width * metrics.cw + 5,
        y2: n.y + metrics.lh + 3,
        lines: [String(val).slice(0, width)],
        shape: 'atom',
      };
    } else {
      const wrap = n.width || DEFAULT_WRAP;
      const text = n.text;
      const lines = text === '' ? [''] : wrapText(text, wrap);
      const maxc = Math.max(n.kind === 'text' ? 1 : 3, ...lines.map((l) => l.length));
      const chars = n.width ? n.width : maxc;
      g = {
        x1: n.x,
        y1: n.y,
        x2: n.x + chars * metrics.cw + 5,
        y2: n.y + lines.length * metrics.lh + 3,
        lines,
        shape: n.kind === 'msg' ? 'msg' : n.kind === 'text' ? 'text' : 'obj',
      };
    }
    const w = g.x2 - g.x1;
    const place = (count, i) => (count <= 1 ? g.x1 : g.x1 + ((w - IOW) * i) / (count - 1));
    g.ins = [...ins].map((type, i) => ({ type, x: place(ins.length, i) }));
    g.outs = [...outs].map((type, i) => ({ type, x: place(outs.length, i) }));
    geo.set(n.index, g);
  }
  return geo;
}

function drawText(parent, lines, x, y, metrics, attrs = {}) {
  const txt = el('text', { x, y, 'font-size': metrics.px.toFixed(2), class: 'pd-text', ...attrs }, parent);
  lines.forEach((line, i) => {
    const ts = el('tspan', { x, y: y + i * metrics.lh }, txt);
    ts.textContent = line.replace(/ /g, '\u00a0');
  });
  return txt;
}

function drawGraph(g, n, gEl, metrics) {
  const c = n.canvas.coords || [0, 1, 100, -1, g.x2 - g.x1, g.y2 - g.y1, 1];
  const [cx1, cy1, cx2, cy2] = c;
  const w = g.x2 - g.x1;
  const h = g.y2 - g.y1;
  el('rect', { x: g.x1 + 0.5, y: g.y1 + 0.5, width: w, height: h, class: 'pd-box' }, gEl);
  const sx = (i) => g.x1 + ((i - cx1) / (cx2 - cx1 || 1)) * w;
  const sy = (v) => g.y1 + ((v - cy1) / (cy2 - cy1 || 1)) * h;
  let labelY = g.y1 + metrics.lh - 3;
  for (const arr of n.canvas.arrays) {
    const style = (arr.flags >> 1) & 3; // 0 points, 1 polygon, 2 bezier
    const N = arr.size || arr.data.length;
    const pts = [];
    const step = Math.max(1, Math.floor(N / Math.max(1, w * 2)));
    for (let i = 0; i < N; i += step) {
      const v = arr.data[i] ?? 0;
      const y = Math.min(g.y2, Math.max(g.y1, sy(v)));
      if (style === 0) pts.push(`M${sx(i).toFixed(1)},${y.toFixed(1)}h${Math.max(1, w / N).toFixed(1)}`);
      else pts.push(`${pts.length ? 'L' : 'M'}${sx(i).toFixed(1)},${y.toFixed(1)}`);
    }
    if (pts.length) el('path', { d: pts.join(''), class: 'pd-plot' }, gEl);
    if (!(arr.flags & 8)) {
      drawText(gEl, [arr.name], g.x1 + 2, labelY, metrics);
      labelY += metrics.lh;
    }
  }
}

/**
 * Render a parsed canvas to an <svg>.
 *
 * opts:
 *   zoom           display scale (Pd zoom 1 / 2)
 *   overrides      { className: [inSpec, outSpec] } for non-vanilla display objects
 *   atomValues     Map(node -> displayed value)
 *   clickable(n)   -> boolean, node reacts to clicks (run mode)
 *   onClick(n, e)  click handler
 *   onDrag(n, dy, e) vertical drag handler (atoms / sliders)
 *   margin         padding around content
 *   minWidth/minHeight
 */
export function renderCanvas(canvas, opts = {}) {
  const metrics = fontMetrics(canvas.font || 12);
  const specs = resolveIolets(canvas, opts.overrides || {});
  const geo = layout(canvas, metrics, specs, opts);
  const margin = opts.margin ?? 12;

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const g of geo.values()) {
    minX = Math.min(minX, g.x1);
    minY = Math.min(minY, g.y1);
    maxX = Math.max(maxX, g.x2 + (g.shape === 'msg' ? 5 : 0));
    maxY = Math.max(maxY, g.y2);
  }
  if (!isFinite(minX)) {
    minX = 0;
    minY = 0;
    maxX = 100;
    maxY = 40;
  }
  minX = Math.min(0, minX) - margin;
  minY = Math.min(0, minY) - margin;
  const width = Math.max(opts.minWidth || 0, maxX - minX + margin);
  const height = Math.max(opts.minHeight || 0, maxY - minY + margin);
  const zoom = opts.zoom || 1;

  const svg = el('svg', {
    xmlns: NS,
    class: 'pd-canvas-svg',
    viewBox: `${minX} ${minY} ${width} ${height}`,
    width: Math.round(width * zoom),
    height: Math.round(height * zoom),
    'shape-rendering': 'crispEdges',
  });
  const cords = el('g', { class: 'pd-cords' });
  const boxes = el('g', { class: 'pd-boxes' }, svg);
  svg.appendChild(cords); // Pd draws cords over boxes (boxes are unfilled)

  const nodeEls = new Map();
  const api = { svg, nodeEls, geo, metrics, width, height };

  for (const n of canvas.nodes) {
    const g = geo.get(n.index);
    const gEl = el('g', { class: `pd-node pd-${g.shape}`, 'data-index': n.index }, boxes);
    nodeEls.set(n, gEl);
    const x1 = g.x1 + 0.5;
    const y1 = g.y1 + 0.5;
    const x2 = g.x2 + 0.5;
    const y2 = g.y2 + 0.5;
    const tx = g.x1 + 2;
    const ty = g.y1 + metrics.lh - 3;
    const args = n.tokens.slice(1);

    switch (g.shape) {
      case 'obj':
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box' }, gEl);
        drawText(gEl, g.lines, tx, ty, metrics);
        break;
      case 'msg': {
        const k = Math.round((y2 - y1) / 4);
        el('path', { d: `M${x1},${y1}H${x2 + k}L${x2},${y1 + k}V${y2 - k}L${x2 + k},${y2}H${x1}Z`, class: 'pd-box' }, gEl);
        drawText(gEl, g.lines, tx, ty, metrics);
        break;
      }
      case 'atom': {
        const k = 4;
        el('path', { d: `M${x1},${y1}H${x2 - k}L${x2},${y1 + k}V${y2}H${x1}Z`, class: 'pd-box' }, gEl);
        const t = drawText(gEl, g.lines, tx, ty, metrics);
        gEl._valueText = t;
        const label = n.tokens[4];
        if (label && label !== '-' && label !== 'empty') {
          const flag = +n.tokens[3] || 0; // 0 left, 1 right, 2 top, 3 bottom
          const lt = unescapeAtom(label);
          const pos = [
            [x1 - lt.length * metrics.cw - 3, ty],
            [x2 + 3, ty],
            [x1, y1 - 4],
            [x1, y2 + metrics.lh - 2],
          ][flag] || [x1 - lt.length * metrics.cw - 3, ty];
          drawText(gEl, [lt], pos[0], pos[1], metrics);
        }
        break;
      }
      case 'text':
        drawText(gEl, g.lines, tx, ty, metrics, { class: 'pd-text pd-comment' });
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-hit' }, gEl);
        break;
      case 'graph':
        drawGraph(g, n, gEl, metrics);
        break;
      case 'gop':
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box' }, gEl);
        if ((n.canvas.coords?.[6] ?? 1) !== 2) drawText(gEl, [n.text], tx, ty, metrics);
        break;
      case 'bng': {
        const fg = iemColor(args[12], '#000000');
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box pd-iem-bg', fill: iemColor(args[11], '#fcfcfc') }, gEl);
        const r = (x2 - x1) / 2;
        const c = el('circle', { cx: x1 + r, cy: y1 + r, r: Math.max(1, r - 1), class: 'pd-bng-circle', stroke: fg }, gEl);
        gEl._flash = c;
        gEl._fg = fg;
        break;
      }
      case 'tgl': {
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box pd-iem-bg', fill: iemColor(args[9], '#fcfcfc') }, gEl);
        const on = (+args[12] || 0) !== 0 && (+args[1] || 0) !== 0;
        const fg = iemColor(args[10], '#000000');
        const p = 2;
        const xs = el('path', { d: `M${x1 + p},${y1 + p}L${x2 - p},${y2 - p}M${x2 - p},${y1 + p}L${x1 + p},${y2 - p}`, stroke: fg, 'stroke-width': 1.5, visibility: on ? 'visible' : 'hidden', 'shape-rendering': 'geometricPrecision' }, gEl);
        gEl._x = xs;
        break;
      }
      case 'hsl':
      case 'vsl': {
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box pd-iem-bg', fill: iemColor(args[13], '#fcfcfc') }, gEl);
        const min = +args[2] || 0;
        const max = +args[3] || 127;
        const val = +args[16] || 0; // stored as 0..100*(size-1)
        const frac = (args[5] === '1' ? val / (100 * ((g.shape === 'hsl' ? x2 - x1 : y2 - y1) - 1)) : 0) || 0;
        const fg = iemColor(args[14], '#000000');
        const knob = g.shape === 'hsl'
          ? el('rect', { x: x1 + frac * (x2 - x1 - 3), y: y1, width: 3, height: y2 - y1, fill: fg }, gEl)
          : el('rect', { x: x1, y: y2 - 3 - frac * (y2 - y1 - 3), width: x2 - x1, height: 3, fill: fg }, gEl);
        gEl._knob = knob;
        gEl._range = [min, max];
        break;
      }
      case 'radio': {
        for (let i = 0; i < g.num; i++) {
          const rx = g.horiz ? x1 + i * g.cell : x1;
          const ry = g.horiz ? y1 : y1 + i * g.cell;
          el('rect', { x: rx, y: ry, width: g.cell, height: g.cell, class: 'pd-box pd-iem-bg', fill: '#fcfcfc' }, gEl);
        }
        const init = +args[2] ? +args[args.length - 1] || 0 : 0;
        const ix = g.horiz ? x1 + init * g.cell : x1;
        const iy = g.horiz ? y1 : y1 + init * g.cell;
        gEl._dot = el('rect', { x: ix + g.cell / 4, y: iy + g.cell / 4, width: g.cell / 2, height: g.cell / 2, fill: '#000' }, gEl);
        break;
      }
      case 'cnv': {
        el('rect', { x: g.x1, y: g.y1, width: g.x2 - g.x1, height: g.y2 - g.y1, fill: iemColor(args[10], '#e0e0e0'), stroke: 'none' }, gEl);
        break;
      }
      case 'vu':
        el('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'pd-box', fill: '#404040' }, gEl);
        break;
      case 'nbx': {
        const h = y2 - y1;
        el('path', { d: `M${x1},${y1}H${x2 - 4}L${x2},${y1 + 4}V${y2}H${x1}Z`, class: 'pd-box pd-iem-bg', fill: iemColor(args[13], '#fcfcfc') }, gEl);
        el('path', { d: `M${x1},${y1}L${x1 + h / 2},${y1 + h / 2}L${x1},${y2}`, class: 'pd-box' }, gEl);
        gEl._valueText = drawText(gEl, ['0'], x1 + h / 2 + 2, y1 + h / 2 + metrics.px * 0.36, metrics);
        break;
      }
      default:
        break;
    }

    // IEM labels
    if (['bng', 'tgl', 'hsl', 'vsl', 'nbx', 'radio', 'cnv', 'vu'].includes(g.shape)) {
      const li = { bng: 6, tgl: 4, hsl: 8, vsl: 8, nbx: 8, radio: 6, cnv: 5, vu: 3 }[g.shape];
      const label = args[li];
      if (label && label !== 'empty') {
        const dx = +args[li + 1] || 0;
        const dy = +args[li + 2] || 0;
        const fs = +args[li + 4] || 10;
        const lm = fontMetrics(fs);
        const col = iemColor(args[{ bng: 13, tgl: 11, hsl: 15, vsl: 15, nbx: 15, radio: 13, cnv: 11, vu: 9 }[g.shape]], '#000000');
        const t = el('text', { x: g.x1 + dx, y: g.y1 + dy + lm.px * 0.35, 'font-size': (fs * 0.97).toFixed(1), fill: col, class: 'pd-text pd-iem-label' }, gEl);
        t.textContent = unescapeAtom(label).replace(/_/g, ' ');
      }
    }

    // Iolets
    if (g.shape !== 'text' && g.shape !== 'graph') {
      for (const io of g.ins) el('rect', { x: io.x, y: g.y1, width: IOW, height: IOH, class: `pd-iolet pd-in-${io.type}` }, gEl);
      for (const io of g.outs) el('rect', { x: io.x, y: g.y2 - IOH + 1, width: IOW, height: IOH, class: `pd-iolet pd-out-${io.type}` }, gEl);
    }

    if (opts.clickable?.(n)) {
      gEl.classList.add('pd-clickable');
      if (!gEl.querySelector('.pd-hit')) el('rect', { x: g.x1, y: g.y1, width: g.x2 - g.x1 + (g.shape === 'msg' ? 5 : 0), height: g.y2 - g.y1, class: 'pd-hit' }, gEl);
      let dragging = null;
      gEl.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        dragging = { y: e.clientY, x: e.clientX, moved: false };
        gEl.setPointerCapture(e.pointerId);
      });
      gEl.addEventListener('pointermove', (e) => {
        if (!dragging || !opts.onDrag) return;
        const dy = dragging.y - e.clientY;
        const dx = e.clientX - dragging.x;
        if (Math.abs(dy) > 1 || Math.abs(dx) > 1) {
          dragging.moved = true;
          opts.onDrag(n, { dx, dy, e, gEl, geo: g });
          dragging.y = e.clientY;
          dragging.x = e.clientX;
        }
      });
      gEl.addEventListener('pointerup', (e) => {
        if (dragging && !dragging.moved) opts.onClick?.(n, { e, gEl, geo: g });
        dragging = null;
      });
    }
  }

  // Cords
  for (const c of canvas.connects) {
    const a = geo.get(c.src);
    const b = geo.get(c.dst);
    if (!a || !b) continue;
    const o = a.outs[c.outlet];
    const i = b.ins[c.inlet];
    if (!o || !i) continue;
    const sig = o.type === 's';
    const off = sig ? 0 : 0.5;
    el('line', {
      x1: o.x + IOMID + off,
      y1: a.y2 + 1,
      x2: i.x + IOMID + off,
      y2: b.y1,
      class: sig ? 'pd-cord pd-cord-sig' : 'pd-cord pd-cord-ctl',
      'shape-rendering': a.x1 === b.x1 || o.x === i.x ? 'crispEdges' : 'geometricPrecision',
    }, cords);
  }

  /** Flash a node like Pd does when a message box / bang is clicked. */
  api.flash = (n, ms = 250) => {
    const gEl = nodeEls.get(n);
    if (!gEl) return;
    if (gEl._flash) {
      gEl._flash.style.fill = gEl._fg || '#000';
      clearTimeout(gEl._ft);
      gEl._ft = setTimeout(() => (gEl._flash.style.fill = ''), ms);
      return;
    }
    gEl.classList.add('pd-flash');
    clearTimeout(gEl._ft);
    gEl._ft = setTimeout(() => gEl.classList.remove('pd-flash'), ms);
  };
  api.setAtom = (n, text) => {
    const gEl = nodeEls.get(n);
    const t = gEl?._valueText?.querySelector('tspan');
    if (t) t.textContent = String(text);
  };
  api.setSlider = (n, frac) => {
    const gEl = nodeEls.get(n);
    const g = geo.get(n.index);
    if (!gEl?._knob) return;
    frac = Math.min(1, Math.max(0, frac));
    if (g.shape === 'hsl') gEl._knob.setAttribute('x', g.x1 + 0.5 + frac * (g.x2 - g.x1 - 3));
    else gEl._knob.setAttribute('y', g.y2 + 0.5 - 3 - frac * (g.y2 - g.y1 - 3));
  };
  api.setToggle = (n, on) => {
    const gEl = nodeEls.get(n);
    if (gEl?._x) gEl._x.setAttribute('visibility', on ? 'visible' : 'hidden');
  };
  api.select = (n, on = true) => nodeEls.get(n)?.classList.toggle('pd-selected', on);
  api.iemSendReceive = (n) => iemSendReceive(n.cls, n.tokens.slice(1));
  return api;
}
