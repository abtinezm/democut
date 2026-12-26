// The few pieces every screen is made of. No framework: elements, and one way to replace them.

import { t } from './i18n.js';

const SVG = 'http://www.w3.org/2000/svg';

export function h(tag, given = {}, ...children) {
  const [name, ...classes] = tag.split('.');
  const node = document.createElement(name || 'div');
  if (classes.length) node.className = classes.join(' ');
  for (const [key, value] of Object.entries(given || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key === 'class') node.className += ' ' + value;
    else if (key === 'style') for (const [k, v] of Object.entries(value)) node.style.setProperty(k, v);
    else if (key in node && typeof value !== 'string') node[key] = value;
    else if (key === 'value') node.value = value;
    else node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.flat(3).filter((item) => item !== null && item !== undefined && item !== false));
  return node;
}

// Drawn on a 20 px grid with square ends, like the crop marks.
const ICONS = {
  play: '<path d="M6 4l10 6-10 6z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M6 4v12M14 4v12" stroke-width="3"/>',
  up: '<path d="M10 16V5M5 9.5L10 4.5l5 5"/>',
  down: '<path d="M10 4v11M5 10.5l5 5 5-5"/>',
  close: '<path d="M5 5l10 10M15 5L5 15"/>',
  plus: '<path d="M10 4v12M4 10h12"/>',
  copy: '<path d="M7 7h9v9H7zM4 13V4h9"/>',
  check: '<path d="M4 10.5l4 4 8-9"/>',
  star: '<path d="M10 3l2.1 4.6 5 .6-3.7 3.4 1 5-4.4-2.5-4.4 2.5 1-5L2.900 8.200l5-.6z"/>',
  starred: '<path d="M10 3l2.1 4.600 5 .6-3.700 3.400 1 5-4.400-2.500-4.400 2.500 1-5L2.900 8.200l5-.6z" fill="currentColor"/>',
  folder: '<path d="M3 5h5l2 2h7v9H3z"/>',
  film: '<path d="M3 4h14v12H3zM7 4v12M13 4v12M3 8h4M3 12h4M13 8h4M13 12h4"/>',
  mute: '<path d="M4 8v4h3l4 3V5L7 8zM14 8l3 4M17 8l-3 4"/>',
  sound: '<path d="M4 8v4h3l4 3V5L7 8zM14 7.500q1.500 2.500 0 5"/>',
  undo: '<path d="M7 4L3.500 7.500 7 11M4 7.500h8a4 4 0 010 8H8"/>',
  fold: '<path d="M7 5l5 5-5 5"/>',
  arrow: '<path d="M4 10h12M11 5l5 5-5 5"/>',
  again: '<path d="M16 10a6 6 0 11-2-4.500M14.500 2v4h-4"/>',
  spark: '<path d="M4 16L16 4M10 4h6v6"/>',
  warn: '<path d="M10 4v7M10 14v2"/>',
  mic: '<path d="M8 3h4v8H8zM5 9v2a5 5 0 0010 0V9M10 16v2"/>',
};

export function icon(name) {
  const box = document.createElementNS(SVG, 'svg');
  box.setAttribute('viewBox', '0 0 20 20');
  box.setAttribute('class', 'icon');
  box.setAttribute('aria-hidden', 'true');
  box.innerHTML = ICONS[name];
  return box;
}

/** A sign says what a button does, before its words. An arrow says where it leads, after them. */
export const button = (label, given = {}, sign = null) => h('button.btn', { type: 'button', ...given },
  sign && sign !== 'arrow' && icon(sign), label && h('span', {}, label), sign === 'arrow' && icon(sign));
export const iconButton = (sign, label, given = {}) => h('button.icon-btn', {
  type: 'button', 'data-tip': label, 'aria-label': label, ...given }, icon(sign));
/** Words on one line. What does not fit is told when pointed at. */
export const line = (text, tag = 'strong', given = {}) => h(tag + '.clip-text', { 'data-whole': '', ...given }, text);
/** A colour written by hand: Safari never gives the Tab key to its own colour well. */
export const hexField = (label, value, picked) => h('input.hex.mono', { type: 'text', value: value.toUpperCase(), 'aria-label': label, maxlength: '7', spellcheck: 'false', autocomplete: 'off',
  onchange: (event) => {
    const hex = /^\s*#?([0-9a-f]{6})\s*$/i.exec(event.target.value);
    if (hex) { value = '#' + hex[1].toUpperCase(); picked(value); }
    event.target.value = value.toUpperCase();
  } });
export const keys = (text) => text.split(' ').map((key) => h('kbd', {}, key));

export function timecode(value) {
  const frames = Math.max(0, Math.round(value * 30));
  const two = (part) => String(part).padStart(2, '0');
  return `${two(Math.floor(frames / 1800))}:${two(Math.floor(frames / 30) % 60)}:${two(frames % 30)}`;
}

