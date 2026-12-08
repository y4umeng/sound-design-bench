// DOM helpers for Pd-styled HTML elements + shared data loading.

export function h(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v);
    else if (k.startsWith('on') && typeof v === 'function') e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    e.appendChild(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return e;
}

let dataPromise = null;
export function loadData() {
  if (!dataPromise) {
    dataPromise = fetch('data/results.json').then((r) => {
      if (!r.ok) throw new Error(`data/results.json: HTTP ${r.status}`);
      return r.json();
    });
  }
  return dataPromise;
}

export const fmt = {
  score: (v) => (v == null || Number.isNaN(v) ? '—' : Number(v).toFixed(3)),
  score4: (v) => (v == null || Number.isNaN(v) ? '—' : Number(v).toFixed(4)),
  usd: (v) => (v == null ? '—' : `$${Number(v) < 0.1 ? Number(v).toFixed(3) : Number(v).toFixed(2)}`),
  int: (v) => (v == null ? '—' : String(Math.round(v))),
  sec: (v) => `${Number(v).toFixed(2)} s`,
};

/** Pd object box. opts: {href, sel, big, mid, noin, noout, title, onclick, tag} */
export function obj(content, opts = {}) {
  const cls = ['o', opts.big && 'big', opts.mid && 'mid', opts.sel && 'sel', opts.noin && 'noin', opts.noout && 'noout', opts.cls]
    .filter(Boolean)
    .join(' ');
  const tag = opts.href ? 'a' : opts.onclick ? 'button' : 'span';
  return h(tag, { class: cls, href: opts.href, title: opts.title, onclick: opts.onclick, type: tag === 'button' ? 'button' : null }, content);
}

/** Pd message box. */
export function msg(content, opts = {}) {
  return h(opts.href ? 'a' : 'span', { class: ['m', opts.cls].filter(Boolean).join(' '), href: opts.href, title: opts.title, onclick: opts.onclick }, content);
}

/** Pd number box (atom). */
export function num(value, opts = {}) {
  return h('span', { class: ['n', opts.cls, opts.noin && 'noin'].filter(Boolean).join(' '), title: opts.title }, value);
}

/** Pd comment. */
export function comment(text, opts = {}) {
  return h(opts.tag || 'p', { class: ['c', opts.cls].filter(Boolean).join(' ') }, text);
}

/** Horizontal slider [hsl], value in 0..1. */
export function hsl(frac, opts = {}) {
  const e = h('span', { class: ['hsl', opts.cls].filter(Boolean).join(' '), title: opts.title, role: 'meter', 'aria-valuenow': frac });
  e.style.setProperty('--v', Math.max(0, Math.min(1, frac || 0)));
  e.appendChild(h('i'));
  return e;
}

/** [bng] button that flashes when hit. */
export function bng(onHit, opts = {}) {
  const b = h('button', { class: ['bng', opts.small && 'small', opts.cls].filter(Boolean).join(' '), type: 'button', title: opts.title || 'bang', 'aria-label': opts.title || 'play' });
  b.addEventListener('click', (e) => {
    flashBng(b);
    onHit?.(e);
  });
  return b;
}

export function flashBng(b, ms = 250) {
  b.classList.add('on');
  clearTimeout(b._t);
  b._t = setTimeout(() => b.classList.remove('on'), ms);
}

/** A Pd-style window. Returns {root, body, menu}. */
export function win(title, path, opts = {}) {
  const tb = h('div', { class: 'titlebar' }, h('span', { class: 'ctl', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')), h('span', {}, title), path ? h('span', { class: 'path' }, `- ${path}`) : null);
  const menu = opts.menu ? h('div', { class: 'winmenu' }) : null;
  const body = h('div', { class: ['canvas', opts.tight && 'tight', opts.bodyClass].filter(Boolean).join(' ') });
  const root = h('section', { class: ['win', opts.cls].filter(Boolean).join(' '), id: opts.id }, tb, menu, body);
  return { root, body, menu, titlebar: tb };
}

export function menubar(active) {
  const link = (href, label, key, extra = '') => h('a', { href, class: [active === key ? 'active' : '', extra].join(' ').trim() || null }, label);
  return h(
    'nav',
    { class: 'menubar' },
    h('a', { href: './', class: 'brand' }, 'sound-design-bench'),
    link('./#leaderboard', 'Leaderboard', 'leaderboard'),
    link('./#tasks', 'Tasks', 'tasks'),
    link('./#method', 'Method', 'method', 'hide-sm'),
    h('span', { class: 'spacer' }),
    h('a', { href: 'https://github.com/y4umeng/sound-design-bench', class: 'hide-sm' }, 'GitHub'),
  );
}

export function scoreClass(v, best) {
  return best != null && Math.abs(v - best) < 1e-9 ? 'best' : '';
}

export function runLabel(run) {
  return run.reasoning_effort ? `${run.display_name} (${run.reasoning_effort})` : run.display_name;
}

export function modelHref(run, taskId) {
  const q = new URLSearchParams({ m: run.slug });
  if (taskId) q.set('t', taskId);
  return `model.html?${q.toString()}`;
}

export function footer(data) {
  return h(
    'div',
    { class: 'foot' },
    `${data.benchmark} ${data.version} · Pure Data vanilla · generated ${data.generated_at.slice(0, 10)} · patches run in-browser with `,
    h('a', { href: 'https://github.com/hyrfilm/libpd-wasm' }, 'libpd-wasm'),
  );
}
