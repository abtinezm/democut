// The week ahead: series and their episodes, the day each one is planned for, and the line of renders.

import { call, studio } from './api.js';
import { app, complain, draw } from './app.js';
import { many, said, t } from './i18n.js';
import { button, choices, dialog, h, icon, iconButton, line, toast } from './ui.js';

const WEEKS = 2;
const NAMES = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
let known = null;               // what the server last said
let timer = 0;

/** A day as 2026-05-12, where the user is: toISOString would give the one in London. */
const key = (date) => [date.getFullYear(), date.getMonth() + 1, date.getDate()].map((part) => String(part).padStart(2, '0')).join('-');
const plus = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
const words = (date, how) => date.toLocaleDateString(t('fr-FR', 'en-GB'), how);
const active = () => known.queue.some((item) => item.state === 'queued' || item.state === 'running');

async function load() {
  clearTimeout(timer);
  try { known = await studio('programme'); } catch (error) { complain(error); return; }
  if (app.screen !== 'home') return;
  draw();
  if (active()) timer = setTimeout(load, 2000);
}
export function enter() { load(); }

const status = (film) => (film.posted.length ? 'posted' : film.ready ? (film.checked ? 'ready' : 'unsure') : film.planned && film.planned < key(new Date()) ? 'late' : film.scenes ? 'written' : 'unwritten');
const STATUS = {
  posted: () => t('postée', 'posted'), ready: () => t('prête à poster', 'ready to post'), unsure: () => t('montée, à vérifier', 'rendered, to check'), late: () => t('en retard', 'late'),
  written: () => t('à monter', 'to render'), unwritten: () => t('à écrire', 'to write'),
};
const address = (film) => `#/p/${film.id}/${film.ready || film.posted.length ? 'render' : film.scenes ? 'story' : 'rushes'}`;
const numbered = (film) => (film.series ? t('Ép. ', 'Ep. ') + film.series.number + ' · ' : '') + film.name;

function calendar() {
  const now = new Date();
  const monday = plus(now, -((now.getDay() + 6) % 7));
  const days = Array.from({ length: 7 * WEEKS }, (_, at) => plus(monday, at));
  return h('ol.days', { 'aria-label': t('Cette semaine et la suivante', 'This week and the next') }, days.map((date) => {
    const day = key(date);
    // What is posted stands on the day it was, whatever had been planned.
    const films = known.films.filter((film) => (film.posted.length ? film.posted.includes(day) : film.planned === day));
    return h('li', { class: [day === key(now) ? 'today' : day < key(now) ? 'past' : '', films.length ? '' : 'free'].join(' ') },
      h('span.date', {}, words(date, { weekday: 'short', day: 'numeric', month: 'short' })),
      films.map((film) => h('a.slot', { class: status(film), href: address(film), 'data-key': 'slot' + day + film.id }, line(numbered(film)), h('span', {}, STATUS[status(film)]()))));
  }));
}

async function render(given) {
  try {
    const done = await call('render_queue', given);
    done.notes.forEach((note) => !/^\d+ stopped$/.test(note) && toast(said(note)));
  } catch (error) { complain(error); }
  await load();
}

function lineUp() {
  const items = known.queue;
  if (items.every((item) => item.state === 'done')) return null;
  const waiting = items.filter((item) => item.state === 'queued' || item.state === 'running');
  const cut = items.some((item) => item.state === 'interrupted');
  const says = (item) => (item.state === 'running' ? said(item.job.message) : item.state === 'queued' ? t('en attente', 'waiting')
    : item.state === 'done' ? t('terminée', 'done') : item.state === 'cancelled' ? t('annulée', 'cancelled')
      : item.state === 'interrupted' ? t('interrompue', 'cut short') : said(item.error || t('échec', 'failed')));
  return [h('div.serial', {}, h('div.head', {}, h('h3', {}, t('File de rendu', 'Render queue')),
    cut && button(t('Reprendre', 'Resume'), { id: 'queue-again', onclick: () => render({}) }, 'again'),
    waiting.length > 0 && button(t('Tout arrêter', 'Stop all'), { id: 'queue-stop', onclick: () => render({ stop: true }) })),
  h('ul.line-up', {}, items.map((item) => h('li', {},
    h('a', { href: `#/p/${item.project}/render`, 'data-key': 'queue' + item.project + item.quality }, line(item.name)),
    h('span.says', {}, says(item), item.state === 'running' && h('i.gauge', { style: { '--p': item.job.progress } })),
    waiting.includes(item) && item.job ? iconButton('close', t('Annuler ce rendu', 'Cancel this render'), { 'data-key': 'stop' + item.job.job, onclick: async () => {
      try { await call('cancel_job', { job: item.job.job }); } catch (error) { complain(error); }
      load();
    } }) : item.state === 'done' ? icon('check') : h('span')))))];
}

