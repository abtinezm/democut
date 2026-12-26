// The plan as a storyboard: every scene with its real picture, its words and what you think of it.

import { call, fileUrl, studio } from './api.js';
import { app, boardScenes, complain, draw, during, editPlan, loadBoard, pickScene, queue, refresh, settled, tryExample, undo, update, working, writeStory } from './app.js';
import { language, many, said, sceneName, seconds, t } from './i18n.js';
import { gallery } from './home.js';
import { button, copy, growing, h, icon, iconButton, picture, timecode, toast } from './ui.js';
import { meet, others } from './others.js';
import { compare } from './versions.js';

const WORDS_PER_SECOND = 2.9;
const LEAST = { short: 20, long: 60 };      // seconds, as in lengths.py
let wish = '';
let pasting = false;
let refused = null;      // why the AI's last plan was not taken

const spoken = (text) => text.replace(/\s+([!?:;»…])/g, '$1').split(/\s+/).filter(Boolean).length;
const plain = (text) => (text || '').replace(/\*/g, '');
/** Where a scene keeps the words it shows. */
const written = (scene) => (['title', 'cta'].includes(scene.type) ? 'title' : 'headline');

function set(id, field, value, what) {
  return editPlan((plan) => {
    const scene = plan.scenes.find((item) => item.id === id);
    if (!scene) return false;
    if (value.trim()) scene[field] = value.trim();
    else delete scene[field];
    return true;
  }, what);
}

function shift(id, by) {
  editPlan((plan) => {
    const at = plan.scenes.findIndex((item) => item.id === id);
    if (at + by < 0 || at + by >= plan.scenes.length) return false;
    plan.scenes.splice(at + by, 0, ...plan.scenes.splice(at, 1));
    return true;
  }, 'scene moved');
}

async function drop(id) {
  await editPlan((plan) => {
    if (plan.scenes.length < 2) return false;
    plan.scenes = plan.scenes.filter((item) => item.id !== id);
    return true;
  }, 'scene removed');
  if (!app.plan.scenes.some((item) => item.id === id)) toast(t('Scène retirée', 'Scene removed'), 'ok', { label: t('Annuler', 'Undo'), run: undo });
}

function comment(text, scene) {
  return queue(async () => {
    const before = app.project.style;
    const done = await call('add_comment', { project: app.project.id, text, ...(scene ? { scene } : {}) });
    const revision = app.project.revision;
    await refresh();
    // "Accent orange" changes the look: that can be undone like the rest.
    if (JSON.stringify(before) !== JSON.stringify(app.project.style)) app.past.push({ style: before });
    loadBoard();
    if (done.comment.applied && done.comment.applied.length) toast(t('Noté, et déjà appliqué', 'Noted, and already applied'), 'ok', { label: t('Annuler', 'Undo'), run: undo });
    else toast(t('Noté pour ton IA', 'Noted for your AI'));
    return revision;
  });
}

function forget(item) {
  queue(async () => {
    await call('remove_comment', { project: app.project.id, comment: item.id });
    await refresh();
    loadBoard();
  });
}

const note = (item) => h('li.note', { class: item.status }, h('span', {}, item.text),
  item.status === 'done' && h('span.done', { 'data-tip': (item.applied || []).join(', ') || undefined }, icon('check'), t('fait', 'done')),
  iconButton('close', t('Effacer ce commentaire', 'Delete this comment'), { 'aria-label': t('Effacer ce commentaire : ', 'Delete this comment: ') + item.text, onclick: () => forget(item), 'data-key': 'nx' + item.id }));

function noteField(key, scene, placeholder, where = '') {
  const send = () => { const text = field.value.trim(); if (text) { field.value = ''; comment(text, scene); } };
  const field = h('input', { type: 'text', 'data-key': key, 'data-live': '', placeholder, maxlength: '500',
    'aria-label': scene ? t('Commenter cette scène', 'Comment on this scene') + where : t('Commenter la vidéo', 'Comment on the video'),
    onkeydown: (event) => { if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); send(); } } });
  return h('div.note-field', {}, field, iconButton('plus', t('Ajouter le commentaire', 'Add the comment'), { onclick: send, 'aria-label': t('Ajouter le commentaire', 'Add the comment') + (where || t(', toute la vidéo', ', the whole video')) }));
}

