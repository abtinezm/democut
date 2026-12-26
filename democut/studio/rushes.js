// What was given, and what DemoCut understood of it.

import { call, fileUrl, studio } from './api.js';
import { boardScenes, complain, draw, filmPage, fromFolder, loadBoard, pickScene, refresh, take, tryExample, update, words, working, writeStory } from './app.js';
import { gallery } from './home.js';
import { bytes, kindName, many, said, seconds, t } from './i18n.js';
import { bars, button, h, icon, iconButton, line, picture, timecode, toast } from './ui.js';

const looks = new Map();        // project/input -> what was understood, or a promise of it
const WHOLE = 14;       // lines of a text that is alone here
let chosen = null;
let moment = 0;
const unfolded = new Set();        // what was opened stays open, from one file to the next

function look(app, input) {
  const key = app.project.id + '/' + input.id + '/' + input.added;
  if (!looks.has(key)) {
    looks.set(key, null);
    studio('look', { project: app.project.id, input: input.id })
      .then((seen) => looks.set(key, seen), (error) => looks.set(key, { failed: said(error.message) }))
      .then(draw);
  }
  return looks.get(key);
}

const url = (app, input, path) => fileUrl(app.project.id, path, input.added);
const moving = (input) => input.media && input.media.duration > 0 && input.media.width > 0;

