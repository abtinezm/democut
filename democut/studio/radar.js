// What to show next: young public repositories on the rise, and the ones that were kept.

import { call, studio } from './api.js';
import { app, complain, draw, fromLink, working } from './app.js';
import { many, number, said, t } from './i18n.js';
import { button, h, icon, iconButton, line } from './ui.js';

let list = null;                // what the server last said
let topic = '';
let busy = false;
let filming = '';               // the one a project is being made of

const EASE = { easy: () => t('Facile à filmer', 'Easy to film'), medium: () => t('Faisable à filmer', 'Doable to film'), hard: () => t('Dur à filmer', 'Hard to film') };
const PLACE = { terminal: () => 'terminal', browser: () => t('navigateur', 'browser'), phone: () => t('téléphone', 'phone'), desktop: () => t('ordinateur', 'desktop app'), unclear: () => t('à vérifier', 'to check'), nothing: () => t('peu à montrer', 'little to show') };
const WARNED = {
  no_licence: () => t('Aucune licence : demande à l’auteur avant de montrer son travail.', 'No licence: ask the author before showing their work.'),
  unclear_licence: () => t('Licence maison : lis-la avant de filmer.', 'A licence of its own: read it before filming.'),
  one_contributor: () => t('Un seul contributeur.', 'A single contributor.'),
  stars_only: () => t('Beaucoup d’étoiles, peu d’autres traces : vérifie qu’il est vraiment utilisé.', 'Many stars, few other traces: check that people really use it.'),
};

function age(created) {
  const days = Math.max(0, Math.round((Date.now() - new Date(created)) / 864e5));
  return days < 1 ? t('né aujourd’hui', 'born today') : t(`né il y a ${many(days, 'jour', 'day')}`, `${many(days, 'jour', 'day')} old`);
}

function row(item, mine) {
  const talk = item.hn && item.hn.points ? item.hn : null;
  const judge = async (decision) => {
    try {
      list.kept = (await call('judge_subject', { repo: item.name, decision })).kept;
      list = { ...list, subjects: list.subjects.filter((one) => one !== item) };
      if (decision === 'forget') list = await studio('radar', { topic });
      draw();
    } catch (error) { complain(error); }
  };
  const episode = async () => {
    filming = item.name;
    await fromLink(item.url, true);
    filming = '';
    if (app.project) list = null;       // it now says which ones have a project
  };
  const rising = item.week !== null;
  const named = (label) => ({ 'aria-label': label + t(' : ', ': ') + item.name });       // ten rows, the same three buttons
  const film = `${EASE[item.film.ease]()} (${PLACE[item.film.place]()})`;
  return h('li.subject', {},
    h('p.gain', {}, h('strong', {}, rising ? '+' + number(item.week) : number(item.stars)), rising ? t('étoiles en 7 jours', 'stars in 7 days') : t('étoiles', 'stars')),
    h('div.head', {}, h('a', { href: item.url, target: '_blank', rel: 'noopener noreferrer', 'data-key': 'subject' + item.name }, line(item.name)),
      mine ? iconButton('close', t('Ne plus garder', 'Stop keeping'), { ...named(t('Ne plus garder', 'Stop keeping')), 'data-key': 'forget' + item.name, onclick: () => judge('forget') })
        : [iconButton('star', t('Garder pour plus tard', 'Keep for later'), { ...named(t('Garder pour plus tard', 'Keep for later')), 'data-key': 'keep' + item.name, onclick: () => judge('keep') }),
          iconButton('close', t('Ne plus proposer', 'Never propose again'), { ...named(t('Ne plus proposer', 'Never propose again')), 'data-key': 'refuse' + item.name, onclick: () => judge('refuse') })]),
    h('p', {}, item.about || t('Sans description.', 'No description.')),
    h('p.facts', {}, rising && h('span', {}, t(`${number(item.stars)} en tout`, `${number(item.stars)} in all`)),
      talk && h('a', { href: talk.url, target: '_blank', rel: 'noopener noreferrer', ...named(t('Hacker News : ', 'Hacker News: ') + many(talk.points, 'point', 'point')) }, t('Hacker News : ', 'Hacker News: ') + many(talk.points, 'point', 'point')),
      h('span', {}, age(item.created)), h('span', {}, item.licence ? `${film} · ${item.licence}` : film)),
    item.warnings.map((code) => h('p.careful', {}, icon('warn'), WARNED[code]())),
    app.busy && filming === item.name ? working()
      : item.project ? h('p.act', {}, h('a.btn', { href: `#/p/${item.project}/story`, ...named(t('Ouvrir l’épisode', 'Open the episode')), 'data-key': 'film' + item.name }, t('Ouvrir l’épisode', 'Open the episode')))
        : h('p.act', {}, button(t('En faire un épisode', 'Make an episode of it'), { ...named(t('En faire un épisode', 'Make an episode of it')), 'data-key': 'film' + item.name, disabled: Boolean(app.busy), onclick: episode }, 'film')));
}

async function look(again) {
  busy = true;
  draw();
  try { list = await call('find_subjects', { topic, count: 10, again }); } catch (error) { complain(error); }
  busy = false;
  draw();
}

export function panel() {
  if (!list) {
    list = { at: null, subjects: [], kept: [], notes: [], left_out: 0 };
    studio('radar', {}).then((found) => { list = found; draw(); }, complain);
  }
  const words = h('input', { type: 'text', 'data-key': 'topic', 'data-live': '', value: topic, maxlength: '60', autocomplete: 'off', spellcheck: 'false', placeholder: t('un sujet, si tu veux : cli, design', 'a topic, if you like: cli, design'), 'aria-label': t('Sujet', 'Topic') });
  const seen = Boolean(list.at) && topic === (list.topic || '');
  return h('section.radar', {}, h('h2', {}, t('Quoi montrer cette semaine', 'What to show this week')),
    h('p.hint', {}, t('Les projets publics récents qui montent, lus sur GitHub et Hacker News. DemoCut n’envoie que ta recherche.', 'Recent public projects on the rise, read from GitHub and Hacker News. DemoCut only sends your search.')),
    h('form.link-row', { onsubmit: (event) => { event.preventDefault(); const same = seen && words.value.trim() === topic; topic = words.value.trim(); if (!busy) look(same); } },
      words, button(busy ? t('Je cherche', 'Looking') : seen ? t('Actualiser', 'Refresh') : t('Voir ce qui monte', 'See what is rising'), { type: 'submit', disabled: busy, 'data-key': 'radar' })),
    list.notes.map((note) => h('p.careful', {}, icon('warn'), said(note))),
    list.kept.length > 0 && [h('h3', {}, t('Gardés', 'Kept')), h('ul.subjects', {}, list.kept.map((item) => row(item, true)))],
    list.at && h('h3', {}, t('Ça monte', 'Rising')),
    list.at && (list.subjects.length ? h('ul.subjects', { class: busy ? 'busy' : '' }, list.subjects.map((item) => row(item, false))) : h('p', {}, t('Rien de neuf sur ce sujet.', 'Nothing new on this topic.'))),
    list.at && h('p.hint', {}, t('Avant de filmer : essaie-le vraiment. Le nombre d’étoiles ne prouve rien, elles s’achètent.', 'Before filming: really try it. A number of stars proves nothing, they can be bought.'),
      list.left_out > 0 && ' ' + t(`${many(list.left_out, 'projet écarté', 'project', 'projets écartés')} (contenu adulte, piratage, contournement).`, `${many(list.left_out, 'projet', 'project')} left out (adult content, piracy, ways around a protection).`)));
}