function card(item, at, count) {
  const { scene } = item;
  const on = item.id === app.scene;
  const field = written(scene);
  // Heard one after the other, the same three buttons of every scene have to say which one.
  const where = t(', scène ', ', scene ') + (at + 1);
  const words = spoken(scene.voice || '');
  const notes = app.project.comments.filter((one) => one.scene === scene.id);
  const problem = app.problem && app.problem.scene === scene.id ? app.problem.text : null;
  return h('li.card', { class: on ? 'on' : '', 'data-scene': scene.id, onfocusin: () => { if (app.scene !== scene.id) pickScene(scene.id); } },
    h('button.still', { type: 'button', tabindex: '-1', 'aria-label': t('Choisir la scène ', 'Pick scene ') + (at + 1), onclick: () => pickScene(scene.id), class: app.boardBusy ? 'busy' : '' },
      item.src ? picture(item.src, plain(scene.headline || scene.title || scene.voice || ''), { key: 'card' }) : h('span.wait', { 'aria-hidden': 'true' })),
    h('div.card-body', {},
      h('div.card-head', {}, h('span.mono.no', {}, String(at + 1).padStart(2, '0')), h('strong', {}, sceneName(scene.type)),
        h('span.mono.dim', {}, timecode(item.start)), h('span.mono.dim', {}, seconds(item.duration)),
        h('span.acts', {}, iconButton('up', t('Plus tôt', 'Earlier'), { disabled: at === 0, 'aria-label': t('Plus tôt', 'Earlier') + where, 'data-key': 'su' + scene.id, onclick: () => shift(scene.id, -1) }),
          iconButton('down', t('Plus tard', 'Later'), { disabled: at === count - 1, 'aria-label': t('Plus tard', 'Later') + where, 'data-key': 'sd' + scene.id, onclick: () => shift(scene.id, 1) }),
          iconButton('close', t('Retirer cette scène', 'Remove this scene'), { disabled: count < 2, 'aria-label': t('Retirer cette scène', 'Remove this scene') + where, 'data-key': 'sx' + scene.id, onclick: () => drop(scene.id) }))),
      h('label.say', {}, h('span.lab', {}, icon('mic'), t('Voix', 'Voice'),
        words ? h('span.mono.dim', {}, many(words, 'mot', 'word') + ' · ' + seconds(words / WORDS_PER_SECOND)) : null),
      growing({ value: scene.voice || '', 'data-key': 'v' + scene.id, lang: app.plan.language || language(),
        placeholder: t('Personne ne parle ici. Écris une phrase si l’image ne suffit pas.', 'Nobody speaks here. Write a line if the picture is not enough.'),
        onchange: (event) => set(scene.id, 'voice', event.target.value, 'voice edited') })),
      h('label.shown', {}, h('span.lab', {}, t('À l’écran', 'On screen')),
        h('input', { type: 'text', value: scene[field] || '', 'data-key': 't' + scene.id, placeholder: t('Titre, avec un *mot* en couleur', 'Title, with one *word* in colour'),
          onchange: (event) => set(scene.id, field, event.target.value, 'title edited') })),
      problem && h('p.problem', { role: 'alert' }, problem),
      notes.length ? h('ul.notes', {}, notes.map(note)) : null,
      noteField('n' + scene.id, scene.id, at === 0 ? t('Un commentaire : « plus court », « montre le bouton export »', 'A comment: “shorter”, “show the export button”') : t('Un commentaire sur cette scène', 'A comment on this scene'), where)));
}

function hooks() {
  const drawn = new Map((app.board && app.board.hooks || []).map((item) => [item.id, item]));
  const variants = app.plan.hook_variants || [];
  const first = boardScenes()[0];
  if (!variants.length) {
    return h('section.hooks.none', {}, h('div', {}, h('h2', {}, t('Les deux premières ', 'The first two '), h('em', {}, t('secondes', 'seconds'))),
      h('p', {}, t('C’est là qu’on reste ou qu’on part. Compare trois autres ouvertures.', 'That is where people stay or leave. Compare three other openings.'))),
    button(t('Proposer 3 accroches', 'Suggest 3 hooks'), { id: 'hooks', disabled: Boolean(app.busy), onclick: () => during(t('J’écris trois accroches', 'Writing three hooks'), async (signal) => {
      await studio('hooks', { project: app.project.id }, signal);
      await refresh();
      loadBoard();
    }) }));
  }
  const pick = (id, job) => queue(async () => {
    await call('pick_hook', { project: app.project.id, hook: id });
    await refresh();
    app.scene = app.plan.scenes[0].id;
    if (job) app.jobId = job;
    loadBoard();
    toast(t('Nouvelle ouverture', 'New opening'), 'ok', { label: t('Annuler', 'Undo'), run: undo });
  });
  const option = (scene, src, on) => h('button.hook', { type: 'button', class: on ? 'on' : '', 'data-key': 'h' + scene.id, 'data-hook': on ? 'on' : scene.id, 'aria-pressed': on ? 'true' : 'false', onclick: () => !on && pick(scene.id) },
    h('span.hook-pic', { class: app.boardBusy ? 'busy' : '' }, src ? picture(src, '', { key: 'hook' }) : h('span.wait', { 'aria-hidden': 'true' })),
    h('span.hook-say', {}, h('b.mono', {}, on ? t('À l’antenne', 'On air') : t('Essayer', 'Try')), h('strong', {}, plain(scene.headline || scene.title)), h('span', {}, scene.voice || '')));
  const still = (scene) => (drawn.has(scene.id) ? fileUrl(app.project.id, drawn.get(scene.id).file) : null);
  return h('section.hooks', {}, h('div.hooks-head', {}, h('h2', {}, t('L’', 'The '), h('em', {}, t('accroche', 'hook'))),
    button(t('Comparer en vidéo', 'Compare as videos'), { id: 'compare', onclick: () => compare([first, ...variants.map((scene) => ({ scene, src: still(scene) }))], pick) }, 'play')),
    h('div.hook-row', {}, option(first.scene, first.src, true),
      variants.map((scene) => option(scene, still(scene), false))));
}

