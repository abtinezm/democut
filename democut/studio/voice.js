// Who speaks: a voice from this computer, or yours.

import { fileUrl, studio, upload } from './api.js';
import { app, complain, draw, editPlan, pickScene, refresh, update } from './app.js';
import { many, number, said, seconds, t, TONGUES, tongue } from './i18n.js';
import { toTranslate } from './others.js';
import { film } from './rushes.js';
import { check, voiceInstall } from './setup.js';
import { bars, button, copy, h, icon, toast } from './ui.js';

const SILENCE = 'data:audio/wav;base64,UklGRiwAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQgAAAAAAAAAAAAAAA==';
let known = null;       // what the server says of the voices, for one project
let samples = new Map();
let sound = null;
let playing = null;
let foreign = false;
let sending = null;

const titled = (name) => name.split('_').map((part) => part[0].toUpperCase() + part.slice(1)).join(' ');
const speed = () => (app.plan && app.plan.voice && app.plan.voice.speed) || (known ? known.default_speed : 1);
const recorded = () => Boolean(app.plan && app.plan.voice && app.plan.voice.engine === 'recorded');

/** The voice a render would take: the plan's, or the first of the language. */
function current() {
  const voice = (app.plan && app.plan.voice) || {};
  if (recorded()) return null;
  const all = list();
  return all.find((item) => item.name === voice.name) || all.find((item) => item.spoken === known.language) || all[0];
}

const list = () => (known ? known.engines.filter((item) => item.available).flatMap((item) => item.voices.map((voice) => ({ ...voice, engine: item.engine }))) : []);

async function sample(voice) {
  const key = voice.engine + voice.name;
  if (!samples.has(key)) {
    samples.set(key, studio('voice_sample', { project: app.project.id, engine: voice.engine, voice: voice.name }));
    try { samples.set(key, await samples.get(key)); } catch (error) { samples.delete(key); throw error; }
    draw();
  }
  return samples.get(key);
}

function stop() {
  if (sound) sound.pause();
  playing = null;
  draw();
}

async function play(voice) {
  if (playing === voice.name) return stop();
  if (sound) sound.pause();
  // Safari lets a sound start later only on an element that began in the click.
  sound = new Audio(SILENCE);
  sound.play().catch(() => {});
  playing = voice.name;
  draw();
  try {
    const made = await sample(voice);
    if (playing !== voice.name) return;
    sound.pause();
    sound.src = fileUrl(app.project.id, made.file);
    sound.playbackRate = speed();
    sound.onended = stop;
    sound.ontimeupdate = () => {
      const wave = document.querySelector('.voice.playing .wave');
      if (wave && sound.duration) wave.style.setProperty('--p', sound.currentTime / sound.duration);
    };
    await sound.play();
  } catch (error) { playing = null; draw(); if (error.name !== 'AbortError') complain(error); }
}

/** Real waveforms, one voice after the other, while the page is being read. */
async function listen() {
  const project = app.project.id;
  for (const voice of list().filter((item) => item.spoken === known.language)) {
    if (!app.project || app.project.id !== project || app.screen !== 'voice') return;
    try { await sample(voice); } catch { return; }
  }
}

const choose = (voice) => editPlan((plan) => {
  const { rate } = plan.voice || {};
  plan.voice = { engine: voice.engine, name: voice.name, speed: speed(), ...(rate ? { rate } : {}) };
}, 'another voice');

