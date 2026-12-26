// What this computer has, what it lacks, and the one thing to do about each.

import { studio } from './api.js';
import { app, complain, draw } from './app.js';
import { bytes, said, seconds, t } from './i18n.js';
import { gallery } from './home.js';
import { button, copy, h, icon, toast } from './ui.js';

let looking = 0;

/** Asks the server again, and keeps asking while something is being installed or missing. */
export async function check() {
  clearTimeout(looking);
  const before = app.setup;
  try { app.setup = await studio('setup'); } catch (error) { if (error.status === 401) complain(error); return; }
  const was = before && before.install.state === 'running';
  const now = app.setup.install.state;
  if (was && now === 'done') { app.voices = Date.now(); toast(t('Les voix sont installées', 'The voices are installed')); }
  if (before && !before.ready && app.setup.ready) toast(t('FFmpeg est là, tu peux monter', 'FFmpeg is here, you can cut'));
  if (was || now === 'running' || !before || JSON.stringify(before) !== JSON.stringify(app.setup)) draw();
  if (now === 'running') looking = setTimeout(check, 1000);
  else if (!app.setup.ready) looking = setTimeout(check, 4000);
}

async function install(cancel = false) {
  try {
    await studio('install_voice', cancel ? { cancel: true } : { language: app.project ? app.project.language || t('fr', 'en') : t('fr', 'en') });
    await check();
  } catch (error) { complain(error); }
}

/** A long path goes to the next line after a slash, not in the middle of a name. */
const command = (text) => h('div.fix', {}, h('pre', {}, ...text.match(/[^\\/]*[\\/]?/g).flatMap((part) => [part, h('wbr')])), button(t('Copier', 'Copy'), { onclick: () => copy(text), 'data-key': 'copy' + text.length }, 'copy'));

/** The voice, installed from here: what is being done, what is on the disk, and a way out. */
export function voiceInstall(main = false) {
  const { voice, install: run } = app.setup;
  if (run.state === 'running') {
    const step = { python: t('Je prépare son coin de disque', 'Making room for it'), packages: t('Je télécharge le moteur', 'Downloading the engine'), model: t('Je télécharge les voix', 'Downloading the voices') }[run.step];
    return h('div.meter', { role: 'status' }, h('span', {}, step), h('i.bar-run'),
      h('span.mono', {}, `${bytes(run.bytes)} · ${seconds(run.seconds, 0)}`), button(t('Arrêter', 'Stop'), { class: 'low', 'data-key': 'stopvoice', onclick: () => install(true) }));
  }
  return [run.state === 'failed' && h('p.problem', { role: 'alert' }, said(run.error || '')),
    voice.installable ? h('div.fix', {}, button(run.state === 'failed' ? t('Réessayer', 'Try again') : t('Installer les voix', 'Install the voices'), { id: 'install-voice', class: main ? 'main' : '', onclick: () => install() }, 'down'),
      h('span.hint', {}, t('Gratuit, dans le dossier de DemoCut, environ 1 Go.', 'Free, in DemoCut’s own folder, about 1 GB.')))
      : voice.command && command(voice.command)];
}

/** What is missing and needed is an alarm, what could be added is an offer. */
const part = (state, title, is, text, more, needed = false) => h('li', { class: state === 'ready' ? state : needed ? 'needed' : 'offered' }, icon(state === 'ready' ? 'check' : needed ? 'warn' : 'plus'),
  h('h2', {}, title), h('span.is', {}, is), h('p', {}, text), more);

export function view() {
  const { setup } = app;
  if (!setup) return h('div.setup', {}, h('div.say', {}, h('p.working', {}, t('Je regarde cet ordinateur…', 'Looking at this computer…'))));
  const { ffmpeg, motion, voice } = setup;
  const here = t('Installé', 'Installed');
  const missing = t('Absent', 'Missing');
  return h('div.setup', {},
    h('section.say', {},
      h('h1', {}, ffmpeg.state === 'ready' ? [t('Cet ', 'This '), h('em', {}, t('ordinateur', 'computer'))]
        : [t('Il manque ', 'One tool '), h('em', {}, t('un outil', 'is missing'))]),
      ffmpeg.state !== 'ready' && h('p', {}, t('Copie la commande, colle-la dans le Terminal, puis reviens ici : cette page le remarque toute seule.',
        'Copy the command, paste it in the Terminal, then come back: this page notices by itself.')),
      h('ul.parts', {},
        part(ffmpeg.state, 'FFmpeg', ffmpeg.state === 'ready' ? here : ffmpeg.state === 'partial' ? t('Incomplet', 'Incomplete') : missing,
          ffmpeg.state === 'partial' ? t(`Celui de cet ordinateur ne sait pas tout faire. Il lui manque : ${ffmpeg.lacks.join(', ')}.`, `The one on this computer cannot do everything. It lacks: ${ffmpeg.lacks.join(', ')}.`)
            : t('Il coupe, assemble et encode. Sans lui, pas de vidéo.', 'It cuts, assembles and encodes. No video without it.'), ffmpeg.command && command(ffmpeg.command), true),
        part(motion.state, t('Mouvement', 'Motion'), motion.state === 'ready' ? here : t('Moteur de secours', 'Fallback engine'),
          motion.state === 'ready' ? t('Titres, cartes et découpes sont animés avec Node et Remotion.', 'Titles, cards and cuts are animated with Node and Remotion.')
            : t('Sans Node, DemoCut monte avec FFmpeg : même histoire, moins de mouvement, et pas d’aperçu des scènes.', 'Without Node, DemoCut cuts with FFmpeg: same story, less motion, and no preview of the scenes.'), motion.command && command(motion.command)),
        part(voice.state, t('Voix', 'Voices'), voice.state === 'ready' ? here : t('Au choix', 'Optional'),
          voice.state === 'ready' ? t('Pocket TTS parle sur cet ordinateur, sans compte ni réseau.', 'Pocket TTS speaks on this computer, with no account and no network.')
            : t('Pocket TTS lit tes textes ici même. Tu peux aussi enregistrer ta voix.', 'Pocket TTS reads your lines right here. You can also record your own voice.'), voice.state !== 'ready' && voiceInstall())),
      h('div.row', {},
        setup.ready ? h('a.btn.main.big', { href: '#/', 'data-key': 'back' }, h('span', {}, t('Revenir au Studio', 'Back to the Studio')), icon('arrow'))
          : button(t('Vérifier maintenant', 'Check now'), { class: 'main big', id: 'check', onclick: check }, 'again'))),
    gallery());
}

export function enter() { check(); }
export const lacking = () => {
  if (!app.setup) return null;
  if (app.setup.install.state === 'running') return t('Installation des voix', 'Installing the voices');
  if (!app.setup.ready) return t('Il manque FFmpeg', 'FFmpeg is missing');
  if (app.setup.motion.state !== 'ready') return t('Moteur de secours', 'Fallback engine');
  if (app.setup.voice.state !== 'ready') return t('Voix à installer', 'Voices to install');
  return '';
};
