// Posting by hand: the text of each platform, the boxes to tick there, and what is online.

import { call, studio } from './api.js';
import { app, complain, editPlan, refresh, update } from './app.js';
import * as buffer from './buffer.js';
import { language, said, t } from './i18n.js';
import { button, choices, copy, download, growing, h, icon, toast } from './ui.js';

const kits = new Map();
let where = 'tiktok';           // the platform that is open
const picked = new Map();       // the caption chosen for each video

const PLACES = { voice: () => t('la voix', 'the voice'), screen: () => t('l’image', 'the picture'), caption: () => t('les légendes', 'the captions') };
const stamp = (output) => [output.job, picked.get(output.job) || 1, language(), app.project.revision, app.project.promotes, app.project.client, app.project.signing.credit, JSON.stringify(app.project.posted), app.project.reviews.length].join('|');

/** What the server says of this video now. The last answer stays until the next one is there. */
function read(output, redraw) {
  const key = stamp(output);
  const kept = kits.get(output.job);
  if (!kept || kept.key !== key) {
    kits.set(output.job, { key, kit: kept && kept.kit });
    call('publishing_kit', { project: app.project.id, job: output.job, caption: picked.get(output.job) || 1, language: t('fr', 'en') })
      .then((kit) => { if (kits.get(output.job).key === key) kits.set(output.job, { key, kit }); }, (error) => { kits.delete(output.job); complain(error); }).then(redraw);
  }
  return kits.get(output.job).kit;
}

/** Asks again: something moved that the stamp does not tell. */
function reread(output, redraw) {
  const kept = kits.get(output.job);
  if (kept) kits.set(output.job, { ...kept, key: '' });
  redraw();
}

/** Whether the scenes changed since this video was made. The words around it do not count. */
export const outdated = (output, redraw) => (output.revision !== app.project.revision || output.hook) && Boolean((read(output, redraw) || {}).cut_changed);

const words = (kit, change, said) => editPlan((plan) => {
  plan.post = { ...(plan.post || {}) };
  if (!plan.post.captions) plan.post.captions = [...kit.captions];
  return change(plan);
}, said);

// French keeps its high signs with the word before them; the plan keeps plain spaces.
const tied = (text) => text.replace(/ (?=[?!:;»])/g, '\u00a0');
const untied = (text) => text.replace(/\u00a0/g, ' ').trim();

function captions(output, kit, redraw) {
  const chosen = picked.get(output.job) || 1;
  const choose = (at) => { if ((picked.get(output.job) || 1) !== at) { picked.set(output.job, at); redraw(); } };
  return h('ol.picks', { role: 'radiogroup', 'aria-label': t('Légende', 'Caption') }, kit.captions.map((text, index) => h('li', { role: 'none', class: index + 1 === chosen ? 'on' : '' },
    h('input', { type: 'radio', name: 'caption', checked: index + 1 === chosen, 'data-key': 'caption' + index, 'aria-label': t('Prendre la légende ', 'Take caption ') + (index + 1), onchange: () => choose(index + 1) }),
    growing({ value: tied(text), 'data-key': 'words' + index, 'data-live': '', 'aria-label': t('Légende ', 'Caption ') + (index + 1), onfocus: () => choose(index + 1),
      onchange: (event) => { const value = untied(event.target.value); if (value) words(kit, (plan) => { plan.post.captions[index] = value; }, 'caption'); } }))));
}

function keyword(kit) {
  const input = h('input', { type: 'text', id: 'keyword', 'data-key': 'keyword', value: kit.keyword, maxlength: '40', autocomplete: 'off', placeholder: t('ce qu’on taperait pour te trouver', 'what people would type to find you'), 'aria-label': t('Mot-clé', 'Keyword'),
    onchange: () => editPlan((plan) => { plan.keyword = input.value.trim(); }, 'keyword') });
  return h('div.keyword', {}, input, kit.keyword ? h('ul', {}, Object.entries(PLACES).map(([place, name]) => {
    const there = !kit.keyword_missing.includes(place);
    return h('li', { class: there ? 'there' : 'missing' }, icon(there ? 'check' : 'warn'), there ? name() : t('Absent de ', 'Missing from ').concat(name()).replace('de les ', 'des '));
  })) : h('p.hint', {}, t('DemoCut vérifie qu’il est dit, montré et écrit.', 'DemoCut checks that it is said, shown and written.')));
}

const block = (label, text) => h('div.copyable', {}, h('p', {}, text), button(t('Copier', 'Copy'), { onclick: () => copy(text), 'aria-label': t('Copier : ', 'Copy: ') + label }, 'copy'));

async function posted(output, platform, given) {
  try {
    await call('mark_posted', { project: app.project.id, job: output.job, platform, ...given });
    await refresh();
    if (given.online !== false) toast(t('Noté. Bravo !', 'Noted. Well done!'));
  } catch (error) { complain(error); }
}

function step(output, platform, item) {
  const tick = (event) => {
    item.done = event.target.checked;
    studio('tick', { project: app.project.id, job: output.job, platform: platform.id, step: item.id, done: item.done }).catch(complain);
  };
  return h('li', { class: item.need }, h('label.check', {}, h('input', { type: 'checkbox', checked: item.done, 'data-key': 'step' + platform.id + item.id, onchange: tick }), h('span', {}, item.text)),
    item.source && h('a.dim', { href: item.source, target: '_blank', rel: 'noopener noreferrer', 'aria-label': t('Lire la règle sur ', 'Read the rule on ') + new URL(item.source).hostname }, t('La règle', 'The rule')));
}