function row(voice) {
  const made = samples.get(voice.engine + voice.name);
  const ready = made && !(made instanceof Promise);
  const chosen = current();
  const on = chosen && voice.name === chosen.name && voice.engine === chosen.engine;
  return h('li.voice', { class: (on ? 'on ' : '') + (playing === voice.name ? 'playing' : '') },
    h('button.play', { type: 'button', 'data-key': 'pl' + voice.name, 'data-voice': voice.name, 'aria-label': (playing === voice.name ? t('Arrêter ', 'Stop ') : t('Écouter ', 'Listen to ')) + titled(voice.name), onclick: () => play(voice) }, icon(playing === voice.name ? 'pause' : 'play')),
    h('button.who', { type: 'button', 'data-key': 'vo' + voice.name, 'aria-pressed': on ? 'true' : 'false', onclick: () => choose(voice) },
      h('strong', {}, titled(voice.name)),
      ready ? bars(made.peaks) : h('div.wave.flat', { class: made ? 'wait' : '' }),
      h('span.mono.dim', {}, ready ? seconds(made.duration / speed()) : ''),
      h('span.tag', {}, on ? t('Choisie', 'Chosen') : t('Choisir', 'Choose')),
      h('span.origin', {}, `${voice.origin} · ${voice.licence}`)));
}

async function bring(file) {
  if (!file) return;
  sending = 0;
  draw();
  try {
    const done = await upload(app.project.id, file, (part) => { sending = part; draw(); });
    const take = done.added[0];
    await refresh();
    if (!take || take.kind !== 'audio') return toast(t('Il faut un fichier audio', 'It has to be an audio file'), 'bad');
    await editPlan((plan) => { plan.voice = { engine: 'recorded', file: take.id }; }, 'recorded voice');
    if (recorded()) toast(t('Ta voix est dans le montage', 'Your voice is in the cut'));
  } catch (error) { complain(error); } finally { sending = null; draw(); }
}

function prompter() {
  const lines = app.plan ? app.plan.scenes.filter((scene) => scene.voice) : [];
  const words = lines.reduce((sum, scene) => sum + scene.voice.split(/\s+/).length, 0);
  const file = h('input', { type: 'file', accept: 'audio/*,.wav,.mp3,.m4a,.flac,.ogg', hidden: true, id: 'take', onchange: () => bring(file.files[0]) });
  return h('aside.prompter', { 'data-scroll': 'prompter' },
    h('h2', {}, t('Ou dis-le ', 'Or say it '), h('em', {}, t('toi-même', 'yourself'))),
    lines.length ? h('ol.lines', {}, lines.map((scene) => h('li', { 'data-scene': scene.id, class: scene.id === app.scene ? 'on' : '' }, h('button', { type: 'button', 'data-key': 'line' + scene.id, 'aria-current': scene.id === app.scene ? 'true' : undefined, onclick: () => pickScene(scene.id) }, scene.voice)))) : h('p.dim', {}, t('Aucune scène ne parle encore. Écris une phrase dans Histoire.', 'No scene speaks yet. Write a line in Story.')),
    h('div.take', {}, h('p.hint', {}, t(`${many(words, 'mot')}, environ ${number(Math.max(1, words / 2.9))} secondes. Une seule prise, dans l’ordre, avec une seconde de silence entre les phrases.`, `${many(words, '', 'word')}, about ${number(Math.max(1, words / 2.9))} seconds. One take, in order, with a second of silence between lines.`)),
      recorded() ? h('p.mine', {}, icon('check'), t('Ta prise est utilisée : ', 'Your take is in use: '), h('strong', {}, app.plan.voice.file || '')) : null,
      h('div.row', {}, button(sending !== null ? Math.round(sending * 100) + ' %' : recorded() ? t('Remplacer ma prise', 'Replace my take') : t('Ajouter ma prise', 'Add my take'), { disabled: !lines.length || sending !== null, id: 'bring', onclick: () => file.click() }, 'mic'),
        lines.length ? button(t('Copier le texte', 'Copy the text'), { onclick: () => copy(studio('script', { project: app.project.id }).then((made) => made.lines.map((item) => item.text).join('\n\n'))).catch(complain) }, 'copy') : null), file));
}

