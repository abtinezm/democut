// The same subject told longer, or in another language: each version is a project of its own.

import { call, studio } from './api.js';
import { app, complain, draw, during, settled } from './app.js';
import { said, t, TONGUES, tongue } from './i18n.js';
import { button, copy, h, line, toast } from './ui.js';

let family = [];
let known = null;       // the project the family was read for
let target = null;      // the language being translated to
let refused = null;     // what was wrong with the last try, as the server said it
let pasted = '';        // an answer from a chat window, kept when it is refused

const spoken = () => (app.plan.language || app.project.language || 'fr').slice(0, 2);
/** From another screen: the translation, open and in sight. */
export function toTranslate() {
  if (!target) target = spoken() === 'en' ? 'fr' : 'en';
  location.hash = `#/p/${app.project.id}/story`;
  setTimeout(() => {
    const pick = document.querySelector('#tongue');
    if (pick) { pick.scrollIntoView({ block: 'center' }); pick.focus(); }
  }, 120);
}

export async function meet() {
  const { id } = app.project;
  if (known !== id) { family = []; target = null; refused = null; pasted = ''; }
  known = id;
  try {
    const seen = (await studio('family', { project: id })).family;
    if (known === id) { family = seen; draw(); }
  } catch (error) { complain(error); }
}

function open(done) {
  target = null;
  pasted = '';
  location.hash = `#/p/${done.project}/story`;
  toast(done.created ? t('Nouvelle version, à part de la première', 'New version, apart from the first') : t('Version remise à jour', 'Version brought up to date'));
}

const make = (label, job) => during(label, async (signal) => {
  refused = null;
  try { open(await job(signal)); } catch (error) {
    if (error.name !== 'AbortError') refused = (error.problems || [error.message]).slice(0, 4);
    throw error;
  }
});

const longer = () => make(t('Je monte la version longue', 'Cutting the long version'), async (signal) => {
  await settled();
  return call('make_version', { project: app.project.id, kind: 'long' }, signal);
});

const translate = (text) => make(text ? t('Je vérifie la traduction', 'Checking the translation') : t('Ton IA traduit', 'Your AI is translating'), async (signal) => {
  await settled();
  return studio('translate', { project: app.project.id, language: target, ...(text ? { text } : {}) }, signal);
});

function translation() {
  const tool = app.about.tools.find((item) => item.name === app.about.ai);
  const box = h('textarea', { rows: 4, 'data-key': 'translated', 'data-live': '', required: true, spellcheck: 'false', id: 'translated',
    'aria-label': t('La traduction', 'The translation'), placeholder: t('Colle ici la réponse entière', 'Paste the whole answer here'),
    oninput: (event) => { pasted = event.target.value; } }, pasted);
  const pick = h('select', { id: 'tongue', 'data-key': 'tongue', 'aria-label': t('Langue de la traduction', 'Language of the translation'), onchange: (event) => { target = event.target.value; draw(); } },
    Object.keys(TONGUES).filter((code) => code !== spoken()).map((code) => h('option', { value: code, selected: code === target }, tongue(code)[0].toUpperCase() + tongue(code).slice(1))));
  return h('form.paste', { onsubmit: (event) => { event.preventDefault(); translate(box.value); } }, pick,
    tool ? button(t('Traduire avec ', 'Translate with ') + tool.label, { id: 'translate', onclick: () => translate() }, 'spark')
      : [button(t('Copier la demande', 'Copy the request'), { id: 'copy-translation', 'aria-label': t('Copier la demande de traduction', 'Copy the request for a translation'), onclick: () => copy(settled().then(() => studio('translation', { project: app.project.id, language: target })).then((made) => made.prompt)).catch(complain) }, 'copy'),
        h('p.hint', {}, t('Colle-la dans ton IA, puis rapporte sa réponse ici.', 'Paste it in your AI, then bring the answer back here.')),
        box, button(t('Monter cette version', 'Make this version'), { type: 'submit', id: 'take-translation' })]);
}

export function others() {
  const long = family.some((item) => item.length === 'long' && (item.language || '').slice(0, 2) === spoken());
  const row = (item) => {
    const what = [line(item.name), h('span.mono.dim', {}, tongue(item.language) + (item.length === 'long' ? ' · 60 s' : ''))];
    return item.project === app.project.id ? h('div', { 'aria-current': 'true' }, h('strong', {}, t('Celle-ci', 'This one')), what[1]) : h('a', { href: `#/p/${item.project}/story`, 'data-key': 'kin' + item.project }, what);
  };
  return h('section.others', {}, h('h2', {}, t('Autres ', 'Other '), h('em', {}, t('versions', 'versions'))),
    family.length > 1 ? h('nav.kin', { 'aria-label': t('Versions de cette vidéo', 'Versions of this video') }, family.map(row)) : null,
    refused && !app.busy && h('div.problem', { role: 'alert' }, refused.map((item) => h('p', {}, said(item)))),
    !app.busy && h('div.row', {},
      app.project.length !== 'long' && !long && button(t('Version longue', 'Long version'), { id: 'longer', onclick: longer, 'data-tip': t('60 à 75 secondes : le problème, les preuves, la limite', '60 to 75 seconds: the problem, the proofs, the limit') }),
      button(t('Traduire', 'Translate'), { id: 'translate-open', 'aria-expanded': target ? 'true' : 'false', onclick: () => { target = target ? null : spoken() === 'en' ? 'fr' : 'en'; draw(); } })),
    !app.busy && target && translation());
}