function platformPanel(output, kit, platform) {
  const first = platform.title || platform.text;
  const place = h('input', { type: 'url', id: 'posted-url', 'data-key': 'posted-url', 'data-live': '', placeholder: t('Adresse de la vidéo, si tu l’as', 'Address of the video, if you have it'), 'aria-label': t('Adresse de la vidéo en ligne', 'Address of the online video'), maxlength: '300' });
  const online = platform.posted;
  return h('div.platform', {},
    platform.title && [h('h3', {}, t('Titre', 'Title')), block(t('titre', 'title'), platform.title), h('h3', {}, 'Description')],
    block(platform.name, platform.text),
    h('ul.boxes', {}, platform.steps.map((item) => step(output, platform, item))),
    online ? h('div.made', {}, icon('check'), h('span', {}, h('strong', {}, t('En ligne', 'Online')), h('span.dim', {}, new Date(online.at).toLocaleString(t('fr-FR', 'en-GB'), { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }))),
      online.url && h('a.btn', { href: online.url, target: '_blank', rel: 'noopener noreferrer' }, h('span', {}, t('La voir', 'See it')), icon('arrow')),
      h('a.btn', { href: '#/results' }, h('span', {}, t('Noter ses chiffres', 'Note its figures'))),
      button(t('Pas encore en ligne', 'Not online yet'), { class: 'plain', id: 'unpost', onclick: () => posted(output, platform.id, { online: false }) }))
      : [h('div.row', {}, h('a.btn.main', { id: 'open-upload', href: platform.upload, target: '_blank', rel: 'noopener noreferrer', onclick: () => copy(first) }, icon('copy'), h('span', {}, platform.title ? t('Copier le titre et ouvrir ', 'Copy the title and open ') + platform.name.split(' ')[0] : t('Copier et ouvrir ', 'Copy and open ') + platform.name.split(' ')[0])),
        h('p.hint', {}, t('La page s’ouvre dans ton navigateur. C’est toi qui publies.', 'The page opens in your browser. You do the posting.'))),
      h('form.row.online', { onsubmit: (event) => { event.preventDefault(); posted(output, platform.id, place.value.trim() ? { url: place.value.trim() } : {}); } }, place, button(t('C’est en ligne', 'It is online'), { type: 'submit', id: 'posted' }, 'check'))]);
}

/** An invitation, never a condition: a picture for the README of the user's own project. */
function readme(badge) {
  const tongue = badge.file.includes('badge-fr') ? 'fr' : 'en';
  const save = async () => { try { const { name, svg } = await studio('badge', { language: tongue }); download(name, svg); } catch (error) { complain(error); } };
  return [h('h2', {}, t('Dans ton README', 'In your README')),
    h('p.hint', {}, t('Si tu veux, un badge qui dit comment la démo est faite. Pose le fichier à côté du README, colle la ligne.', 'If you like, a badge that says how the demo was made. Put the file beside the README, paste the line.')),
    block(t('ligne du badge', 'line of the badge'), badge.markdown),
    h('div.row', {}, button(t('Enregistrer le badge', 'Save the badge'), { id: 'badge-save', onclick: save }, 'down'))];
}

/** The whole tab. */
export function panel(output, redraw) {
  const kit = read(output, redraw);
  if (!kit) return [96, 96, 64].map((tall) => h('div.copyable', {}, h('span.wait', { style: { height: tall + 'px' } })));
  const platform = kit.platforms.find((item) => item.id === where);
  const left = (item) => item.steps.filter((one) => one.need === 'must' && !one.done).length;
  return [
    h('h2', {}, t('Ta légende', 'Your caption')), captions(output, kit, redraw),
    h('h2', {}, t('Mot-clé', 'Keyword')), keyword(kit),
    h('h2', {}, t('Cette vidéo fait la promotion', 'This video promotes')),
    choices('promotes', t('Ce que la vidéo promeut', 'What the video promotes'), [
      ['nothing', t('De rien', 'Nothing')], ['own', t('De mon produit', 'My product')], ['paid', t('De quelqu’un qui paie', 'Somebody who pays')]], kit.promotes, (value) => update({ promotes: value })),
    h('p.hint', {}, kit.promotes === 'nothing' ? t('Aucune mention à ajouter.', 'No mention to add.') : kit.promotes ? t('La mention publicitaire ouvre chaque texte. Cette liste aide, ce n’est pas un avis juridique.', 'The advertising mention opens every text. This list helps, it is not legal advice.')
      : t('Même ton propre produit compte comme de la publicité. Choisis, les textes et les cases suivent.', 'Even your own product counts as advertising. Choose, the texts and the boxes follow.')),
    choices('platform', t('Plateforme', 'Platform'), kit.platforms.map((item) => [item.id, [item.name.split(' ').pop(), h('small', {}, item.posted ? t('en ligne', 'online') : left(item) ? t(`${left(item)} à faire`, `${left(item)} to do`) : t('prête', 'ready'))], item.name]), where, (value) => { where = value; redraw(); }),
    kit.notes.filter((note) => !note.startsWith('the plan has no keyword')).map((note) => h('p.problem', {}, said(note))),
    platformPanel(output, kit, platform),
    (!platform.posted || platform.buffer) && buffer.section(output, platform, picked.get(output.job) || 1, stamp(output), redraw, () => reread(output, redraw)),
    h('h2', {}, t('Commentaire à épingler', 'Comment to pin')), block(t('commentaire', 'comment'), kit.pinned_comment),
    kit.badge && readme(kit.badge),
  ];
}