/** The language of the video is not the one of the screens: said here, with the way to change it. */
function speaks() {
  const code = ((app.plan && app.plan.language) || app.project.language || '').slice(0, 2);
  if (app.plan) {
    return h('div.speaks', {}, h('p', {}, t('Cette vidéo parle ', 'This video speaks '), h('strong', {}, tongue(code || 'fr'))),
      button(t('La traduire', 'Translate it'), { class: 'low', id: 'speaks', onclick: toTranslate }));
  }
  const pick = h('select', { id: 'speaks', 'data-key': 'speaks', onchange: () => update({ language: pick.value }) },
    !code && h('option', { value: '', selected: true, disabled: true }, t('celle de tes documents', 'the one of your documents')),
    Object.keys(TONGUES).map((one) => h('option', { value: one, selected: one === code }, tongue(one))));
  return h('label.speaks', {}, h('span', {}, t('Langue de la vidéo', 'Language of the video')), pick);
}

export function view() {
  if (known && known.installed !== app.voices) { known = null; setTimeout(enter); }
  const all = list();
  const mine = all.filter((item) => item.spoken === known.language);
  const others = all.filter((item) => item.spoken !== known.language);
  const shut = known && !all.length ? known.engines[0] : null;
  const pace = h('input', { type: 'range', min: '0.9', max: '1.2', step: '0.01', value: String(speed()), 'data-key': 'speed', disabled: recorded() || !app.plan, 'aria-label': t('Débit', 'Pace'),
    oninput: (event) => { pace.nextSibling.textContent = '×' + number(Number(event.target.value), 2); if (sound) sound.playbackRate = Number(event.target.value); },
    onchange: (event) => { const voice = current(); editPlan((plan) => { plan.voice = { ...(plan.voice || {}), ...(voice ? { engine: voice.engine, name: voice.name } : {}), speed: Number(event.target.value) }; }, 'voice speed'); } });
  return h('div.split.even', {}, h('section.voices', { 'data-scroll': 'voices' },
    h('div.screen-head', {}, h('h1', {}, t('La ', 'The '), h('em', {}, t('voix', 'voice'))), h('label.range.pace', {}, h('span', {}, t('Débit', 'Pace')), pace, h('span.mono', {}, '×' + number(speed(), 2)))),
    speaks(),
    !known && h('ul', { 'aria-live': 'polite', 'aria-label': t('Je cherche les voix…', 'Looking for the voices…') }, [0, 1, 2].map(() => h('li.voice.wait', { style: { height: '112px' } }))),
    shut && h('div.shut', {}, h('h2', {}, t('Aucune voix ici ', 'No voice here '), h('em', {}, t('pour l’instant', 'yet'))),
      h('p', {}, t('Pocket TTS lit tes textes sur cet ordinateur, sans compte. Sans elle, ta vidéo reste sous-titrée, et tu peux ajouter ta propre voix.', 'Pocket TTS reads your lines on this computer, with no account. Without it your video is still captioned, and you can add your own voice.')),
      app.setup && app.setup.voice.state !== 'ready' ? voiceInstall() : shut.reason && h('p.dim', {}, said(shut.reason))),
    shut && film(app, t('Elle se lit déjà sans le son', 'It already reads with the sound off')),
    h('ul', {}, mine.map(row)),
    others.length ? h('details.more', { open: foreign, ontoggle: (event) => { foreign = event.target.open; } }, h('summary', {}, icon('fold'), t(`${others.length} voix dans une autre langue`, `${others.length} voices in another language`)), h('ul', {}, others.map(row))) : null,
    all.length ? h('p.hint', {}, t('Ces voix tournent ici, sans compte ni réseau. Leurs licences autorisent un usage public, avec le crédit que DemoCut écrit dans post.md.', 'These voices run here, with no account and no network. Their licences allow public use, with the credit DemoCut writes in post.md.')) : null), prompter());
}

export async function enter() {
  try {
    if (!known || known.project !== app.project.id || known.revision !== app.project.revision) {
      if (!known || known.project !== app.project.id) samples = new Map();
      const { id, revision } = app.project;
      const installed = app.voices;
      known = { ...(await studio('voices', { project: id })), project: id, revision, installed };
      draw();
      if (!list().length) check();
    }
    listen();
  } catch (error) { complain(error); }
}