function strip(app, input, seen) {
  if (!seen) return h('div.strip.wait', { role: 'status', 'aria-label': t('Je regarde…', 'Looking…') });
  if (seen.failed) return h('div.strip.none', {}, h('span', {}, seen.failed));
  if (seen.frames.length) {
    const total = input.media.duration;
    return h('div.strip', {}, seen.frames.map((frame) => h('span.frame', {}, picture(url(app, input, frame.file), '', { key: 'strip' }))),
      seen.moments.slice(1).map((at) => h('i.cutmark', { style: { left: at / total * 100 + '%' } })));
  }
  if (seen.peaks.length) return h('div.strip.sound', {}, bars(seen.peaks, t('Forme d’onde', 'Waveform')));
  if (seen.still) {
    return h('div.strip.photo', {}, h('span.frame', {}, picture(url(app, input, seen.still), '', { key: 'strip' })),
      seen.text.length ? h('ul.words', {}, seen.text.slice(0, 12).map((item) => h('li', {}, item.text))) : null);
  }
  const read = seen.excerpt.slice(0, app.project.inputs.length > 1 ? 7 : WHOLE);
  const ran = (text) => seen.commands.some((item) => text.replace(/^[$>%#]\s*/, '').trim() === item);
  return h('div.strip.paper', {}, h('pre', {}, read.map((text, at) => [at ? '\n' : '', ran(text) ? h('b', {}, text) : text])));
}

function facts(input, seen) {
  const media = input.media || {};
  // Of a video one sees that it is one: its length says more.
  const list = [media.duration ? seconds(media.duration) : /\.txt$/i.test(input.name) ? t('texte', 'text') : kindName(input.kind)];
  if (media.width) list.push(`${media.width}×${media.height}`);
  if (seen && seen.moments && seen.moments.length > 1) list.push(many(seen.moments.length, 'scène', 'scene'));
  if (seen && seen.lines) list.push(many(seen.lines, 'ligne', 'line'));
  if (seen && seen.commands && seen.commands.length) list.push(many(seen.commands.length, 'commande', 'command'));
  if (input.bytes) list.push(bytes(input.bytes));
  return list.join('  ·  ');
}

function move(app, input, by) {
  const ids = app.project.inputs.map((item) => item.id);
  const from = ids.indexOf(input.id);
  if (from + by < 0 || from + by >= ids.length) return;
  ids.splice(from + by, 0, ...ids.splice(from, 1));
  update({ order: ids });
}

async function remove(app, input) {
  try {
    await call('remove_input', { project: app.project.id, input: input.id });
    if (chosen === input.id) chosen = null;
    await refresh();
    toast(t('Retiré du projet', 'Removed from the project'));
    if (!app.plan) loadBoard();
  } catch (error) { complain(error); }
}

/** The scenes cut from an input: they quote its name or its place in the project. */
function comes(input, scene) {
  const text = JSON.stringify(scene);
  return text.includes(JSON.stringify(input.id)) || text.includes(input.name);
}

/** What the rushes became, as it really looks. The scenes of the chosen file stand out. */
export function film(app, title = '') {
  if (!app.board || app.board.sample) return null;
  const { inputs } = app.project;
  const scenes = boardScenes().map((item) => ({ ...item, from: inputs.find((input) => comes(input, item.scene)) }));
  const sorted = !title && inputs.length > 1 && scenes.some((item) => item.from && item.from.id === chosen);
  return h('section.film', {}, h('h2', {}, title || t('Dans la vidéo', 'In the video')),
    h('ol', {}, scenes.slice(0, 8).map((item, at) => h('li', {}, h('a', { href: `#/p/${app.project.id}/story`, class: sorted && !(item.from && item.from.id === chosen) ? 'other' : '',
      'data-key': 'film' + item.id, onclick: () => pickScene(item.id, true), 'data-tip': words(item.scene) || undefined, 'aria-label': `${t('Scène', 'Scene')} ${String(at + 1).padStart(2, '0')}  ${timecode(item.start)}` },
    h('span.thumb', {}, item.src ? picture(item.src, '', { key: 'film' + item.id }) : h('span.wait')),
    h('span.mono', {}, String(at + 1).padStart(2, '0') + '  ' + timecode(item.start)))))));
}

let dragged = null;
function track(app, input, at) {
  const seen = look(app, input);
  const best = app.project.highlight && app.project.highlight.input === input.id;
  return h('li.track', { class: (input.id === chosen ? 'on' : '') + (app.project.inputs.length === 1 ? ' lone' : ''), draggable: true,
    ondragstart: (event) => { dragged = input.id; event.dataTransfer.setData('text/x-democut', input.id); event.dataTransfer.effectAllowed = 'move'; },
    ondragover: (event) => { if (dragged && dragged !== input.id) { event.preventDefault(); event.currentTarget.classList.add('here'); } },
    ondragleave: (event) => event.currentTarget.classList.remove('here'),
    ondrop: (event) => {
      if (!dragged) return;
      event.preventDefault();
      const ids = app.project.inputs.map((item) => item.id).filter((id) => id !== dragged);
      ids.splice(at, 0, dragged);
      dragged = null;
      update({ order: ids });
    }, ondragend: () => { dragged = null; } },
  h('button.pick', { type: 'button', 'data-key': 'in' + input.id, 'aria-pressed': input.id === chosen ? 'true' : 'false',
    onclick: () => { chosen = input.id; moment = 0; draw(); } },
  h('span.track-head', {}, h('span.mono.no', {}, String(at + 1).padStart(2, '0')), line(input.name),
    best && h('span.stamp', {}, t('Temps fort', 'Money shot')), h('span.mono.dim.facts', {}, facts(input, seen))),
  strip(app, input, seen)),
  h('div.track-acts', {},
    iconButton('up', t('Monter dans la liste', 'Move up'), { disabled: at === 0, 'data-key': 'up' + input.id, 'aria-label': t('Monter dans la liste : ', 'Move up: ') + input.name, onclick: () => move(app, input, -1) }),
    iconButton('down', t('Descendre dans la liste', 'Move down'), { disabled: at === app.project.inputs.length - 1, 'data-key': 'dn' + input.id, 'aria-label': t('Descendre dans la liste : ', 'Move down: ') + input.name, onclick: () => move(app, input, 1) }),
    iconButton('close', t('Retirer du projet', 'Remove'), { 'data-key': 'rm' + input.id, 'aria-label': t('Retirer du projet : ', 'Remove: ') + input.name, onclick: () => remove(app, input) })));
}

function nearest(frames, at) {
  return frames.reduce((one, two) => (Math.abs(two.at - at) < Math.abs(one.at - at) ? two : one));
}

/** What a text becomes: its first scene, or the look it will get. */
function becomes(app, input) {
  const at = boardScenes().findIndex((item) => item.src && comes(input, item.scene));
  const scene = boardScenes()[at];
  const sample = !app.plan && app.board && app.board.sample ? app.board.scenes[0] : null;
  const src = scene ? scene.src : sample && fileUrl(app.project.id, sample.file);
  if (!src) return null;
  return h('figure.becomes', {}, h('div.big.tall', {}, picture(src, '', { key: 'becomes' })),
    h('figcaption', {}, scene ? t(`Scène ${String(at + 1).padStart(2, '0')}, tirée de ce fichier`, `Scene ${String(at + 1).padStart(2, '0')}, made from this file`) : t('Un exemple dans ton style', 'An example in your look')));
}

/** What was read, a line away: the picture and the moment stay in sight. */
const folded = (name, title, count, ...inside) => h('details.more', { open: unfolded.has(name), ontoggle: (event) => { unfolded[event.target.open ? 'add' : 'delete'](name); } },
  h('summary', { 'data-key': 'fold' + name }, icon('fold'), h('span', {}, title), h('span.mono', {}, String(count))), ...inside);

function inspector(app) {
  const input = app.project.inputs.find((item) => item.id === chosen);
  if (!input) return null;
  const seen = look(app, input);
  // A short text, alone, is whole in its strip: there is nothing more to say beside it.
  if (seen && !seen.failed && app.project.inputs.length === 1 && !seen.frames.length && !seen.still && !seen.peaks.length && seen.lines <= WHOLE) return null;
  if (!seen || seen.failed) return h('aside.inspect', {}, h('h2', {}, input.name), seen ? h('p.dim', {}, seen.failed) : h('div.big.wait', { role: 'status', 'aria-label': t('Je regarde ce fichier…', 'Looking at this file…'), style: { height: '320px' } }));
  const best = app.project.highlight && app.project.highlight.input === input.id ? app.project.highlight : null;
  const visual = seen.frames.length || seen.still;
  let view = null;
  if (moving(input)) {
    const video = h('video', { src: url(app, input, input.file || ''), muted: true, playsInline: true, controls: true, preload: 'metadata', 'aria-label': input.name, poster: url(app, input, nearest(seen.frames, moment).file) });
    video.addEventListener('loadedmetadata', () => { if (moment) video.currentTime = moment; });
    view = input.file ? video : picture(url(app, input, nearest(seen.frames, moment).file), '', { key: 'big' });
  } else if (seen.still) view = picture(url(app, input, seen.still), input.name, { key: 'big' });
  const said_ = seen.text;
  return h('aside.inspect', { 'data-scroll': 'inspect', 'aria-label': input.name },
    view && h('div.big', { class: input.media.height > input.media.width ? 'tall' : '' }, view),
    seen.peaks.length ? h('div.big.audio', {}, bars(seen.peaks), h('audio', { controls: true, src: url(app, input, input.file || '') })) : null,
    !view && !seen.peaks.length ? becomes(app, input) : null,
    h('h2', {}, input.name),
    input.credit && h('p.hint', {}, t('Crédit ajouté au post : ', 'Credit added to the post: ') + input.credit),
    input.seen_on && h('p.hint', {}, (moving(input) ? t('Page filmée le ', 'Page filmed on ') : t('Photo du site prise le ', 'Picture of the site taken on ')) + input.seen_on),
    seen.moments.length > 1 && h('section', {}, h('h3', {}, t('Scènes repérées', 'Scenes found')),
      h('div.chips', {}, seen.moments.map((at) => h('button.chip.mono', { type: 'button', class: at === moment ? 'on' : '', 'data-key': 'at' + at, onclick: () => { moment = at; draw(); } }, timecode(at))))),
    visual && h('div.mark', {}, h('button.btn.money', { type: 'button', class: best ? 'on' : '', 'aria-pressed': best ? 'true' : 'false', 'data-key': 'money',
      onclick: () => update({ highlight: best && (!moving(input) || best.at === moment || !moment) ? null : { input: input.id, ...(moving(input) ? { at: moment } : {}) } }) },
    icon(best ? 'starred' : 'star'), h('span', {}, best ? t('C’est le temps fort', 'This is the money shot') + (best.at ? ' · ' + timecode(best.at) : '') : t('Marquer le temps fort', 'Mark the money shot'))),
    !best && h('p.hint', {}, t('L’image que tout le monde doit retenir. Elle ouvre la vidéo.', 'The picture everybody must remember. It opens the video.'))),
    said_.length ? folded('read', t('Texte lu à l’image', 'Text read in the picture'), said_.length, h('ul.read', {}, said_.slice(0, 18).map((item) => h('li', {}, item.text)))) : null,
    seen.commands.length ? h('section', {}, h('h3', {}, t('Commandes trouvées', 'Commands found')), seen.commands.map((item) => h('code.cmd', {}, item))) : null,
    seen.sentences.length ? h('section', {}, h('h3', {}, t('Ce que j’en retiens', 'What I keep of it')), seen.sentences.map((item) => h('p.quote', {}, item))) : null,
    // Alone, a short text is already whole in its strip.
    seen.excerpt.length && (app.project.inputs.length > 1 || seen.lines > WHOLE) ? folded('excerpt', t('Extrait', 'Excerpt'), many(seen.excerpt.length, 'ligne', 'line'), h('pre.excerpt', { tabindex: '0', 'aria-label': t('Extrait', 'Excerpt') }, seen.excerpt.join('\n'))) : null);
}

const form = (link) => h('form', { onsubmit: (event) => { event.preventDefault(); if (link.value.trim()) { take([], [link.value.trim()]); link.value = ''; } } }, link);

/** Films the page whose address is in the field beside it. */
const filmer = (app, link, label) => button(label, { 'data-key': 'filmpage', 'aria-label': t('Filmer la page à cette adresse', 'Film the page at this address'), disabled: Boolean(app.busy),
  'data-tip': t('Un site public, ou ton app sur localhost', 'A public site, or your app on localhost'),
  onclick: () => { const url = link.value.trim(); if (!url) return link.focus(); link.value = ''; return filmPage(url); } }, 'film');

export function view(app) {
  const inputs = app.project.inputs;
  if (!inputs.some((item) => item.id === chosen)) { chosen = inputs.length ? inputs[0].id : null; moment = 0; }
  const files = h('input', { type: 'file', multiple: true, hidden: true, id: 'files', onchange: () => take([...files.files]) });
  const folder = h('input', { type: 'file', hidden: true, id: 'folder', onchange: () => take(fromFolder(folder.files)) });
  folder.webkitdirectory = true;
  const link = h('input', { type: 'text', 'data-key': 'link', 'data-live': '', spellcheck: 'false', autocomplete: 'off',
    'aria-label': t('Adresse ou chemin', 'Address or path'), placeholder: t('Adresse ou chemin', 'Address or path') });
  const add = h('div.add', {}, button(t('Ajouter', 'Add'), { onclick: () => files.click(), 'data-key': 'add' }, 'plus'),
    button(t('Dossier', 'Folder'), { onclick: () => folder.click(), 'data-key': 'addf' }, 'folder'),
    form(link), filmer(app, link, t('Filmer', 'Film')), files, folder);
  const uploads = app.uploads.map((item) => h('li.track.coming', {}, h('span.track-head', {}, line(item.name),
    h('span.mono.dim', {}, item.part === null ? t('lecture…', 'reading…') : Math.round(item.part * 100) + ' %')), h('i.fill', { class: item.part === null ? 'reading' : '', style: { '--p': item.part || 0 } })));
  if (!inputs.length && !uploads.length) {
    return h('div.empty', {}, h('div.say', {}, h('h1', {}, t('Tout commence par une ', 'It all starts with a '), h('em', {}, t('image vraie', 'real picture'))),
      h('p', {}, t('Filme ton écran trente secondes, sans parler, sans refaire. Ou dépose des captures, un GIF, un README.', 'Film your screen for thirty seconds, without a word, in one go. Or drop screenshots, a GIF, a README.')),
      h('div.row', {}, button(t('Choisir des fichiers', 'Choose files'), { class: 'main big', onclick: () => files.click(), 'data-key': 'add' }, 'plus'),
        button(t('Essayer avec un exemple', 'Try with an example'), { class: 'big', onclick: tryExample, 'data-key': 'try' }, 'play')),
      h('div.add', {}, button(t('Un dossier', 'A folder'), { onclick: () => folder.click(), 'data-key': 'addf' }, 'folder'), form(link), filmer(app, link, t('Filmer la page', 'Film the page')), files, folder), app.busy && working()), gallery());
  }
  const seen = inputs.some((input) => input.media && input.media.width);
  const beside = inspector(app);
  return h('div.split', { class: beside ? '' : 'alone' },
    h('section.tracks', { 'data-scroll': 'tracks' },
      h('div.screen-head', {}, h('h1', {}, t('Tes rushes', 'Your rushes')), add),
      h('ol', {}, inputs.map((input, at) => track(app, input, at)), uploads),
      app.found.map((note) => h('p.careful', {}, icon('warn'), said(note))),
      h('div.next', {},
        app.busy ? working()
          : app.plan
            ? h('a.btn.main.big', { href: `#/p/${app.project.id}/story`, 'data-key': 'see' }, h('span', {}, t('Voir l’histoire', 'See the story')), icon('arrow'))
            : button(t('Monter une première version', 'Cut a first version'), { class: 'main big', id: 'write', disabled: !inputs.length || uploads.length > 0, onclick: writeStory }, 'arrow'),
        h('p.hint', {}, app.plan ? t('Ces rushes nourrissent la prochaine version.', 'These feed the next version.')
          : t('DemoCut choisit les moments, écrit les textes à partir de tes documents, et tu corriges.', 'DemoCut picks the moments, writes from your documents, and you correct.'))),
      app.plan ? film(app) : h('div.become', {}, h('div.say', {}, h('h2', {}, seen ? t('Ce que ça devient', 'What it becomes') : t('Ajoute ce qu’on doit voir', 'Add what must be seen')),
        h('p', {}, seen ? t('Une autre prise, une capture, ta voix ou un README donnent plus de choix au montage.', 'Another take, a screenshot, your voice or a README give the cut more to choose from.')
          : t('Le texte suffit pour une première version. Avec une capture ou un rush, on voit aussi ton produit.', 'Text is enough for a first version. With a screenshot or a recording, your product is seen too.')),
        button(seen ? t('Ajouter un rush', 'Add a file') : t('Ajouter une image', 'Add a picture'), { 'data-key': 'more', onclick: () => files.click() }, 'plus')), gallery())),
    beside);
}
