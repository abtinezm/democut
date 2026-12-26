// The notebook: figures the user copies from their own posts, and what they say of the videos.

import { call, studio } from './api.js';
import { app, complain, draw } from './app.js';
import { reel } from './home.js';
import { many, number, said, sceneName, t } from './i18n.js';
import { lookOf } from './look.js';
import { button, choices, growing, h, icon, line, toast } from './ui.js';

let known = null;               // what the server last said
let open = null;                // the video whose figures are being written
let mark = '7d';                // and the moment they speak of
const drafts = new Map();       // what was typed and not kept yet

export async function enter() {
  try {
    [known, { projects: app.projects }] = await Promise.all([call('results_summary'), studio('projects')]);
  } catch (error) { complain(error); return; }
  draw();
}

const ENOUGH = 5;               // results.ENOUGH
const PLATFORMS = { tiktok: 'TikTok', reels: 'Reels', shorts: 'Shorts' };
const MARKS = { '24h': () => t('Après 24 h', 'After 24 h'), '7d': () => t('Après 7 jours', 'After 7 days') };
const FIELDS = [
  ['views', () => t('Vues', 'Views')], ['likes', () => t('J’aime', 'Likes')], ['comments', () => t('Commentaires', 'Comments')],
  ['shares', () => t('Partages', 'Shares')], ['saves', () => t('Favoris', 'Saves')], ['average_seconds', () => t('Durée moyenne vue (s)', 'Average watch (s)')],
];
const SIDES = {
  look: () => t('Habillage', 'Look'), length: () => t('Durée', 'Length'), opening: () => t('Première phrase', 'First words'),
  shows: () => t('Première image', 'First picture'), voice: () => t('Voix', 'Voice'), series: () => t('Série', 'Series'), language: () => t('Langue', 'Language'),
};
const WORDS = {
  'under 20 s': 'moins de 20 s', '20 to 30 s': '20 à 30 s', '30 to 45 s': '30 à 45 s', '45 to 60 s': '45 à 60 s', '60 s and more': '60 s et plus',
  question: 'une question', number: 'un chiffre', statement: 'une affirmation', synthetic: 'de synthèse', cloned: 'clonée', recorded: 'la tienne', supplied: 'fournie', none: 'aucune',
};
const value = (side, name) => (side === 'look' ? (lookOf({ look: name }) || { name }).name : side === 'shows' ? sceneName(name) : t(WORDS[name] || name, name));
const share = (part) => number(part * 100, part < 0.1 ? 1 : 0) + t(' %', '%');
const day = (at) => new Date(at).toLocaleDateString(t('fr-FR', 'en-GB'), { day: 'numeric', month: 'short' });
const key = (post) => post.job + post.platform;
const noted = (post, at) => post.figures.find((one) => one.mark === at);

/** What a screen shows, as a number: 12 400, 12,400, 12.4K, and 0:07 for a time. null: not a figure. */
export function figure(text, time = false) {
  const plain = text.replace(/[\s  ]/g, '').toLowerCase();
  if (time) {
    const clock = plain.match(/^(\d+):(\d{2})$/);
    if (clock) return Number(clock[1]) * 60 + Number(clock[2]);
    const spoken = plain.replace(/s$/, '').replace(',', '.');
    return /^\d+(\.\d+)?$/.test(spoken) ? Number(spoken) : null;
  }
  const short = plain.match(/^(\d+(?:[.,]\d+)?)([km])$/);
  if (short) return Math.round(Number(short[1].replace(',', '.')) * (short[2] === 'k' ? 1e3 : 1e6));
  return /^\d+$|^\d{1,3}([.,]\d{3})+$/.test(plain) ? Number(plain.replace(/[.,]/g, '')) : null;
}

