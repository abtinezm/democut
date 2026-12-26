// The Studio's state, its frame (bar, timeline, palette, shortcuts) and who draws what.

import { Failure, alive, call, enterWithTicket, fileUrl, followJob, followProjects, hasToken, studio, upload, useToken } from './api.js';
import { language, many, said, sceneName, setLanguage, t } from './i18n.js';
import { button, copy, dialog, h, icon, keys, picture, show, timecode, toast } from './ui.js';
import { bindSkipLink } from './accessibility.js';
import * as home from './home.js';
import * as rushes from './rushes.js';
import * as story from './story.js';
import * as look from './look.js';
import * as voice from './voice.js';
import * as render from './render.js';
import * as setup from './setup.js';
import * as results from './results.js';

const SCREENS = { rushes, story, style: look, voice, render };
const PAGES = { setup, results, home };      // those of no project
export const STEPS = [
  ['rushes', 'Rushes', 'Rushes'], ['story', 'Histoire', 'Story'], ['style', 'Style', 'Style'],
  ['voice', 'Voix', 'Voice'], ['render', 'Rendu', 'Render'],
];
const WITH_TIMELINE = ['story', 'style', 'voice'];
const MAC = /Mac|iPhone|iPad/.test(navigator.platform);
export const CMD = MAC ? '⌘' : 'Ctrl';

const CALM = matchMedia('(prefers-reduced-motion: reduce)');

const bar = document.getElementById('bar');
const main = document.getElementById('main');
bindSkipLink(document.querySelector('.skip'), main);
const line = document.getElementById('timeline');
const veil = document.getElementById('drop');

export const app = {
  about: null, accents: {}, looks: [], projects: null, project: null, plan: null, board: null, boardBusy: false,
  boardError: null, screen: 'home', scene: null, uploads: [], busy: null, job: null, jobId: null, outputs: [],
  past: [], lookNotes: [], setup: null, voices: 0, fresh: null,
};

// -- drawing -------------------------------------------------------------------------------------

let asked = false;
let shut = false;       // behind a closed door nothing is drawn any more
/** Draws everything again, once, at the end of whatever is going on. */
export function draw() {
  if (asked || shut) return;
  asked = true;
  queueMicrotask(() => {
    asked = false;
    if (shut) return;
    theme();
    show(bar, topBar());
    // Without FFmpeg nothing can be read nor cut: that comes before everything else.
    const lame = app.setup && !app.setup.ready;
    const name = lame ? 'setup' : app.screen;
    const screen = lame ? setup : app.project ? SCREENS[app.screen] : PAGES[app.screen];
    if (!screen) return;    // the project of this address is still on its way
    const other = main.className !== 's-' + name;
    main.className = 's-' + name;
    show(main, screen.view(app));
    if (other && !CALM.matches) main.animate([{ opacity: 0, transform: 'translateY(8px)' }, { opacity: 1, transform: 'none' }], { duration: 200, easing: 'cubic-bezier(.2, .7, .3, 1)' });
    line.hidden = lame || !(app.project && app.plan && WITH_TIMELINE.includes(app.screen));
    if (!line.hidden) show(line, timeline());
    document.title = (app.project ? app.project.name + ' · ' : '') + 'DemoCut';
  });
}

