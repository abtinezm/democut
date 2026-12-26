// The look: every knob on the left, what it does to the user's own scenes on the right, live.

import { call, fileUrl, studio } from './api.js';
import { accentHex, app, boardScenes, complain, draw, light, loadBoard, nextScene, queue, setLook, undo } from './app.js';
import { said, t } from './i18n.js';
import { button, choices, dialog, download, h, hexField, iconButton, picture, toast } from './ui.js';

const FILE = 'democut.style.json';
const HOUSE = 'salle-de-montage';
export const lookOf = (style) => app.looks.find((item) => item.slug === style.look);
// Ways to wear the house look. The names are what the eye gets, not what the knobs say.
const STARTS = [
  ['Salle de montage', 'Cutting room', { accent: 'volt', base: 'ink', type: 'maison', energy: 'normal', captions: 'surligne', stickers: 'beaucoup', grain: 0.05 }],
  ['Affiche', 'Poster', { accent: 'flash', base: 'paper', type: 'brut', energy: 'punchy', captions: 'surligne', stickers: 'beaucoup', grain: 0.06 }],
  ['Revue', 'Magazine', { accent: 'orange', base: 'paper', type: 'editorial', energy: 'calme', captions: 'souligne', stickers: 'peu', grain: 0.03 }],
  ['Nuit blanche', 'All-nighter', { accent: 'signal', base: 'ink', type: 'brut', energy: 'punchy', captions: 'couleur', stickers: 'peu', grain: 0.08 }],
];
const NAMES = {
  ink: ['Encre', 'Ink'], paper: ['Papier', 'Paper'], maison: ['Maison', 'House'], brut: ['Brut', 'Raw'], editorial: ['Éditorial', 'Editorial'],
  calme: ['Calme', 'Calm'], normal: ['Normal', 'Normal'], punchy: ['Punchy', 'Punchy'], surligne: ['Surligné', 'Marked'], souligne: ['Souligné', 'Underlined'], couleur: ['En couleur', 'Coloured'],
  off: ['Aucun', 'None'], peu: ['Un peu', 'A few'], beaucoup: ['Beaucoup', 'Plenty'],
};
export const name = (value) => (NAMES[value] ? t(...NAMES[value]) : value);
let saving = 0;

const same = (one, two) => Object.keys({ ...one, ...two }).every((key) => String(one[key]).toLowerCase() === String(two[key]).toLowerCase());

/** The room changes at once, the server a moment later, the pictures when they are drawn. */
export function apply(change) {
  // A colour dragged across the picker is one change.
  if (!saving) app.past.push({ style: app.project.style });
  app.project.style = change.look ? change : { ...app.project.style, ...change };
  app.boardBusy = Boolean(app.board);
  draw();
  clearTimeout(saving);
  saving = setTimeout(() => {
    saving = 0;
    queue(() => setLook(app.project.style));
  }, 260);
}

/** Any look takes a colour of one's own: a brand's, most often. */
function ownColour() {
  const { accent } = app.project.style;
  const own = /^#/.test(accent || '');
  const hex = own ? accent : app.project.shades.accent;
  const custom = h('input', { type: 'color', value: hex.toLowerCase(), 'data-key': 'colour', id: 'colour', 'aria-label': t('Ta couleur', 'Your colour'), oninput: (event) => apply({ accent: event.target.value.toUpperCase() }) });
  return h('div.own', { class: own ? 'on' : '', 'data-tip': t('N’importe quelle couleur, ajustée si besoin pour rester lisible', 'Any colour, adjusted if needed to stay readable') }, h('label', {}, custom, h('span', {}, t('La tienne', 'Yours'))),
    hexField(t('Ta couleur, en hexadécimal', 'Your colour, in hexadecimal'), hex, (value) => apply({ accent: value })));
}

const accents = () => h('div.accents', {},
  choices('accent', t('Couleur', 'Colour'), Object.entries(app.accents).map(([id, hex]) => [id, h('i', { style: { background: hex } }), id]), app.project.style.accent, (value) => apply({ accent: value })), ownColour());