function received(done) {
  const left = done.warnings.length;
  toast(done.summary ? said(done.summary) : t(`Nouvelle version : ${done.scenes} scènes, ${seconds(done.duration)}`, `New version: ${done.scenes} scenes, ${seconds(done.duration)}`), 'ok', { label: t('Annuler', 'Undo'), run: undo });
  return left;
}

async function ask() {
  const text = wish;
  // Minutes of waiting deserve more than a message that goes away.
  refused = null;
  await during(t('Ton IA travaille', 'Your AI is working'), async (signal) => {
    let done;
    try { done = await studio('ask', { project: app.project.id, wish: text }, signal); } catch (error) {
      if (error.name !== 'AbortError') refused = (error.problems || [error.message]).slice(0, 4).map(said);
      throw error;
    }
    wish = '';
    await refresh();
    app.scene = app.plan.scenes[0].id;
    loadBoard();
    received(done);
  });
}

async function takePlan(text) {
  await during(t('Je vérifie ce plan', 'Checking this plan'), async (signal) => {
    const done = await studio('import', { project: app.project.id, text }, signal);
    pasting = false;
    await refresh();
    app.scene = app.plan.scenes[0].id;
    loadBoard();
    received(done);
  });
}

async function choose(ai) {
  try {
    Object.assign(app.about, await studio('settings', { ai }));
    draw();
  } catch (error) { complain(error); }
}

function assistant() {
  const { ai, tools } = app.about;
  const on = tools.find((item) => item.name === ai);
  const field = growing({ value: wish, 'data-key': 'wish', 'aria-label': t('Demande à ton IA', 'Request to your AI'),
    placeholder: t('« Rends l’ouverture plus sèche, et finis sur la commande »', '“Make the opening sharper, and end on the command”') });
  field.addEventListener('input', () => { wish = field.value; });
  const paste = pasting && h('form.paste', { onsubmit: (event) => { event.preventDefault(); takePlan(box.value); } });
  const box = pasting && h('textarea', { rows: 5, id: 'paste', 'data-key': 'paste', 'data-live': '', required: true, spellcheck: 'false', 'aria-label': t('Réponse de l’IA', 'The AI’s answer'),
    placeholder: t('Colle ici la réponse entière, ou un edit-plan.json', 'Paste the whole answer here, or an edit-plan.json') });
  if (paste) paste.append(box, button(t('Importer ce plan', 'Import this plan'), { type: 'submit', id: 'import' }));
  const opener = button(on ? t('Importer un plan', 'Import a plan') : t('Importer sa réponse', 'Import its answer'), { id: 'paste-open', class: on ? 'low' : '', 'aria-expanded': pasting ? 'true' : 'false',
    onclick: () => { pasting = !pasting; draw(); requestAnimationFrame(() => { const at = pasting && document.querySelector('#paste'); if (at) at.focus(); }); } }, on ? null : 'down');
  // The clipboard is asked for in the click itself: Safari refuses it a moment later.
  const copyPrompt = () => copy(settled().then(() => studio('prompt', { project: app.project.id, wish })).then((made) => made.prompt))
    .then(() => { pasting = true; draw(); }, complain);
  return h('section.ai', {}, h('h2', {}, t('Demander à mon ', 'Ask my '), h('em', {}, t('IA', 'AI'))),
    field,
    app.busy ? working()
      : on ? h('div.row', {}, button(t('Demander à ', 'Ask ') + on.label, { id: 'ask', onclick: ask }, 'spark'),
        h('button.link', { type: 'button', onclick: () => choose('off') }, t('désactiver', 'switch off')))
        // With no AI switched on, the request travels by hand: three steps, each where it is done.
        : h('ol.relay', { 'aria-label': t('Passer par ton IA', 'Going through your AI') },
          h('li', {}, button(t('Copier la demande', 'Copy the request'), { id: 'copy-prompt', onclick: copyPrompt }, 'copy')),
          h('li', {}, h('p', {}, t('Colle-la dans ChatGPT, Claude ou une autre IA', 'Paste it in ChatGPT, Claude or another AI'))),
          h('li', {}, opener, paste)),
    !app.busy && refused && h('div.problem', { role: 'alert' }, h('strong', {}, t('Sa réponse n’a pas pu être montée, rien n’a changé.', 'Its answer could not be used, nothing has changed.')), refused.map((item) => h('p', {}, item))),
    !app.busy && !on && tools.length ? h('div.optin', {}, h('p', {}, t('Plus direct : laisse DemoCut parler à l’IA déjà installée ici. Elle reçoit tes textes, tes commentaires et huit images au plus, avec ton propre abonnement.', 'More direct: let DemoCut talk to the AI already installed here. It gets your texts, your comments and eight pictures at most, on your own subscription.')),
      h('div.row', {}, tools.map((item) => button(t('Activer ', 'Use ') + item.label, { id: 'use-' + item.name, onclick: () => choose(item.name) })))) : null,
    on && !app.busy && [h('div.row.minor', {}, button(t('Copier la demande', 'Copy the request'), { class: 'low', id: 'copy-prompt', onclick: copyPrompt }), opener), paste]);
}