function form(post, at, main = true) {
  const id = key(post) + at;
  const before = noted(post, at);
  if (!drafts.has(id)) drafts.set(id, Object.fromEntries(FIELDS.map(([name]) => [name, before && before[name] !== null ? String(before[name]) : ''])));
  const typed = drafts.get(id);
  const problem = h('p.problem', { role: 'alert', hidden: true });
  const fail = (text) => { problem.hidden = false; problem.textContent = text; };
  const send = async (event) => {
    event.preventDefault();
    const given = {};
    for (const [name, label] of FIELDS) {
      if (!typed[name].trim()) continue;
      const read = figure(typed[name], name === 'average_seconds');
      if (read === null) { fail(t(`${label()} : je ne lis pas de chiffre dans « ${typed[name]} ».`, `${label()}: there is no figure in “${typed[name]}”.`)); return; }
      given[name] = read;
    }
    if (given.views === undefined) { fail(t('Il faut au moins les vues.', 'The views are needed.')); return; }
    if (before && before.followers !== null) given.followers = before.followers;
    try {
      const done = await call('log_result', { project: post.project, job: post.job, platform: post.platform, mark: at, ...given });
      drafts.delete(id);
      open = null;
      if (done.notes.length) done.notes.forEach((note) => toast(said(note), 'bad'));
      else toast(t('Noté', 'Noted'));
      await enter();
    } catch (error) { fail(said(error.problems ? error.problems[0] : error.message)); }
  };
  const forget = async () => {
    try { await call('log_result', { project: post.project, job: post.job, platform: post.platform, mark: at, forget: true }); } catch (error) { complain(error); return; }
    drafts.delete(id);
    open = null;
    enter();
  };
  return h('form.figures', { onsubmit: send }, FIELDS.map(([name, label]) => h('label.field', {}, h('span', {}, label()),
    h('input', { type: 'text', inputmode: 'decimal', autocomplete: 'off', value: typed[name], 'data-key': id + name, required: name === 'views', oninput: (event) => { typed[name] = event.target.value; } }))),
  h('div.row', {}, button(t('Noter', 'Note'), { type: 'submit', class: main ? 'main' : '', 'data-key': id + 'save' }, 'check'),
    before && button(t('Effacer', 'Remove'), { class: 'plain', 'data-key': id + 'forget', onclick: forget }),
    post.url && h('a.btn', { href: post.url, target: '_blank', rel: 'noopener noreferrer' }, h('span', {}, t('Voir la vidéo', 'See the video')), icon('arrow'))), problem);
}

const title = (post) => h('div.what', {}, h('a', { href: `#/p/${post.project}/render`, 'data-key': 'post' + key(post) }, line(post.name)),
  h('span.dim', {}, [PLATFORMS[post.platform], day(post.at), post.client && t('client', 'client')].filter(Boolean).join(' · ')),
  post.made_of.hook && line(t(`« ${post.made_of.hook} »`, `“${post.made_of.hook}”`), 'span'));

function today() {
  const due = known.posts.filter((post) => post.due);
  if (!due.length) return known.posts.length > 0 && h('p.hint', {}, t('Rien à noter aujourd’hui. DemoCut le dira 24 h puis 7 jours après chaque post.', 'Nothing to note today. DemoCut will say so 24 h and 7 days after each post.'));
  return h('section', {}, h('h2', {}, t('À noter aujourd’hui', 'To note today')), h('ul.due', {}, due.map((post) => h('li', {}, title(post), h('span.is', {}, MARKS[post.due]()), form(post, post.due)))));
}

const seen = (one) => (one ? h('span.seen', { class: one.in_time ? '' : 'late', 'data-tip': one.in_time ? null : t('Lu trop tôt ou trop tard : pas comparé', 'Read too early or too late: not compared') },
  h('strong', {}, number(one.views)), one.reactions !== null && h('span.dim', {}, share(one.reactions) + t(' de réactions', ' reactions')), one.watched !== null && h('span.dim', {}, share(one.watched) + t(' regardés', ' watched')))
  : h('span.seen.dim', {}, '–'));

function videos() {
  if (!known.posts.length) return null;
  return h('section', {}, h('h2', {}, t('Tes vidéos en ligne', 'Your videos online')),
    h('div.posts', {}, h('div.post-row.names', { 'aria-hidden': 'true' }, h('span'), h('span', {}, t('Vues après 24 h', 'Views after 24 h')), h('span', {}, t('Vues après 7 jours', 'Views after 7 days')), h('span')),
      known.posts.map((post) => [h('div.post-row', {}, title(post), ['24h', '7d'].map((at) => seen(noted(post, at))),
        post.due && !post.figures.length ? h('span') : button(open === key(post) ? t('Fermer', 'Close') : post.figures.length ? t('Corriger', 'Correct') : t('Noter', 'Note'), { 'data-key': 'open' + key(post), 'aria-expanded': String(open === key(post)), onclick: () => {
          open = open === key(post) ? null : key(post);
          mark = !post.due && (noted(post, '7d') || !noted(post, '24h')) ? '7d' : '24h';
          draw();
        } })),
      open === key(post) && h('div.edit', {}, choices('mark', t('Moment des chiffres', 'When the figures were read'), Object.entries(MARKS).map(([name, words]) => [name, words()]), mark, (name) => { mark = name; draw(); }), form(post, mark, !known.posts.some((one) => one.due)))])));
}

function told(item) {
  const { finding } = item;
  if (!finding) return null;
  if (!finding.clear) return h('p.hint', {}, t('Pas de différence nette.', 'No clear difference.'));
  const best = value(item.side, finding.best);
  return h('p.lead', {}, t(`Piste : « ${best} » passe devant dans ${share(finding.share)} des comparaisons (${finding.videos} vidéos contre ${finding.others}). À confirmer, ce n’est pas une preuve.`,
    `Lead: “${best}” comes out ahead in ${share(finding.share)} of the comparisons (${finding.videos} videos against ${finding.others}). To be confirmed, it is not a proof.`));
}