/** A line per thing the engine had to change for the eye, with both colours. */
function adjusted() {
  const list = app.lookNotes.map((text) => {
    const pair = /(#[0-9A-F]{6}) -> (#[0-9A-F]{6})/i.exec(text);
    return h('li', { 'data-tip': said(text) }, pair ? [h('i', { style: { background: pair[1] } }), h('i', { style: { background: pair[2] } }),
      h('span', {}, /aplats/.test(text) ? t('Aplats ajustés pour rester vifs', 'Areas adjusted to stay vivid') : t('Texte ajusté pour rester lisible', 'Type adjusted to stay readable'))] : h('span', {}, said(text)));
  });
  return list.length ? h('ul.adjusted', { 'aria-live': 'polite' }, list) : null;
}

const knob = (label, content) => h('div.knob', {}, h('h2', {}, label), content);
const cuts = { calme: [34, 40, 26], normal: [18, 24, 14, 26, 18], punchy: [9, 14, 7, 11, 16, 8, 12, 10, 13] };

/** A knob a look brought with it: its options with their colours, or a slider between its bounds. */
function dial(item) {
  const value = app.project.style[item.name];
  const label = t(item.label, item.label_en);
  const pick = (chosen) => apply({ [item.name]: chosen });
  if (item.type === 'range') {
    const shown = item.max <= 1.5 && item.step < 1 ? Math.round(value * 100) + ' %' : String(value);
    return knob(label, h('label.range', {}, h('input', { type: 'range', min: String(item.min), max: String(item.max), step: String(item.step), value: String(value), 'data-key': item.name, 'aria-label': label, oninput: (event) => pick(Number(event.target.value)) }), h('span.mono', {}, shown)));
  }
  return knob(label, choices(item.options[0].colours ? 'shades' : 'words', label, item.options.map((option) => {
    const said = t(option.label, option.label_en);
    return [option.value, [option.colours && h('span.inks', {}, option.colours.map((hex) => h('i', { style: { background: hex } }))), h('span', {}, said)], said];
  }), value, pick));
}

function controls() {
  const { style } = app.project;
  const pick = (key) => (value) => apply({ [key]: value });
  if (style.look !== HOUSE) {
    const dials = lookOf(style).knobs;
    return [...dials.filter((item) => item.type === 'choice').map(dial), knob(t('Ta couleur', 'Your colour'), [ownColour(), adjusted()]),
      ...dials.filter((item) => item.type === 'range').map(dial)];
  }
  return [
    knob(t('Couleur', 'Colour'), [accents(), adjusted()]),
    knob(t('Fond', 'Ground'), choices('base', t('Fond', 'Ground'), ['ink', 'paper'].map((id) => [id, h('span.ground', { class: id }, name(id)), name(id)]), style.base, pick('base'))),
    knob(t('Caractères', 'Typefaces'), choices('type', t('Caractères', 'Typefaces'), ['maison', 'brut', 'editorial'].map((id) => [id, [h('span.face', { class: id }, t('Ta ', 'A '), h('em', {}, t('démo', 'demo'))), h('small', {}, name(id))], name(id)]), style.type, pick('type'))),
    knob(t('Énergie', 'Energy'), choices('energy', t('Énergie', 'Energy'), ['calme', 'normal', 'punchy'].map((id) => [id, [h('span.cuts', {}, cuts[id].map((wide) => h('i', { style: { flex: `${wide} 1 0` } }))), h('small', {}, name(id))], name(id)]), style.energy, pick('energy'))),
    knob(t('Sous-titres', 'Captions'), choices('captions', t('Sous-titres', 'Captions'), ['surligne', 'souligne', 'couleur'].map((id) => [id, [h('span.cap', { class: id }, t('le ', 'the '), h('b', {}, t('mot', 'word'))), h('small', {}, name(id))], name(id)]), style.captions, pick('captions'))),
    knob(t('Tampons et emoji', 'Stamps and emoji'), choices('stickers', t('Tampons et emoji', 'Stamps and emoji'), ['off', 'peu', 'beaucoup'].map((id) => [id, name(id), name(id)]), style.stickers, pick('stickers'))),
    knob(t('Grain', 'Grain'), h('label.range', {}, h('input', { type: 'range', min: '0', max: '0.12', step: '0.01', value: String(style.grain), 'data-key': 'grain', 'aria-label': t('Grain', 'Grain'), oninput: (event) => apply({ grain: Number(event.target.value) }) }), h('span.mono', {}, Math.round(style.grain * 100) + ' %'))),
  ];
}

const chip = (label, style, shades, more) => h('span.look', { class: same(style, app.project.style) ? 'on' : '' },
  h('button', { type: 'button', 'data-key': 'l' + label, onclick: () => apply(style) }, h('i', { style: { '--g': shades.ground, '--c': shades.accent } }), h('span', {}, label)), more);

/** Keeping a look for the next video, or taking one from somewhere else. */
function keep() {
  const file = h('input', { type: 'file', accept: '.json,application/json', hidden: true, id: 'style-file', onchange: async () => {
    try {
      const given = JSON.parse(await file.files[0].text());
      await queue(async () => {
        const before = app.project.style;
        await setLook(given.style || given);
        app.past.push({ style: before });
        box.close();
        toast(t('Style chargé', 'Look loaded'), 'ok', { label: t('Annuler', 'Undo'), run: undo });
      });
    } catch { toast(t('Ce fichier n’est pas un style DemoCut', 'This file is not a DemoCut look'), 'bad'); }
  } });
  const label = h('input', { type: 'text', 'data-key': 'lookname', 'data-live': '', maxlength: '40', placeholder: t('Nom du style', 'Name of the look'), 'aria-label': t('Nom du style', 'Name of the look') });
  const save = async (event) => {
    event.preventDefault();
    if (!label.value.trim()) return label.focus();
    try {
      Object.assign(app.about, await studio('save_look', { name: label.value.trim(), style: app.project.style }));
      box.close();
      draw();
      toast(t('Style enregistré', 'Look saved'));
    } catch (error) { complain(error); }
  };
  const box = dialog(t('Garder ce style', 'Keep this look'), h('div.sheet-box', {}, h('h2', {}, t('Garder ce ', 'Keep this '), h('em', {}, t('style', 'look'))),
    h('p', {}, t('Il rejoint les styles proposés ici, pour tes prochaines vidéos.', 'It joins the looks offered here, for your next videos.')),
    h('form', { onsubmit: save }, label, button(t('Enregistrer', 'Save'), { type: 'submit', class: 'main' })),
    h('div.row', {}, button(t('Exporter en fichier', 'Export as a file'), { onclick: () => download(FILE, JSON.stringify(app.project.style, null, 2) + '\n') }, 'down'),
      button(t('Charger un fichier', 'Load a file'), { onclick: () => file.click() }, 'folder')), file));
  label.focus();
}

const GROUNDS = { ink: '#0D0D0F', paper: '#F3EFE6' };
/** The art directions, each by a frame it really rendered, then what was kept and the way to keep one. */
const presets = () => h('section.looks', {},
  h('div.gallery-row', { role: 'radiogroup', 'aria-label': t('Direction artistique', 'Art direction'), 'data-scroll': 'gallery' }, app.looks.map((item) => {
    const on = item.slug === app.project.style.look;
    return h('label.still', { class: on ? 'on' : '', 'data-tip': t(item.tone, item.tone_en) },
      h('input', { type: 'radio', name: 'look', value: item.slug, checked: on, 'data-key': 'look' + item.slug, 'aria-label': item.name + '. ' + t(item.tone, item.tone_en), onchange: () => apply({ look: item.slug, ...Object.fromEntries(item.knobs.map((one) => [one.name, one.default])) }) }),
      picture(`/looks/${item.slug}.jpg`, ''), h('span', {}, item.name));
  })),
  h('div.kept', {}, h('div.look-row', { 'data-scroll': 'looks' },
    app.project.style.look === HOUSE && STARTS.map(([fr, en, style]) => chip(t(fr, en), { look: HOUSE, ...style }, { ground: GROUNDS[style.base], accent: accentHex(style.accent) })),
    app.about.looks.map((item) => chip(item.name, item.style, item.shades, iconButton('close', t('Oublier ', 'Forget ') + item.name, { onclick: async () => { Object.assign(app.about, await studio('forget_look', { name: item.name })); draw(); } })))),
  button(t('Garder ce style', 'Keep this look'), { class: 'low', 'data-key': 'keep', onclick: keep }, 'star')));

/** The user's scenes, or the sample's while there are none. */
const shown = () => (app.board && app.board.sample ? app.board.scenes.map((item) => ({ ...item, src: fileUrl(app.project.id, item.file) })) : boardScenes());
export const step = (by) => nextScene(by, shown().map((item) => item.id));

function stage() {
  const scenes = shown();
  if (!scenes.length) return h('div.stage', {}, h('p.dim', {}, app.boardError ? said(app.boardError.message) : t('Ajoute un rush pour voir ton style dessus.', 'Add a recording to see your look on it.')));
  const at = Math.max(0, scenes.findIndex((item) => item.id === app.scene));
  const side = (item, where) => h('button.beside', { type: 'button', class: where, disabled: !item, tabindex: '-1', 'aria-hidden': item ? undefined : 'true', 'aria-label': where === 'before' ? t('Scène précédente', 'Previous scene') : t('Scène suivante', 'Next scene'), 'data-tip': where === 'before' ? t('Scène précédente', 'Previous scene') : t('Scène suivante', 'Next scene'), 'data-keys': where === 'before' ? '←' : '→', onclick: () => step(where === 'before' ? -1 : 1) }, item && item.src && picture(item.src, '', { key: where }));
  // The video loops: so does what surrounds a scene.
  const beside = (by) => (scenes.length > 2 ? scenes[(at + by + scenes.length) % scenes.length] : scenes[at + by]);
  return h('div.stage', { class: app.boardBusy ? 'busy' : '' }, side(beside(-1), 'before'),
    h('div.phone', {}, scenes[at].src ? picture(scenes[at].src, t('Aperçu de la scène ', 'Preview of scene ') + (at + 1), { key: 'phone' }) : h('span.wait', { 'aria-hidden': 'true' })),
    side(beside(1), 'after'),
    h('p.state', { role: 'status' }, app.boardError ? said(app.boardError.message) : app.boardBusy ? h('span.working', {}, t('Je redessine tes scènes…', 'Drawing your scenes again…')) : t('Aperçu réel, dessiné par le moteur de rendu', 'Real preview, drawn by the renderer')));
}

let kept = '';
/** The look in use may be the last of a long row: it is brought in sight, once. */
function reveal() {
  const on = [...document.querySelectorAll('.still.on, .look.on')];
  const label = on.map((item) => item.textContent).join();
  if (label !== kept) on.forEach((item) => item.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
  kept = label;
}
addEventListener('resize', () => { kept = ''; requestAnimationFrame(reveal); });

export function view() {
  requestAnimationFrame(reveal);
  return h('div.lab', { class: light(app.project.shades.accent) > 0.5 ? 'bright' : '' },
    h('section.knobs', { 'data-scroll': 'knobs' }, h('h1', {}, t('Le ', 'The '), h('em', {}, t('style', 'look'))), controls()),
    h('section.show', {}, presets(), stage()));
}

export function enter() {
  app.lookNotes = [];
  kept = '';
  if (!app.board) loadBoard();
  // Says at once what this accent already costs.
  queue(async () => {
    const done = await call('set_style', { project: app.project.id, style: {} });
    app.lookNotes = done.notes;
    draw();
  });
}