function brief() {
  const notes = app.project.comments.filter((item) => !item.scene || !app.plan.scenes.some((scene) => scene.id === item.scene));
  return h('section.brief', {}, h('h2', {}, t('Le brief', 'The brief')),
    growing({ value: app.project.goal || '', 'data-key': 'goal', maxlength: '2000', 'aria-label': t('Le brief', 'The brief'),
      placeholder: t('À qui parle cette vidéo, et que doit-on retenir ?', 'Who is this video for, and what must stay?'),
      onchange: (event) => update({ goal: event.target.value }) }),
    notes.length ? h('ul.notes', {}, notes.map(note)) : null,
    noteField('nall', null, t('« plus punchy », « pas d’emoji »', '“more punchy”, “no emoji”')));
}

export function view() {
  if (!app.plan) {
    const ready = app.project.inputs.length > 0;
    return h('div.empty', {}, h('div.say', {}, h('h1', {}, t('Pas encore d’', 'No '), h('em', {}, t('histoire', 'story')), t('', ' yet')),
      h('p', {}, ready ? t('Tes rushes sont prêts. DemoCut monte une première version en quelques secondes, à toi de la corriger.', 'Your rushes are ready. DemoCut cuts a first version in seconds, then you correct it.')
        : t('Tes rushes l’écrivent : une capture, un enregistrement ou un README suffit.', 'It is written from your rushes: a recording, a screenshot or a README is enough.')),
      app.busy ? h('span.working', {}, app.busy.label + '…') : h('div.row', {}, ready
        ? button(t('Monter une première version', 'Cut a first version'), { class: 'main big', id: 'write', onclick: writeStory }, 'arrow')
        : [h('a.btn.main.big', { href: `#/p/${app.project.id}/rushes`, 'data-key': 'torushes' }, h('span', {}, t('Ajouter des rushes', 'Add rushes')), icon('arrow')),
          button(t('Essayer avec un exemple', 'Try with an example'), { class: 'big', onclick: tryExample, 'data-key': 'try' }, 'play')])), gallery());
  }
  const scenes = boardScenes();
  const total = scenes.length ? Math.max(...scenes.map((item) => item.start + item.duration)) : 0;
  // The length told with the first version is not the one of this version.
  // Said of the plan it came with: some of it is settled since.
  const spoken = app.plan.scenes.filter((scene) => (scene.voice || '').trim()).length;
  const notes = (app.notes || []).filter((item) => !/^it lasts/.test(item) && !(spoken > 2 && /^the documents are in/.test(item)));
  const least = LEAST[app.project.length];
  if (app.board && total < least) notes.push(`it lasts ${Math.round(total)} seconds, under the ${least} it needs`);
  return h('div.split', {},
    h('section.story', { 'data-scroll': 'story' },
      h('h1.offscreen', {}, t('Histoire', 'Story')),
      hooks(),
      h('div.screen-head', {}, h('h2', {}, t('Le montage', 'The cut')), h('span.mono.dim', {}, many(scenes.length, 'scène', 'scene') + ' · ' + t('environ ', 'about ') + seconds(total, 0))),
      app.boardError && h('p.problem', { role: 'alert' }, said(app.boardError.message)),
      h('ol.cards', {}, scenes.map((item, at) => card(item, at, scenes.length)))),
    h('aside.pane', { 'data-scroll': 'pane' }, brief(), assistant(), others(),
      notes.length ? h('section.advice', {}, h('h2', {}, t('À savoir', 'Good to know')), notes.map((item) => h('p', {}, said(item)))) : null));
}

export function enter() {
  if (!app.board && app.plan) loadBoard();
  if (app.plan) meet();
}