// A picture that is already on screen is moved, not loaded again: nothing blinks.
const pool = new Map();
export function picture(src, alt = '', given = {}) {
  const key = src + '|' + (given.key || '');
  let node = pool.get(key);
  if (!node) {
    node = h('img', { alt, draggable: false });
    node.decoding = 'async';
    node.src = src;
    if (pool.size > 600) pool.clear();
    pool.set(key, node);
  }
  node.alt = alt;
  node.className = given.class || '';
  return node;
}

/** Replaces what a place shows, and gives the focus and the scroll back. */
export function show(place, ...nodes) {
  const active = document.activeElement;
  const key = active && place.contains(active) ? active.dataset.key : null;
  const range = key && 'selectionStart' in active ? [active.selectionStart, active.selectionEnd] : null;
  const typed = key && active.dataset.live !== undefined ? active.value : null;
  const scrolls = [...place.querySelectorAll('[data-scroll]')].map((node) => [node.dataset.scroll, node.scrollTop, node.scrollLeft]);
  place.replaceChildren(...nodes.flat(3).filter(Boolean));
  for (const [name, top, left] of scrolls) {
    const node = place.querySelector(`[data-scroll="${name}"]`);
    if (node) { node.scrollTop = top; node.scrollLeft = left; }
  }
  if (pointed && !pointed.isConnected) point(null);
  place.querySelectorAll('textarea.grow').forEach(grow);
  if (!key) return;
  const again = place.querySelector(`[data-key="${CSS.escape(key)}"]`);
  if (!again) return;
  if (typed !== null) again.value = typed;
  again.focus({ preventScroll: true });
  try { if (range && range[0] !== null) again.setSelectionRange(...range); } catch { /* not a text field */ }
}

export function grow(node) {
  node.style.height = 'auto';
  node.style.height = node.scrollHeight + 2 + 'px';
}
addEventListener('resize', () => document.querySelectorAll('textarea.grow').forEach(grow));
export const growing = (given) => h('textarea.grow', { rows: 1, oninput: (e) => grow(e.target), ...given });

// -- what a control does, and the key that does it too ---------------------------------------

// It repeats the name of what is pointed at: a screen reader has it already.
const tip = h('div', { id: 'tip', 'aria-hidden': 'true' });
let pointed = null;
let soon = 0;

function point(node) {
  clearTimeout(soon);
  if (node === pointed) return;
  pointed = node;
  tip.classList.remove('on');
  if (!node) return;
  soon = setTimeout(() => {
    if (!node.isConnected || pointed !== node) return;
    const whole = node.dataset.whole !== undefined;
    if (whole && node.scrollWidth <= node.clientWidth) return;
    tip.replaceChildren(h('span', {}, whole ? node.value || node.textContent : node.dataset.tip), ...(node.dataset.keys ? keys(node.dataset.keys) : []));
    document.body.append(tip);
    const at = node.getBoundingClientRect();
    const own = tip.getBoundingClientRect();
    const under = at.bottom + own.height + 12 < innerHeight;
    tip.style.top = (under ? at.bottom + 8 : at.top - own.height - 8) + 'px';
    tip.style.left = Math.max(8, Math.min(innerWidth - own.width - 8, at.left + at.width / 2 - own.width / 2)) + 'px';
    tip.classList.add('on');
  }, 350);
}
const told = (event) => event.target.closest && event.target.closest('[data-tip], [data-whole]');
document.addEventListener('pointerover', (event) => point(told(event)));
document.documentElement.addEventListener('pointerleave', () => point(null));
document.addEventListener('focusin', (event) => point(event.target.matches(':focus-visible') ? told(event) : null));
for (const name of ['pointerdown', 'keydown', 'focusout', 'scroll']) document.addEventListener(name, () => point(null), true);

let toasts;
export function toast(text, kind = 'ok', act = null) {
  toasts = toasts || document.getElementById('toasts');
  const node = h('div.toast', { class: kind, role: kind === 'bad' ? 'alert' : 'status' },
    h('span', {}, text),
    act && h('button.link', { type: 'button', onclick: () => { node.remove(); act.run(); } }, act.label));
  toasts.append(node);
  while (toasts.children.length > 3) toasts.firstChild.remove();
  setTimeout(() => { node.classList.add('gone'); setTimeout(() => node.remove(), 220); }, kind === 'bad' ? 7000 : 2600);
}

/** Copies a text, or the promise of one: some browsers only let a page copy during the click itself. */
export async function copy(given) {
  try {
    if (typeof given === 'string') await navigator.clipboard.writeText(given);
    else {
      const blob = given.then((text) => new Blob([text], { type: 'text/plain' }));
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob })]);
    }
  } catch {
    const field = h('textarea', { value: await given, class: 'offscreen' });
    document.body.append(field);
    field.select();
    let copied = false;
    try { copied = document.execCommand('copy'); } finally { field.remove(); }
    if (!copied) {
      toast(t('Copie impossible : sélectionne le texte et copie-le.', 'Could not copy: select the text and copy it.'), 'bad');
      return;
    }
  }
  toast(t('Copié', 'Copied'));
}