function shelf(one) {
  const films = known.films.filter((film) => film.series && film.series.id === one.id).sort((a, b) => a.series.number - b.series.number);
  const left = films.filter((film) => film.scenes && !film.ready && !film.posted.length);
  const busy = known.queue.filter((item) => item.state === 'queued' || item.state === 'running').map((item) => item.project);
  const todo = left.filter((film) => !busy.includes(film.id));
  const plan = async (film, value) => {
    try { await call('update_project', { project: film.id, planned: value || null }); } catch (error) { complain(error); }
    load();
  };
  return h('section.serial', { 'aria-label': one.name }, h('div.head', {}, h('h3', {}, one.name),
    button(t('Ajouter', 'Add'), { 'data-key': 'more' + one.id, 'aria-label': t('Ajouter des épisodes à ', 'Add episodes to ') + one.name, onclick: () => prepare(one) }, 'plus'),
    todo.length > 0 && button(t(`Monter ${many(todo.length, 'épisode', 'episode')}`, `Render ${many(todo.length, 'épisode', 'episode')}`), { class: 'main', 'data-key': 'all' + one.id, onclick: () => render({ projects: todo.map((film) => film.id) }) }, 'film')),
  films.length ? h('ol.episodes', {}, films.map((film) => h('li', {}, h('span.mono', {}, String(film.series.number)),
    h('a', { href: address(film), 'data-key': 'episode' + film.id }, line(film.name)),
    h('span.is', {}, busy.includes(film.id) ? t('dans la file', 'in the queue') : STATUS[status(film)]()),
    h('input', { type: 'date', value: film.planned || '', 'data-key': 'planned' + film.id, 'aria-label': t('Jour prévu pour ', 'Day planned for ') + film.name, onchange: ({ target }) => (!target.value || target.value > '2020') && plan(film, target.value) }))))
    : h('p.hint', {}, t('Aucun épisode pour l’instant.', 'No episode yet.')));
}

/** The dialog: a name, a title on each line, the days they go out. */
function prepare(one = null) {
  const name = h('input', { type: 'text', maxlength: '40', id: 'series-name', autocomplete: 'off', placeholder: t('Un outil par lundi', 'A tool every Monday') });
  const titles = h('textarea', { id: 'series-titles', rows: 4, placeholder: t('Ripgrep\nLazygit\nZellij', 'Ripgrep\nLazygit\nZellij') });
  const like = h('select', { id: 'series-like' }, h('option', { value: '' }, t('Rien, voix automatique', 'Nothing, automatic voice')),
    (app.projects || []).filter((item) => item.scenes).map((item) => h('option', { value: item.id }, item.name)));
  const chosen = new Set();
  const monday = new Date(2024, 0, 1);
  const week = h('div.week', {}, NAMES.map((day, at) => h('label.check', {}, h('input', { type: 'checkbox', name: day, onchange: (event) => (event.target.checked ? chosen.add(day) : chosen.delete(day)) }),
    words(plus(monday, at), { weekday: 'short' }))));
  let looks = 'vary';
  const problem = h('p.problem', { role: 'alert', hidden: true });
  const save = async (event) => {
    event.preventDefault();
    const episodes = titles.value.split('\n').map((text) => text.trim()).filter(Boolean).map((text) => ({ name: text.slice(0, 80) }));
    try {
      if (!episodes.length) throw new Error(t('Écris au moins un titre.', 'Write one title at least.'));
      const made = await call('create_series', { ...(one ? { series: one.id } : { name: name.value.trim(), looks, language: t('fr', 'en'), ...(like.value ? { like: like.value } : {}) }),
        episodes, ...(chosen.size ? { days: [...chosen] } : {}) });
      box.close();
      toast(t(`${many(episodes.length, 'épisode créé', 'episode', 'épisodes créés')}. Ajoute tes rushes à chacun.`, `${many(episodes.length, 'épisode', 'episode')} made. Add your recordings to each.`));
      app.projects = (await studio('projects')).projects;
      if (made) load();
    } catch (error) { problem.hidden = false; problem.textContent = said(error.problems ? error.problems[0] : error.message); }
  };
  const field = (label, inside) => h('label.field', {}, h('span', {}, label), inside);
  const box = dialog(t('Préparer une série', 'Prepare a series'), h('div.sheet-box.new-series', {},
    h('h2', {}, one ? one.name : [t('Nouvelle ', 'New '), h('em', {}, t('série', 'series'))]),
    h('form.fields', { onsubmit: save },
      !one && field(t('Nom, lu par tes spectateurs', 'Name, read by your viewers'), name),
      field(t('Un épisode par ligne', 'One episode per line'), titles),
      !one && field(t('Voix et client repris de', 'Voice and client taken from'), like),
      !one && h('div.field', {}, h('span', {}, t('Habillage', 'Look')), choices('series-looks', t('Habillage', 'Look'),
        [['vary', t('Un différent à chaque fois', 'Another one each time')], ['same', t('Toujours le même', 'Always the same')]], looks, (value) => { looks = value; box.querySelectorAll('.choice').forEach((item) => item.classList.toggle('on', item.firstChild.value === value)); })),
      h('div.field', {}, h('span', {}, t('Jours de publication', 'Posting days')), week),
      h('p.hint', {}, t('Les jours servent de rappel. DemoCut ne poste rien à ta place.', 'The days are a reminder. DemoCut posts nothing for you.')),
      problem, h('div.row', {}, button(t('Créer', 'Create'), { type: 'submit', class: 'main', id: 'series-save' })))));
  (one ? titles : name).focus();
}

export function panel() {
  if (!known) return null;
  const nothing = !known.series.length && !known.films.length;
  return h('section.programme', {}, h('div.top', {}, h('h2', {}, t('Ton programme', 'Your schedule')),
    h('div.row', {}, h('a.btn', { id: 'notebook', href: '#/results' }, h('span', {}, t('Carnet', 'Notebook') + (known.due ? t(` · ${known.due} à noter`, ` · ${known.due} to note`) : ''))),
      button(t('Préparer une série', 'Prepare a series'), { id: 'new-series', onclick: () => prepare() }, 'plus'))),
  nothing ? h('p.hint', {}, t('Plusieurs vidéos d’un coup : même voix, un numéro sur chacune, un jour prévu, et des rendus qui se suivent.', 'Several videos at once: one voice, a number on each, a planned day, and renders one after another.')) : calendar(),
  lineUp(), known.series.length > 0 && h('div.shelf', {}, known.series.map(shelf)));
}