function comparisons() {
  const worth = known.comparisons.filter((item) => item.groups.length > 1);
  const places = [...new Set(worth.map((item) => item.platform))];
  return h('section', {}, h('h2', {}, t('Ce que ça dit', 'What it says')),
    h('p.hint', {}, t(`Les vues après 7 jours, plateforme par plateforme. Il faut ${ENOUGH} vidéos de chaque côté pour comparer.`, `Views after 7 days, platform by platform. Each side needs ${ENOUGH} videos to be compared.`)),
    !worth.length && h('p.hint', {}, t('Rien à comparer pour l’instant.', 'Nothing to compare yet.')),
    places.map((place) => [h('h3', {}, PLATFORMS[place]), h('div.sides', {}, worth.filter((item) => item.platform === place).map((item) => h('div.side-by', {}, h('h4', {}, SIDES[item.side]()),
      h('ul', {}, item.groups.map((group) => h('li', { class: group.enough ? '' : 'few' }, line(value(item.side, group.value), 'span'),
        h('span.dim', {}, group.enough ? many(group.videos, 'vidéo', 'video') : t(`${group.videos} sur ${ENOUGH}`, `${group.videos} of ${ENOUGH}`)), h('strong', {}, group.enough ? number(group.views) : '–')))),
      told(item))))]));
}

function decision() {
  const now = new Date();
  const month = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  const named = (text) => new Date(text + '-15').toLocaleDateString(t('fr-FR', 'en-GB'), { month: 'long', year: 'numeric' });
  const mine = known.decisions.find((item) => item.month === month);
  const keep = async (event) => {
    try { known.decisions = (await studio('decide', { month, text: event.target.value })).decisions; toast(t('Gardé', 'Kept')); draw(); } catch (error) { complain(error); }
  };
  const past = known.decisions.filter((item) => item.month !== month);
  return h('section', {}, h('h2', {}, t('Ta décision du mois', 'Your decision of the month')),
    h('p.hint', {}, t('Une seule chose à changer dans tes prochaines vidéos. Ton IA la lira avant d’écrire.', 'One thing to change in your next videos. Your AI reads it before writing.')),
    growing({ value: mine ? mine.text : '', maxlength: '500', 'data-key': 'decision', 'data-live': '', 'aria-label': t('Décision de ', 'Decision for ') + named(month), placeholder: t('Commencer par une question', 'Open with a question'), onchange: keep }),
    past.length > 0 && h('dl.decided', {}, past.map((item) => [h('dt', {}, named(item.month)), h('dd', {}, item.text)])));
}

/** Nothing online yet: what is finished and only waits to be posted, or the way to a first video. */
function nothing() {
  const ready = (app.projects || []).filter((item) => item.state === 'video').slice(0, 4);
  return [h('p.first', {}, ready.length ? t('Aucune vidéo en ligne pour l’instant. Quand tu as posté, clique sur « C’est en ligne » dans l’onglet Publier : elle arrive ici.', 'No video online yet. Once you have posted one, click “It is online” in the Post tab: it comes here.')
    : t('Aucune vidéo pour l’instant. Montes-en une, poste-la, et ses chiffres se notent ici.', 'No video yet. Cut one, post it, and its figures are noted here.')),
  h('div.row.first', {}, h('a.btn.main', { href: ready.length ? `#/p/${ready[0].id}/render` : '#/', 'data-key': 'tofirst' },
    h('span', {}, ready.length ? t('Publier la dernière', 'Post the latest') : t('Faire une vidéo', 'Make a video')), icon('arrow'))),
  ready.length > 0 && h('section', {}, h('h2', {}, t('Prêtes à poster', 'Ready to post')), h('div.reels', { 'data-scroll': 'reels' }, ready.map(reel)))];
}

export function view() {
  if (!known) return h('div.results', {}, h('h1', {}, t('Ton ', 'Your '), h('em', {}, t('carnet', 'notebook'))));
  const { old, read } = known.coverage;
  return h('div.results', {}, h('h1', {}, t('Ton ', 'Your '), h('em', {}, t('carnet', 'notebook'))),
    h('p.hint', {}, t('Tu recopies les chiffres depuis tes applications. DemoCut ne va rien lire en ligne.', 'You copy the figures from your own apps. DemoCut reads nothing online.'),
      old > 0 && ' ' + t(`${read} sur ${old} ${old > 1 ? 'vidéos' : 'vidéo'} de plus d’une semaine ${read > 1 ? 'ont leurs' : 'a ses'} chiffres.`, `${read} of ${many(old, '', 'video')} over a week old ${read === 1 ? 'has its' : 'have their'} figures.`)),
    known.posts.length ? [today(), videos(), comparisons()]
      : nothing(),
    decision());
}