const channel = (part) => { const v = part / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
export function light(hex) {
  const parts = [1, 3, 5].map((at) => channel(parseInt(hex.slice(at, at + 2), 16)));
  return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2];
}
const contrast = (one, two) => {
  const [a, b] = [light(one), light(two)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
};
export const accentHex = (value) => app.accents[value] || (/^#[0-9a-f]{6}$/i.test(value) ? value : '#C8FF2E');

const upon = (accent) => (contrast(accent, '#0D0D0F') >= contrast(accent, '#F3EFE6') ? '#0D0D0F' : '#F3EFE6');
/** A button in the accent has to be read: a middling colour is lightened, just enough. */
function legible(accent) {
  let found = accent;
  for (let part = 0; contrast(found, upon(found)) < 4.6 && part < 1; part += 0.04) {
    found = '#' + [1, 3, 5].map((at) => Math.round(parseInt(accent.slice(at, at + 2), 16) * (1 - part) + 255 * part).toString(16).padStart(2, '0')).join('');
  }
  return found;
}

/** The room takes the ground and the colour of the project's look. The first screen stays in the house's. */
function theme() {
  // The home keeps the ground of the last project: the room does not blink on the way out.
  if (app.project) localStorage.setItem('democut.base', light(app.project.shades.ground) > 0.3 ? 'paper' : 'ink');
  const root = document.documentElement;
  const paper = localStorage.getItem('democut.base') === 'paper';
  const chosen = app.project ? app.project.shades.accent : accentHex('volt');
  const accent = legible(chosen);
  const [ground, type] = paper ? ['#F3EFE6', '#0D0D0F'] : ['#0D0D0F', '#F3EFE6'];
  root.dataset.base = paper ? 'paper' : 'ink';
  root.style.setProperty('--accent', accent);
  root.style.setProperty('--on-accent', upon(accent));
  // As a thin line it has to be seen, whatever was picked.
  const mark = (paper && app.typed && app.typed[chosen]) || accent;
  root.style.setProperty('--mark', contrast(mark, ground) >= 3 ? mark : type);
  document.querySelector('meta[name=theme-color]').content = ground;
}

function machine() {
  const lacks = setup.lacking();
  if (lacks === null) return null;
  // Only what stops everything is an alarm: the rest is an offer.
  const short = !app.setup.ready;
  return h('a.machine', { href: '#/setup', 'data-key': 'machine', class: short ? 'short' : '', 'data-tip': t('Ce que cet ordinateur sait faire', 'What this computer can do') },
    icon(short ? 'warn' : lacks ? 'plus' : 'check'), lacks || t('Tout est installé', 'All set'));
}

/** The bar carries the main action of the screens that have none of their own. */
function mainAction() {
  const running = app.job && ['queued', 'running'].includes(app.job.state);
  if (running && app.screen !== 'render') {
    return h('a.btn.running', { href: `#/p/${app.project.id}/render`, 'data-key': 'go', 'data-tip': t('Voir le rendu', 'See the render'), style: { '--p': app.job.progress } },
      h('span.mono', {}, Math.round(app.job.progress * 100) + ' %'));
  }
  if (!WITH_TIMELINE.includes(app.screen)) return null;
  if (!app.plan) {
    // The story says it itself, in the middle of the screen.
    return app.screen === 'story' ? null : h('a.btn.main', { href: `#/p/${app.project.id}/rushes`, 'data-key': 'go' }, t('Aller aux rushes', 'Go to the rushes'), icon('arrow'));
  }
  return h('button.btn.main', { type: 'button', 'data-key': 'go', onclick: () => startRender('draft'),
    'data-tip': t('Monter un brouillon', 'Render a draft'), 'data-keys': CMD + ' ↵' }, t('Monter', 'Render'), icon('arrow'));
}

const mark = () => picture(document.documentElement.dataset.base === 'paper' ? '/wordmark-ink.svg' : '/wordmark.svg', 'DemoCut');

function topBar() {
  const logo = h('a.logo', { href: '#/', 'data-key': 'home', 'aria-label': t('Accueil de DemoCut', 'DemoCut home'), 'data-tip': t('Accueil et projets', 'Home and projects') }, mark());
  const lang = h('button.lang', { type: 'button', 'data-key': 'lang', onclick: switchLanguage,
    'aria-label': 'FR EN, ' + t('switch to English', 'passer en français'), 'data-tip': t('Switch to English', 'Passer en français') },
  h('span', { class: language() === 'fr' ? 'on' : '' }, 'FR'), ' ', h('span', { class: language() === 'en' ? 'on' : '' }, 'EN'));
  const search = h('button.keys', { type: 'button', 'data-key': 'palette', onclick: palette,
    'aria-label': `${CMD}K, ` + t('toutes les commandes', 'all commands'), 'data-tip': t('Toutes les commandes', 'All commands'), 'data-keys': '?' }, keys(CMD + ' K'));
  if (!app.project) {
    return h('div.bar', {}, h('div.left', {}, logo, h('span.dim.clip-text', { 'data-whole': '' }, t('Sur cet ordinateur, rien ne part ailleurs', 'On this computer, nothing leaves it'))), h('span'),
      h('div.right', {}, machine(), lang, search));
  }
  const name = h('input.name', { type: 'text', value: app.project.name, 'data-key': 'name', 'data-whole': '', maxlength: '80', spellcheck: 'false',
    'aria-label': t('Nom du projet', 'Project name'), onchange: (e) => update({ name: e.target.value || app.project.name }),
    onkeydown: (e) => e.key === 'Enter' && e.target.blur(),
    size: String(Math.min(24, Math.max(6, app.project.name.length))) });
  const steps = h('nav.steps', { 'aria-label': t('Étapes', 'Steps') }, STEPS.map(([id, fr, en], at) => {
    const shut = id !== 'rushes' && id !== app.screen && !app.plan && !app.project.inputs.length && !(id === 'render' && app.outputs.length);
    return h('a.step', { href: shut ? undefined : `#/p/${app.project.id}/${id}`, 'data-key': 'step' + id,
      class: (id === app.screen ? 'on' : '') + (shut ? ' closed' : ''), 'aria-current': id === app.screen ? 'step' : undefined,
      'aria-disabled': shut ? 'true' : undefined, 'data-tip': t('Aller à ', 'Go to ') + t(fr, en), 'data-keys': String(at + 1) }, t(fr, en));
  }));
  return h('div.bar', {}, h('div.left', {}, logo, name), steps, h('div.right', {}, lang, search, mainAction()));
}

function timeline() {
  const scenes = boardScenes();
  const total = scenes.reduce((sum, item) => Math.max(sum, item.start + item.duration), 0) || 1;
  const chosen = scenes.find((item) => item.id === app.scene) || scenes[0];
  const stepBy = (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    event.stopPropagation();
    nextScene(move);
    requestAnimationFrame(() => { const on = line.querySelector('.clip.on'); if (on) on.focus(); });
  };
  return h('div.tl', {},
    h('div.tl-head', {}, h('span.mono', {}, timecode(chosen ? chosen.start : 0)),
      h('span.mono.dim', {}, timecode(total)),
      h('span.dim', {}, many(scenes.length, 'scène', 'scene'))),
    h('div.clips', { role: 'listbox', 'aria-label': t('Scènes', 'Scenes'), onkeydown: stepBy, class: app.boardBusy ? 'busy' : '' },
      scenes.map((item, at) => h('button.clip', {
        type: 'button', role: 'option', 'aria-selected': item === chosen ? 'true' : 'false', 'data-key': 'clip' + item.id,
        tabindex: item === chosen ? '0' : '-1', class: item === chosen ? 'on' : '', style: { flex: `${item.duration} 1 0` },
        'aria-label': `${String(at + 1).padStart(2, '0')}. ${item.id}, ${item.duration.toFixed(1)} s`, 'data-tip': words(item.scene) || sceneName(item.scene.type),
        onclick: () => pickScene(item.id, true) },
      item.src && h('span.strip', { style: { 'background-image': `url("${item.src}")` } }),
      h('span.clip-tag.mono', {}, String(at + 1).padStart(2, '0'))))));
}

/** What a scene shows, or says when it shows nothing. */
export const words = (scene) => (scene.headline || scene.title || scene.voice || '').replace(/\*/g, '');

/** Two scenes share the time of a cut, whatever the look: democut/lengths.py. */
const CUT = 14 / 30;

/** The plan's scenes with what the board knows of them, even while it is being drawn. */
export function boardScenes() {
  if (!app.plan) return [];
  const drawn = new Map((app.board && !app.board.sample ? app.board.scenes : []).map((item) => [item.id, item]));
  let clock = 0;
  return app.plan.scenes.map((scene) => {
    const seen = drawn.get(scene.id);
    const duration = seen ? seen.duration : scene.min_duration || 2;
    const start = seen ? seen.start : clock;
    clock = start + duration - CUT;
    return { id: scene.id, type: scene.type, start, duration, scene, src: seen && fileUrl(app.project.id, seen.file) };
  });
}

export function pickScene(id, scroll = false) {
  app.scene = id;
  draw();
  if (scroll) setTimeout(() => {
    const card = main.querySelector(`[data-scene="${CSS.escape(id)}"]`);
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (card) card.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' });
  });
}
/** A short video loops: after its last scene comes the first again. */
export function nextScene(by, ids = boardScenes().map((item) => item.id)) {
  if (!ids.length) return;
  const at = Math.max(0, ids.indexOf(app.scene));
  pickScene(ids[(at + by + ids.length) % ids.length], true);
}

// -- talking to the server --------------------------------------------------------------------------

export function complain(error) {
  if (error.name === 'AbortError') return;
  if (!(error instanceof Failure)) console.error(error);
  toast(said(error.problems ? error.problems[0] : error.message), 'bad');
  if (error.status === 401) locked();
}

let turn = Promise.resolve();
/** One change after the other: each builds on the plan the one before left. */
export function queue(job) {
  turn = turn.then(job).catch(complain);
  return turn;
}
/** Once every change so far is made. */
export const settled = () => turn;

/** Says what is going on, for whatever takes more than a moment. */
export async function during(label, job) {
  const stop = new AbortController();
  app.busy = { label, stop, since: Date.now() };
  draw();
  try {
    return await job(stop.signal);
  } catch (error) {
    complain(error);
    return null;
  } finally {
    app.busy = null;
    draw();
  }
}

/** What is being done, for how long, and the way to stop it. */
let clock = 0;
export function working() {
  const time = h('span.mono', {}, '00:00');
  clearInterval(clock);
  clock = setInterval(() => {
    if (!time.isConnected || !app.busy) { clearInterval(clock); return; }
    const past = Math.floor((Date.now() - app.busy.since) / 1000);
    time.textContent = `${String(Math.floor(past / 60)).padStart(2, '0')}:${String(past % 60).padStart(2, '0')}`;
  }, 500);
  return h('div.ai-busy', { role: 'status' }, h('i.rec'), h('span', {}, app.busy.label), time,
    button(t('Arrêter', 'Stop'), { onclick: () => app.busy.stop.abort() }));
}

export async function refresh() {
  const id = app.project.id;
  const project = await call('get_project', { project: id });
  if (!app.project || app.project.id !== id) return;
  const changed = project.revision !== app.project.revision || !app.plan;
  if (app.project.revision && project.revision > app.project.revision) app.past.push({ revision: app.project.revision });
  app.project = project;
  if (project.revision && changed) app.plan = (await call('get_plan', { project: id })).plan;
  draw();
}

let drawing = null;
let later = 0;
export function loadBoard(wait = 0) {
  clearTimeout(later);
  if (!app.project || !(app.plan || app.project.inputs.length)) return;
  app.boardBusy = true;
  later = setTimeout(async () => {
    if (drawing) drawing.abort();
    const mine = drawing = new AbortController();
    try {
      const board = await studio('storyboard', { project: app.project.id }, mine.signal);
      if (drawing !== mine) return;
      app.board = board;
      app.boardError = null;
    } catch (error) {
      if (error.name === 'AbortError' || drawing !== mine) return;
      app.boardError = error;
    }
    app.boardBusy = false;
    draw();
  }, wait);
}

export async function update(given) {
  return queue(async () => {
    app.project = await call('update_project', { project: app.project.id, ...given });
    draw();
  });
}

/** Changes the plan and keeps it as a new revision. The change is made on what is current. */
export function editPlan(change, summary) {
  return queue(async () => {
    const plan = structuredClone(app.plan);
    if (change(plan) === false) return;
    if (JSON.stringify(plan) === JSON.stringify(app.plan)) return;
    const before = app.plan;
    app.plan = plan;
    draw();
    try {
      await call('set_plan', { project: app.project.id, plan, summary });
      app.problem = null;
    } catch (error) {
      app.plan = before;
      app.problem = { scene: app.scene, text: said(error.problems ? error.problems.join(' ') : error.message) };
      draw();
      throw error;
    }
    await refresh();
    loadBoard();
  });
}

/** The look belongs to the project, not to the plan: it has no revisions, only what is noted here. */
export async function setLook(style) {
  // Whole, so that what the last look had and this one has not is gone.
  const done = await call('set_style', { project: app.project.id, style, reset: true });
  app.project.style = done.style;
  app.project.shades = done.shades;
  app.lookNotes = done.notes;
  draw();
  loadBoard();
}

export function undo() {
  if (!app.project) return null;
  return queue(async () => {
    const last = app.past.pop();
    if (!last) return toast(t('Rien à annuler', 'Nothing to undo'));
    if (last.style) {
      await setLook(last.style);
    } else {
      // Going back is a revision too, but not one to undo in its turn.
      const left = [...app.past];
      await call('restore_revision', { project: app.project.id, revision: last.revision });
      await refresh();
      app.past = left;
      loadBoard();
    }
    toast(t('Annulé', 'Undone'));
  });
}

export async function startRender(quality) {
  if (!app.plan) return toast(t('Il faut d’abord une histoire', 'It needs a story first'));
  if (app.job && ['queued', 'running'].includes(app.job.state)) return go('render');
  await turn;     // an edit may still be on its way
  try {
    const { job } = await call('render', { project: app.project.id, quality });
    app.job = job;
    app.jobId = job.job;
    follow(job.job);
    go('render');
  } catch (error) { complain(error); }
}

let stream = null;
export function follow(job) {
  if (stream) stream.close();
  stream = followJob(job, async (name, seen) => {
    const waited = app.job && ['queued', 'running'].includes(app.job.state);
    app.job = seen;
    if (name === 'done') {
      if (seen.state === 'done' && waited) app.fresh = seen.job;
      if (seen.state === 'done' && app.screen !== 'render') toast(t('C’est monté', 'It is cut'), 'ok', { label: t('Regarder', 'Watch'), run: () => go('render') });
      else if (seen.state === 'failed') toast(said(seen.error || t('Le rendu a échoué', 'The render failed')), 'bad');
      await refresh().then(loadOutputs).catch(complain);
    }
    draw();
  });
}

/** Files, folders, links and text, wherever they were dropped. */
export async function take(files, links = [], name = '') {
  if (!files.length && !links.length) return;
  if (!app.project && !files.length && links.length === 1 && links[0].startsWith('https://')) return fromLink(links[0]);
  try {
    if (!app.project) {
      const first = name || (files[0] ? files[0].name.replace(/\.[^.]+$/, '') : links[0].replace(/^https?:\/\//, '').split(/[/?#]/)[0]);
      const title = first.replace(/[-_]+/g, ' ').trim().slice(0, 60) || 'Demo';
      const made = await call('create_project', { name: title[0].toUpperCase() + title.slice(1), language: language() });
      await open(made.id);
      go('rushes');
    }
    const id = app.project.id;
    for (const link of links) {
      const web = /^https?:\/\//.test(link);
      app.uploads.push({ name: link, part: null });
      draw();
      try {
        const { failed, notes } = await call('add_inputs', { project: id, [web ? 'urls' : 'paths']: [link] });
        app.found = notes;
        failed.forEach((item) => toast(said(item.problem), 'bad'));
      } catch (error) { complain(error); }
      app.uploads = app.uploads.filter((item) => item.name !== link);
    }
    const waiting = files.map((file) => ({ name: file.name, part: 0, file }));
    app.uploads.push(...waiting);
    draw();
    for (const item of waiting) {
      try {
        const { failed } = await upload(id, item.file, (part) => { item.part = part; draw(); });
        failed.forEach((one) => toast(said(one.problem), 'bad'));
      } catch (error) { complain(error); }
      app.uploads = app.uploads.filter((other) => other !== item);
      await refresh();
    }
    await refresh();
    if (!app.plan) loadBoard();
  } catch (error) { complain(error); }
}

/** A project out of a repository or a product's page, and its first version when `cut`. */
export async function fromLink(url, cut = false) {
  if (app.busy) return;
  const made = await during(t('Je lis cette adresse et je photographie le site', 'Reading this address and photographing the site'),
    (signal) => call('create_project', { source_url: url, language: language() }, signal));
  if (!made) return;
  try {
    await open(made.id);
    app.found = made.notes;
    go('rushes');
    if (cut) await writeStory();
    else loadBoard();
  } catch (error) { complain(error); }
}

/** A page filmed by DemoCut, going down it as a visitor would. */
export async function filmPage(url) {
  if (app.busy) return;
  const done = await during(t('J’ouvre la page et je la filme', 'Opening the page and filming it'),
    (signal) => call('film_page', { project: app.project.id, url }, signal));
  if (!done) return;
  app.found = done.notes;
  await refresh().catch(complain);
  if (!app.plan) loadBoard();
}

/** A whole project, from the example that ships with DemoCut. */
export async function tryExample() {
  if (app.busy) return;
  const made = await during(t('Je prépare l’exemple', 'Getting the example ready'), (signal) => studio('example', { language: language() }, signal));
  if (made) location.hash = `#/p/${made.project}/rushes`;
}

export async function writeStory() {
  const project = app.project.id;
  await during(t('Je monte une première version', 'Cutting a first version'), async (signal) => {
    const done = await call('draft_plan', { project, narration: 'auto' }, signal);
    app.notes = [...app.found, ...done.notes];
    await refresh();
    app.scene = app.plan.scenes[0].id;
    loadBoard();
    go('story');
  });
}

// -- where we are ------------------------------------------------------------------------------------

export function go(screen) {
  location.hash = app.project && screen !== 'home' ? `#/p/${app.project.id}/${screen}` : '#/';
}

export async function loadOutputs() {
  app.outputs = (await studio('outputs', { project: app.project.id })).outputs;
}

async function open(id) {
  Object.assign(app, { project: null, plan: null, board: null, boardError: null, scene: null, job: null, jobId: null, notes: [], problem: null, past: [], lookNotes: [], found: [], uploads: [], screen: 'rushes' });
  app.project = await call('get_project', { project: id });
  if (app.project.revision) {
    app.past = Array.from({ length: app.project.revision - 1 }, (_, at) => ({ revision: at + 1 }));
    app.plan = (await call('get_plan', { project: id })).plan;
    app.scene = app.plan.scenes[0].id;
  }
  await loadOutputs();
  const live = app.outputs.find((item) => ['queued', 'running'].includes(item.state));
  if (live) { app.jobId = live.job; follow(live.job); }
  loadBoard();
}

async function route() {
  const [, kind, id, screen] = location.hash.slice(1).split('/');
  try {
    if (kind === 'p' && id) {
      if (!app.project || app.project.id !== id) await open(id);
      app.screen = SCREENS[screen] ? screen : 'rushes';
    } else {
      if (stream) stream.close();
      Object.assign(app, { project: null, plan: null, screen: PAGES[kind] ? kind : 'home', job: null });
      studio('projects').then((done) => { app.projects = done.projects; draw(); }, complain);
    }
    const { enter } = (app.project ? SCREENS : PAGES)[app.screen];
    if (enter) enter(app);
    draw();
  } catch (error) {
    if (kind === 'p') { complain(error); location.hash = '#/'; } else throw error;
  }
}

function switchLanguage() {
  setLanguage(language() === 'fr' ? 'en' : 'fr');
  draw();
}

// -- palette and shortcuts ------------------------------------------------------------------------------

function commands() {
  const list = [];
  if (app.project) {
    if (app.plan) {
      list.push([t('Monter un brouillon', 'Render a draft'), () => startRender('draft'), CMD + ' ↵']);
      list.push([t('Monter la version finale', 'Render the final cut'), () => startRender('final')]);
      list.push([t('Annuler la dernière modification', 'Undo the last change'), undo, CMD + ' Z']);
    }
    if (app.project.inputs.length) list.push([app.plan ? t('Réécrire une première version', 'Write a first version again') : t('Monter une première version', 'Cut a first version'), writeStory]);
    STEPS.forEach(([id, fr, en], at) => list.push([t('Aller à ', 'Go to ') + t(fr, en), () => go(id), String(at + 1)]));
    boardScenes().forEach((item, at) => list.push([t('Scène ', 'Scene ') + (at + 1) + ' · ' + (words(item.scene) || sceneName(item.scene.type)), () => { go('story'); setTimeout(() => pickScene(item.id, true), 60); }]));
    list.push([t('Ouvrir le dossier du projet', 'Open the project folder'), () => studio('reveal', { project: app.project.id }).catch(complain)]);
  }
  list.push([t('Accueil et projets', 'Home and projects'), () => { location.hash = '#/'; }]);
  list.push([t('Ton carnet : les chiffres de tes posts', 'Your notebook: the figures of your posts'), () => { location.hash = '#/results'; }]);
  list.push([t('Essayer avec un exemple', 'Try with an example'), tryExample]);
  list.push([t('Ce que cet ordinateur sait faire', 'What this computer can do'), () => { location.hash = '#/setup'; }]);
  list.push([t('Raccourcis clavier', 'Keyboard shortcuts'), shortcuts, '?']);
  list.push([t('Switch to English', 'Passer en français'), switchLanguage]);
  for (const item of app.projects || []) {
    if (!app.project || item.id !== app.project.id) list.push([t('Ouvrir ', 'Open ') + item.name, () => { location.hash = `#/p/${item.id}/${item.scenes ? 'story' : 'rushes'}`; }]);
  }
  return list;
}

function palette() {
  if (document.querySelector('dialog.palette')) return;
  const plain = (text) => text.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  const list = h('div.p-list', { role: 'listbox', id: 'p-list', 'aria-label': t('Commandes', 'Commands') });
  let found = [];
  let at = 0;
  const run = (item) => { box.close(); item[1](); };
  const paint = () => {
    list.replaceChildren(...found.map((item, index) => h('div.p-item', { role: 'option', id: 'p-' + index,
      'aria-selected': index === at ? 'true' : 'false', class: index === at ? 'on' : '',
      onclick: () => run(item), onmousemove: () => { if (at !== index) { at = index; paint(); } } },
    h('span.clip-text', {}, item[0]), item[2] && h('span', {}, keys(item[2])))));
    if (!found.length) list.append(h('p.p-none', {}, t('Aucune commande ne correspond.', 'No command matches.')));
    field.setAttribute('aria-activedescendant', 'p-' + at);
    const on = list.children[at];
    if (on) on.scrollIntoView({ block: 'nearest' });
  };
  const filter = () => {
    const words = plain(field.value).split(/\s+/).filter(Boolean);
    found = commands().filter((item) => words.every((word) => plain(item[0]).includes(word)));
    at = 0;
    paint();
  };
  const field = h('input', { type: 'text', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'p-list', oninput: filter,
    placeholder: t('Que veux-tu faire ?', 'What do you want to do?'), 'aria-label': t('Commande', 'Command'),
    onkeydown: (event) => {
      const move = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (move) { event.preventDefault(); at = (at + move + found.length) % Math.max(1, found.length); paint(); }
      if (event.key === 'Enter' && found[at]) { event.preventDefault(); run(found[at]); }
    } });
  const foot = h('p.p-foot', {}, h('span', {}, keys('↑ ↓'), t(' choisir', ' choose')), h('span', {}, keys('↵'), t(' lancer', ' run')), h('span', {}, keys('esc'), t(' fermer', ' close')));
  const box = dialog(t('Commandes', 'Commands'), field, list, foot);
  box.classList.add('palette');
  filter();
  field.focus();
}

function shortcuts() {
  const all = [[CMD + ' K', t('Toutes les commandes', 'All commands')], [CMD + ' ↵', t('Monter un brouillon', 'Render a draft')], [CMD + ' Z', t('Annuler la dernière modification', 'Undo the last change')],
    ['1 2 3 4 5', t('Aller d’une étape à l’autre', 'Go from step to step')], ['← →', t('Scène précédente, scène suivante', 'Previous scene, next scene')], ['?', t('Cette liste', 'This list')]];
  dialog(t('Raccourcis clavier', 'Keyboard shortcuts'), h('div.sheet-box', {}, h('h2', {}, t('Au ', 'By '), h('em', {}, t('clavier', 'keyboard'))),
    h('dl', {}, all.flatMap(([combo, what]) => [h('dt', {}, what), h('dd', {}, keys(combo))]))));
}

// Safari can leave what the Tab key reached under the edge of its pane when the page is redrawn.
document.addEventListener('focusin', ({ target }) => setTimeout(() => {
  if (document.activeElement === target && target.matches(':focus-visible')) target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}, 80));

document.addEventListener('keydown', (event) => {
  const command = MAC ? event.metaKey : event.ctrlKey;
  const key = event.key.toLowerCase();
  if (command && key === 'k') { event.preventDefault(); palette(); return; }
  if (document.querySelector('dialog[open]')) return;
  if (command && event.key === 'Enter' && app.project) {
    event.preventDefault();
    if (document.activeElement) document.activeElement.blur();     // keeps what was being typed
    startRender('draft');
    return;
  }
  const typing = event.target.closest('input:not([type=radio]):not([type=range]), textarea, select');
  if (typing) return;
  if (event.key === '?') { event.preventDefault(); shortcuts(); return; }
  if (!app.project) return;
  if (command && key === 'z') { event.preventDefault(); undo(); return; }
  if (command || event.altKey) return;
  if (/^[1-5]$/.test(event.key)) go(STEPS[event.key - 1][0]);
  const arrows = !event.target.closest('[role=radiogroup], input, .clips');
  const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (by && arrows) {
    if (app.screen === 'style') look.step(by);
    else if (WITH_TIMELINE.includes(app.screen) && app.plan) nextScene(by);
  }
});

// -- dropping things anywhere ------------------------------------------------------------------------------

const WANTED = /\.(mp4|mov|webm|m4v|mkv|gif|png|jpe?g|webp|wav|mp3|m4a|aac|flac|ogg|md|markdown|txt|rst)$/i;
const FACTS = /^(readme.*|package\.json|pyproject\.toml|cargo\.toml|setup\.cfg|changelog.*)$/i;
const TEXT = /\.(md|markdown|txt|rst)$/i;
const SKIPPED = /^(\.|node_modules$|dist$|build$|out$|target$|vendor$|venv$|__pycache__$)/;
const MAX_FROM_FOLDER = 24;

const entryFile = (entry) => new Promise((done, failed) => entry.file(done, failed));
/** A folder with a README is a repository: the README speaks for it. Without one, its own texts do. */
const spoken = (found, texts) => [...found, ...(found.some((file) => FACTS.test(file.name)) ? [] : texts)].slice(0, MAX_FROM_FOLDER);
async function walk(entry, depth, found, texts) {
  if (found.length >= MAX_FROM_FOLDER || (depth && SKIPPED.test(entry.name))) return;
  if (entry.isFile) {
    // Deep in a repository a text is rarely about the product, a picture often is.
    const media = WANTED.test(entry.name) && !TEXT.test(entry.name);
    if (!depth || FACTS.test(entry.name) && depth === 1 || media) found.push(await entryFile(entry));
    else if (depth === 1 && TEXT.test(entry.name)) texts.push(await entryFile(entry));
    return;
  }
  if (depth > 3) return;
  const reader = entry.createReader();
  for (;;) {
    const some = await new Promise((done, failed) => reader.readEntries(done, failed));
    if (!some.length) return;
    some.sort((one, two) => FACTS.test(two.name) - FACTS.test(one.name));
    for (const item of some) await walk(item, depth + 1, found, texts);
  }
}

/** The same choice, from the folder dialog. */
export function fromFolder(files) {
  const texts = [];
  const found = [...files].filter((file) => {
    const parts = file.webkitRelativePath.split('/');
    if (parts.slice(1).some((part) => SKIPPED.test(part)) || parts.length > 5) return false;
    const media = WANTED.test(file.name) && !TEXT.test(file.name);
    const facts = FACTS.test(file.name) && parts.length === 2;
    if (!media && !facts && parts.length === 2 && TEXT.test(file.name)) texts.push(file);
    return media || facts;
  });
  return spoken(found, texts);
}

let over = 0;
const carries = (event) => [...event.dataTransfer.types].some((type) => ['Files', 'text/uri-list'].includes(type));
addEventListener('dragenter', (event) => { if (carries(event)) { event.preventDefault(); over += 1; veil.classList.add('on'); } });
addEventListener('dragleave', (event) => { if (carries(event)) { over -= 1; if (over <= 0) { over = 0; veil.classList.remove('on'); } } });
addEventListener('dragover', (event) => { if (carries(event)) event.preventDefault(); });
addEventListener('drop', async (event) => {
  if (!carries(event)) return;
  event.preventDefault();
  over = 0;
  veil.classList.remove('on');
  const link = event.dataTransfer.getData('text/uri-list').split('\n').filter((item) => /^https?:/.test(item));
  const entries = [...event.dataTransfer.items].map((item) => item.webkitGetAsEntry && item.webkitGetAsEntry()).filter(Boolean);
  // The list empties once the event is over, and WebKit cannot open every entry it hands out.
  const plain = [...event.dataTransfer.files];
  if (!entries.length) { take(plain, link); return; }
  let found = [];
  try {
    const texts = [];
    for (const entry of entries) await walk(entry, 0, found, texts);
    found = spoken(found, texts);
  } catch {
    if (entries.every((entry) => entry.isFile)) found = plain;
  }
  const folder = entries.find((entry) => entry.isDirectory);
  if (!found.length) toast(t('Rien d’utilisable là-dedans', 'Nothing usable in there'), 'bad');
  take(found, [], folder ? folder.name : '');
});

// -- starting ------------------------------------------------------------------------------------------------

const door = (...inside) => {
  shut = true;
  bar.replaceChildren(h('span.logo', {}, mark()));
  line.hidden = true;
  main.className = 's-locked';
  main.replaceChildren(h('div.locked', {}, h('div.say', {}, ...inside), h('span.thumb', {}, picture('/show/cli.jpg', ''))));
};
const wake = 'python3 -m democut studio';
const orApp = () => h('p.hint', {}, t('Avec l’application installée, un double clic sur DemoCut suffit.', 'With the application installed, a double click on DemoCut is enough.'));

function locked() {
  const field = h('input', { type: 'text', 'aria-label': t('Adresse ou jeton', 'Address or token'), placeholder: 'http://127.0.0.1:4777/#token=…' });
  door(h('h1', {}, t('Ouvre la ', 'Open the '), h('em', {}, t('porte', 'door'))),
    h('p', {}, t('Lance cette commande : elle affiche l’adresse complète du Studio, avec sa clé.', 'Run this command: it prints the full address of the Studio, with its key.')),
    h('div.fix', {}, h('pre', {}, wake), button(t('Copier', 'Copy'), { onclick: () => copy(wake) }, 'copy')),
    h('form.row', { onsubmit: (event) => { event.preventDefault(); useToken(field.value); location.reload(); } }, field, button(t('Entrer', 'Enter'), { type: 'submit', class: 'main' })), orApp());
}

function asleep() {
  door(h('h1', {}, t('Le Studio ', 'The Studio is '), h('em', {}, t('dort', 'asleep'))),
    h('p', {}, t('Il tourne sur ton ordinateur. Réveille-le dans un terminal, cette page suivra :', 'It runs on your computer. Wake it from a terminal, this page will follow:')),
    h('div.fix', {}, h('pre', {}, wake), button(t('Copier', 'Copy'), { onclick: () => copy(wake) }, 'copy')),
    button(t('Réessayer', 'Try again'), { class: 'main big', onclick: () => location.reload() }, 'again'), orApp());
  setInterval(async () => { if (await alive()) location.reload(); }, 3000);
}

async function start() {
  veil.append(h('div', {}, h('strong', {}, t('Lâche tout ici', 'Drop it all here'))));
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  if (!(await alive())) return asleep();
  try { await enterWithTicket(); } catch (error) { complain(error); }
  if (!hasToken()) return locked();
  try {
    const [about, styles] = await Promise.all([studio('about'), call('list_styles')]);
    app.about = about;
    app.accents = Object.fromEntries(styles.accents.map((item) => [item.name, item.fill]));
    app.typed = Object.fromEntries(styles.accents.map((item) => [item.fill, item.on_paper]));
    app.looks = styles.looks;
  } catch (error) {
    return error.status === 401 ? locked() : complain(error);
  }
  setup.check();
  addEventListener('hashchange', route);
  await route();
  // An AI client may be working on the same project: what it does shows here.
  const news = followProjects((_, seen) => {
    if (app.project && seen.project === app.project.id && !app.busy) {
      const revision = app.project.revision;
      queue(async () => {
        if (!app.project) return;
        await refresh();
        if (app.project && app.project.revision !== revision) loadBoard(200);
      });
    }
  });
  // The line is cut: a server stopped for good, or a computer that has just woken up?
  news.addEventListener('error', async () => {
    await new Promise((done) => { setTimeout(done, 2000); });
    if (!shut && news.readyState !== EventSource.OPEN && !(await alive())) asleep();
  });
}
start();
