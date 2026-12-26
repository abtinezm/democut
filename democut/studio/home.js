// The first screen: what DemoCut makes, a place to drop things, and what was being made.

import { fileUrl } from './api.js';
import { fromFolder, take, tryExample, working } from './app.js';
import { many, t } from './i18n.js';
import * as radar from './radar.js';
import * as series from './series.js';
import { button, h, line, picture } from './ui.js';

const CLIPS = [
  ['app-capture', 'Une app filmée', 'A filmed app'],
  ['cli', 'Une ligne de commande', 'A command line', 'Photo ajmexico, CC BY 2.0'],
  ['claude-skill', 'Une skill sans écran', 'A skill with no screen', 'Photo hill.josh, CC BY 2.0'],
];
// The clips that ship speak French: said wherever they stand, for whoever reads the screens in English.
const inFrench = () => t('Vidéo en français', 'Video in French');
/** Real renders, standing where a screen has nothing of the user's to show yet. */
export const gallery = () => h('div.gallery', {}, CLIPS.slice(0, 2).map(([name, fr, en, owed]) => h('figure', {},
  h('span.thumb', {}, picture(`/show/${name}.jpg`, t(fr, en), { key: 'gallery' })), h('figcaption', {}, t(fr, en), h('br'), inFrench(), owed && [h('br'), owed]))));

const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
let playing = 0;

/** Three seconds of one real render, then a cut to the next. */
function monitor() {
  const videos = CLIPS.map(([name], at) => h('video', { src: `/show/${name}.mp4`, poster: `/show/${name}.jpg`, muted: true,
    playsInline: true, preload: 'auto', class: at === playing ? 'on' : '', 'aria-hidden': 'true' }));
  const tabs = CLIPS.map(([name, fr, en], at) => h('button.take', { type: 'button', class: at === playing ? 'on' : '',
    'data-key': 'take' + name, 'aria-pressed': at === playing ? 'true' : 'false', 'aria-label': t(fr, en), 'data-tip': t(fr, en), onclick: () => cut(at) }, picture(`/show/${name}.jpg`, ''), h('i.left')));
  const label = h('strong', {}, t(CLIPS[playing][1], CLIPS[playing][2]));
  const owed = () => CLIPS[playing][3] || t('Monté par DemoCut, sans retouche', 'Cut by DemoCut, untouched');
  const about = () => `${inFrench()} · ${owed()}`;
  const origin = h('span', {}, about());
  const blade = h('i.blade');
  const screen = h('div.screen', {}, videos, blade);
  function cut(at) {
    const before = videos[playing];
    playing = at;
    videos.forEach((video, index) => {
      video.classList.toggle('on', index === at);
      video.classList.toggle('was', video === before && index !== at);
      tabs[index].classList.toggle('on', index === at);
      tabs[index].setAttribute('aria-pressed', String(index === at));
    });
    screen.classList.remove('cutting');
    void screen.offsetWidth;    // starts the blade again
    if (!calm) screen.classList.add('cutting');
    label.textContent = t(CLIPS[at][1], CLIPS[at][2]);
    origin.textContent = about();
    videos[at].currentTime = 0;
    if (!calm) videos[at].play().catch(() => {});
  }
  videos.forEach((video, at) => {
    video.addEventListener('ended', () => screen.isConnected && cut((at + 1) % videos.length));
    video.addEventListener('timeupdate', () => tabs[at].style.setProperty('--p', video.currentTime / (video.duration || 3)));
  });
  if (!calm) videos[playing].play().catch(() => {});
  return h('section.monitor', { 'aria-label': t('Vidéos montées par DemoCut', 'Videos cut by DemoCut') },
    h('div.takes', {}, tabs), screen,
    h('p.legend', {}, label, origin));
}

let kept = null;

function state(item) {
  if (item.state === 'rendering') return t('rendu en cours', 'rendering');
  if (item.state === 'video') return item.quality === 'final' ? t('montée', 'final cut') : t('brouillon monté', 'draft cut');
  if (item.state === 'plan') return many(item.scenes, 'scène', 'scene');
  return item.inputs ? many(item.inputs, 'rush', 'input', 'rushes') : t('vide', 'empty');
}

function when(text) {
  const past = (Date.now() - new Date(text)) / 1000;
  if (past < 90) return t('à l’instant', 'just now');
  if (past < 5400) return t(`il y a ${Math.round(past / 60)} min`, `${Math.round(past / 60)} min ago`);
  if (past < 129600) return t(`il y a ${Math.round(past / 3600)} h`, `${Math.round(past / 3600)} h ago`);
  return new Date(text).toLocaleDateString(t('fr-FR', 'en-GB'), { day: 'numeric', month: 'short' });
}