export function download(name, text) {
  const link = h('a', { href: URL.createObjectURL(new Blob([text], { type: name.endsWith('.svg') ? 'image/svg+xml' : 'application/json' })), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** A dialog that gives the focus back, and closes with Escape or a click outside. */
export function dialog(label, ...children) {
  const before = document.activeElement;
  const box = h('dialog', { 'aria-label': label }, ...children);
  box.addEventListener('click', (event) => { if (event.target === box) box.close(); });
  box.addEventListener('close', () => { box.remove(); if (before && before.isConnected) before.focus(); });
  document.body.append(box);
  box.showModal();
  return box;
}

export function bars(values, label = '') {
  return h('div.wave', label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': 'true' },
    values.map((value) => h('i', { style: { '--v': Math.max(0.04, value) } })));
}

/** One of a few, as radio buttons a keyboard understands. */
export function choices(name, label, options, chosen, pick) {
  return h('div.choices', { role: 'radiogroup', 'aria-label': label, class: 'c-' + name },
    options.map(([value, content, title, tip]) => h('label.choice', { class: value === chosen ? 'on' : '', 'data-tip': tip },
      h('input', { type: 'radio', name, value, checked: value === chosen, 'data-key': name + value,
        'aria-label': title || value, onchange: () => pick(value) }), content)));
}

/** The video, in a phone, with our own controls. */
export function player(src, poster, marks = []) {
  const video = h('video', { src, poster, playsInline: true, preload: 'metadata', 'aria-label': t('La vidéo', 'The video') });
  const clock = h('span.mono', {}, '00:00:00');
  const total = h('span.mono.dim', {}, '');
  const head = h('i.head');
  const toggle = () => (video.paused ? video.play().catch(() => {}) : video.pause());
  const press = iconButton('play', t('Lecture', 'Play'), { onclick: toggle });
  const quiet = iconButton('sound', t('Couper le son', 'Mute'), { onclick: () => {
    video.muted = !video.muted;
    quiet.replaceChildren(icon(video.muted ? 'mute' : 'sound'));
  } });
  const bar = h('input.seek', { type: 'range', min: '0', max: '1', step: '0.001', value: '0', 'aria-label': t('Position', 'Position') });
  const rail = h('div.rail', {}, marks.map((at) => h('i.tick', { style: { left: at * 100 + '%' } })), head, bar);
  const paint = () => {
    const part = video.duration ? video.currentTime / video.duration : 0;
    clock.textContent = timecode(video.currentTime);
    head.style.left = part * 100 + '%';
    if (document.activeElement !== bar || !video.paused) bar.value = part;
    if (!video.paused) requestAnimationFrame(paint);
  };
  bar.addEventListener('input', () => { if (video.duration) { video.currentTime = bar.value * video.duration; paint(); } });
  video.addEventListener('loadedmetadata', () => { total.textContent = timecode(video.duration); });
  video.addEventListener('seeked', paint);
  for (const name of ['play', 'pause', 'ended']) {
    video.addEventListener(name, () => { press.replaceChildren(icon(video.paused ? 'play' : 'pause')); paint(); });
  }
  video.addEventListener('click', toggle);
  return h('div.player', {}, h('div.phone', {}, video),
    h('div.controls', {}, press, clock, rail, total, quiet));
}

/** The marks a film is cut on, thrown in the air. Once per finished video, and never for who asked for calm. */
export function celebrate(place) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  for (let at = 0; at < 36; at += 1) {
    const angle = at / 36 * Math.PI * 2;
    const far = 220 + (at * 71 % 160);
    const mark = h('i.confetti', { 'aria-hidden': 'true', style: { '--c': ['var(--mark)', 'var(--type)', 'var(--tomato)'][at % 3] } });
    place.append(mark);
    const [x, y] = [Math.cos(angle) * far, Math.sin(angle) * far * 1.25];
    const turn = at * 97 % 360;
    mark.animate([
      { opacity: 0, transform: `translate(-50%, -50%) rotate(${turn}deg) scale(.4)` },
      { opacity: 1, transform: `translate(calc(-50% + ${x * 0.8}px), calc(-50% + ${y * 0.8}px)) rotate(${turn + 90}deg) scale(1)`, offset: 0.4 },
      { opacity: 0, transform: `translate(calc(-50% + ${x}px), calc(-50% + ${y + 90}px)) rotate(${turn + 160}deg) scale(.8)` },
    ], { duration: 1500 + at * 71 % 500, easing: 'cubic-bezier(.2, .7, .3, 1)' }).finished.then(() => mark.remove(), () => {});
  }
}