/** The whole thing in three moves. It goes away with the first project. */
const three = () => h('ol.three', { 'aria-label': t('Comment ça marche', 'How it works') }, [
  ['app-capture', t('Dépose', 'Drop'), t('Un rush, des images, un README ou une adresse.', 'A recording, images, a README or an address.')],
  ['cli', t('Règle', 'Tune'), t('L’histoire, le style et la voix, en direct.', 'The story, the style and the voice, live.')],
  ['claude-skill', t('Exporte', 'Export'), t('La vidéo, sa couverture et le texte du post.', 'The video, its cover and the text of the post.')],
].map(([name, title, text], at) => h('li', {}, h('span.thumb', {}, picture(`/show/${name}.jpg`, '', { key: 'three' })),
  h('strong', {}, h('span.mono', {}, String(at + 1)), title), h('p', {}, text))));

/** A project of the user's: its cover, its name, where it stands. */
export const reel = (item) => h('a.reel', { href: `#/p/${item.id}/${item.state === 'video' || item.state === 'rendering' ? 'render' : item.scenes ? 'story' : 'rushes'}`, 'data-key': 'r' + item.id },
  h('span.cover', { class: item.fits + (item.state === 'rendering' ? ' live' : '') }, item.cover
    ? picture(fileUrl(item.id, item.cover, item.updated), '')
    : h('span.mono', {}, item.name.slice(0, 2).toUpperCase())),
  h('span.about', {}, line(item.name), h('span', {}, state(item)), h('span.dim', {}, when(item.updated))));

function recent(app) {
  if (!app.projects) return h('section.recent');
  if (!app.projects.length) return h('section.recent', {}, three());
  return h('section.recent', {}, h('h2', {}, t('Reprendre', 'Pick up')),
    h('div.reels', { 'data-scroll': 'reels' }, app.projects.map(reel),
      app.projects.length < 3 && h('button.reel', { type: 'button', 'data-key': 'example', onclick: tryExample },
        h('span.cover', {}, picture('/show/cli.jpg', '', { key: 'example' })),
        h('span.about', {}, h('strong', {}, t('Un exemple', 'An example')), h('span', {}, t('Une commande et une voix', 'A command and a voice'))))));
}

export function view(app) {
  const files = h('input', { type: 'file', multiple: true, hidden: true, id: 'files', onchange: () => take([...files.files]) });
  const folder = h('input', { type: 'file', hidden: true, id: 'folder', onchange: () => take(fromFolder(folder.files), [], folder.files[0] ? folder.files[0].webkitRelativePath.split('/')[0] : '') });
  folder.webkitdirectory = true;
  const link = h('input', { type: 'text', 'data-key': 'link', 'data-live': '', spellcheck: 'false', autocomplete: 'off',
    'aria-label': t('Adresse d’une page ou chemin d’un dossier', 'Address of a page or path of a folder'),
    placeholder: t('https://github.com/… ou ~/mon-app', 'https://github.com/… or ~/my-app') });
  // The monitor keeps playing while the rest changes around it.
  if (!kept || kept.lang !== t('fr', 'en')) kept = { lang: t('fr', 'en'), node: monitor() };
  return [h('div.home', {},
    h('section.drop.crop', {},
      h('h1', {}, t('Dépose', 'Drop'), h('br'), t('ta ', 'your '), h('em', {}, t('démo', 'demo'))),
      h('p.lead', {}, t('Un rush, des captures, un GIF, ta voix, un README, un dossier entier. DemoCut en fait une vidéo verticale, montée et sous-titrée.',
        'A recording, screenshots, a GIF, your voice, a README, a whole folder. DemoCut turns it into a vertical video, cut and captioned.')),
      h('div.row', {}, button(t('Choisir des fichiers', 'Choose files'), { class: 'main big', onclick: () => files.click(), 'data-key': 'pick' }),
        button(t('Essayer avec un exemple', 'Try with an example'), { class: 'big', onclick: tryExample, 'data-key': 'try' }, 'play')),
      app.busy ? working() : h('form.link-row', { onsubmit: (event) => { event.preventDefault(); if (link.value.trim()) take([], [link.value.trim()]); } },
        button(t('Un dossier', 'A folder'), { onclick: () => folder.click(), 'data-key': 'pickf' }), link, button(t('Lire', 'Read'), { type: 'submit' })),
      files, folder),
    kept.node, recent(app)), app.projects && app.projects.length > 0 && series.panel(), radar.panel()];
}

export function enter() {
  series.enter();
  const video = kept && kept.node.querySelector('video.on');
  if (video && !calm) setTimeout(() => video.play().catch(() => {}), 50);
}
