// The render as it happens, then everything needed to post it.

import { call, fileUrl, studio } from './api.js';
import { app, boardScenes, complain, draw, follow, startRender } from './app.js';
import * as client from './client.js';
import { lookOf } from './look.js';
import { bytes, checkFound, checkName, said, seconds, t, tongue } from './i18n.js';
import { gallery } from './home.js';
import * as publish from './publish.js';
import { button, celebrate, choices, h, icon, picture, player, timecode, toast } from './ui.js';

const results = new Map();
const failed = new Map();
let screen = null;      // the player survives a redraw
let tab = 'kit';        // what the middle of the result shows

const running = () => app.job && ['queued', 'running'].includes(app.job.state);
const finished = () => app.outputs.filter((item) => item.state === 'done');

function shown() {
  if (running()) return null;
  const done = finished();
  return done.find((item) => item.job === app.jobId) || done.filter((item) => !item.aside).pop() || done[done.length - 1] || null;
}

/** Who signs the video is judged by the server: ask it again. */
export const resultsChanged = () => results.clear();

function load(job) {
  if (results.has(job)) return;
  results.set(job, null);
  studio('result', { project: app.project.id, job }).then((seen) => results.set(job, seen), (error) => { results.delete(job); failed.set(job, error); complain(error); }).then(draw);
}

const STAGES = [
  [0, 'Voix', 'Voice'], [0.2, 'Scènes', 'Scenes'], [0.7, 'Assemblage', 'Assembly'], [0.95, 'Couverture et post', 'Cover and post'], [0.98, 'Contrôle', 'Checks'],
];

function live() {
  const { job } = app;
  const scenes = boardScenes();
  // The scene being drawn is about as far along the video as the drawing is.
  const part = Math.min(1, Math.max(0, (job.progress - 0.2) / 0.5));
  const total = scenes.length ? scenes[scenes.length - 1].start + scenes[scenes.length - 1].duration : 0;
  const now = scenes.find((item) => item.start + item.duration >= part * total) || scenes[0];
  const at = STAGES.reduce((best, item, index) => (job.progress >= item[0] ? index : best), 0);
  return h('div.live', {},
    h('div.phone', {}, now && now.src ? picture(now.src, '', { key: 'live' }) : h('span.wait', { 'aria-hidden': 'true' }), h('i.scan', { style: { '--p': part } })),
    h('div.live-body', { role: 'status', 'aria-live': 'off' },
      h('p.kicker', {}, h('i.rec'), job.state === 'queued' ? t('En attente', 'Waiting') : job.quality === 'final' ? t('Version finale', 'Final cut') : t('Brouillon', 'Draft')),
      h('p.percent', {}, String(Math.round(job.progress * 100)), h('small', {}, '%')),
      h('p.now', {}, said(job.message)[0].toUpperCase() + said(job.message).slice(1)),
      h('div.reel-line', { 'aria-hidden': 'true', style: { '--n': scenes.length } }, scenes.map((item) => h('span.thumb', { class: item === now && at === 1 ? 'on' : part * total >= item.start + item.duration || at > 1 ? 'past' : '' },
        item.src ? picture(item.src, '', { key: 'reel' + item.id }) : h('span.wait')))),
      h('ol.stages', {}, STAGES.map(([, fr, en], index) => h('li', { class: index < at ? 'past' : index === at ? 'on' : '' }, h('i'), t(fr, en)))),
      h('div.progress', { role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(Math.round(job.progress * 100)), 'aria-label': t('Avancement', 'Progress') }, h('i', { style: { '--p': job.progress } }), scenes.map((item) => h('b', { style: { left: (0.2 + 0.5 * item.start / (total || 1)) * 100 + '%' } }))),
      h('div.row', {}, button(t('Annuler', 'Cancel'), { onclick: () => call('cancel_job', { job: job.job }).catch(complain) }),
        h('p.hint', {}, t('Tu peux continuer à travailler, la version en cours ne bouge plus.', 'You can keep working, this version will not change.')))));
}

function checks(seen, job) {
  const { qa } = seen;
  if (!qa || !qa.checks || !qa.checks.length) {
    return h('section.qa', { tabindex: '-1', 'aria-label': t('Contrôle qualité', 'Quality check') }, h('h2', {}, t('Contrôle qualité', 'Quality check')), h('p.hint', {}, t('Un brouillon n’est pas contrôlé d’office.', 'A draft is not checked by default.')),
      app.busy ? h('span.working', {}, t('Je contrôle…', 'Checking…')) : button(t('Contrôler cette vidéo', 'Check this video'), { id: 'qa', onclick: async () => {
        app.busy = { label: '', stop: new AbortController(), since: Date.now() };
        draw();
        try { await call('qa', { project: app.project.id, job }); results.delete(job); } catch (error) { complain(error); }
        app.busy = null;
        draw();
      } }));
  }
  const bad = qa.checks.filter((item) => item.status !== 'pass');
  const good = qa.checks.length - bad.length;
  return h('section.qa', { tabindex: '-1', 'aria-label': t('Contrôle qualité', 'Quality check') }, h('h2', {}, t('Contrôle qualité', 'Quality check'), h('span.score.mono', { class: bad.length ? '' : 'full' }, `${good}/${qa.checks.length}`)),
    h('ul', {}, [...bad, ...qa.checks.filter((item) => item.status === 'pass')].map((item) => h('li', { class: item.status }, icon(item.status === 'pass' ? 'check' : 'warn'), h('span', {}, checkName(item.check || item.name)), item.status !== 'pass' && h('small', {}, checkFound(item.detail))))));
}

/** The room with its furniture under covers, while the video's sheet is read. */
const opening = () => h('div.result', { role: 'status', 'aria-label': t('J’ouvre la vidéo…', 'Opening the video…') },
  h('section.watch', {}, h('div.player', {}, h('div.phone', {}, h('span.wait')))),
  h('div.desk', {}, h('section.post', {}, h('div.screen-head', {}, h('h1', {}, t('J’ouvre la ', 'Opening the '), h('em', {}, t('vidéo', 'video')))),
    [96, 96, 64].map((tall) => h('div.copyable', {}, h('span.wait', { style: { height: tall + 'px' } })))), h('aside.side')));

/** What the checks found, said beside the way to keep the video; the list itself may be further down. */
function verdict(seen) {
  const found = (seen.qa && seen.qa.checks) || [];
  const bad = found.filter((item) => item.status !== 'pass').length;
  const short = !found.length ? t('Pas encore contrôlée', 'Not checked yet') : bad ? t(`${bad} à revoir`, `${bad} to review`) : t(`${found.length} contrôles passés`, `${found.length} checks passed`);
  return button(short,
    { class: 'big verdict' + (bad ? ' bad' : ''), id: 'verdict', 'aria-label': short + (bad ? t(` sur ${found.length} contrôles`, ` of ${found.length} checks`) : '') + t('. Voir le contrôle qualité', '. See the quality check'),
      onclick: () => { const box = document.querySelector('.qa'); box.scrollIntoView({ block: 'start' }); box.focus({ preventScroll: true }); } }, found.length && !bad ? 'check' : 'warn');
}
const inTongue = () => { const spoken = (app.plan && app.plan.language) || app.project.language; return spoken ? `  ·  ${t('en ', 'in ')}${tongue(spoken)}` : ''; };

function result(output) {
  const seen = results.get(output.job);
  if (!seen && failed.has(output.job)) {
    return h('div.empty', {}, h('div.say', {}, h('h1', {}, t('La vidéo est là, ', 'The video is there, '), h('em', {}, t('pas sa fiche', 'not its sheet'))),
      h('p.problem', { role: 'alert' }, said(failed.get(output.job).message)),
      h('div.row', {}, button(t('Réessayer', 'Try again'), { class: 'main', onclick: () => { failed.delete(output.job); draw(); } }),
        button(t('Ouvrir le dossier', 'Open the folder'), { onclick: () => studio('reveal', { project: app.project.id, job: output.job }).catch(complain) }, 'folder'))), gallery());
  }
  if (!seen) { load(output.job); return opening(); }
  const file = (name) => fileUrl(app.project.id, `${output.folder}/${name}`, output.job);
  if (!screen || screen.job !== output.job) {
    screen = { job: output.job, node: player(file('final.mp4'), file('cover.png'), seen.cuts.slice(1).map((at) => at / seen.duration)) };
  }
  // Just finished, and seen for the first time: it plays, once.
  const fresh = app.fresh === output.job;
  if (fresh) {
    app.fresh = null;
    screen.fresh = true;
    const video = screen.node.querySelector('video');
    setTimeout(() => {
      video.play().catch(() => { video.muted = true; return video.play(); }).catch(() => {});
      celebrate(screen.node.parentNode);
    }, 60);
  }
  const old = publish.outdated(output, draw);
  const made = h('div.result', {},
    h('section.watch', {}, screen.node),
    h('div.desk', {}, h('section.post', { 'data-scroll': 'post' },
      h('div.screen-head', {}, h('h1', {}, screen.fresh ? [t('C’est ', 'It is '), h('em', {}, t('monté', 'cut'))] : [output.quality === 'final' ? t('Ta version ', 'Your final ') : t('Ton ', 'Your '), h('em', {}, output.quality === 'final' ? t('finale', 'cut') : t('brouillon', 'draft'))]),
        h('p.mono.dim', {}, `${seconds(seen.duration)}  ·  ${seen.width}×${seen.height}  ·  ${bytes(seen.bytes)}${inTongue()}`)),
      old && h('p.stale', {}, t('Le montage a changé depuis cette vidéo.', 'The cut has changed since this video.'), button(t('Remonter', 'Render again'), { onclick: () => startRender(output.quality) })),
      h('div.row.acts', {},
        output.quality === 'final' ? null : button(t('Monter la version finale', 'Render the final cut'), { class: 'main big', id: 'final', onclick: () => startRender('final') }),
        button(t('Ouvrir le dossier', 'Open the folder'), { class: output.quality === 'final' ? 'main big' : 'big', id: 'reveal', onclick: () => studio('reveal', { project: app.project.id, job: output.job }).catch(complain) }, 'folder'),
        h('a.btn.big', { href: file('final.mp4') + '&download=1', download: app.project.id + '.mp4' }, icon('down'), h('span', {}, t('Enregistrer', 'Save'))), verdict(seen)),
      choices('tabs', t('Que faire de la vidéo', 'What to do with the video'), [['kit', t('Publier', 'Post')], ['client', 'Client']], tab, (value) => { tab = value; draw(); }),
      tab === 'client' ? client.panel(output, seen, draw) : publish.panel(output, draw)),
    h('aside.side', { 'data-scroll': 'side' },
      h('section.cover-box', { class: seen.qa && seen.qa.checks && seen.qa.checks.length ? '' : 'large' }, h('h2', {}, t('Couverture', 'Cover')), h('a', { href: file('cover.png'), target: '_blank', rel: 'noopener', 'aria-label': t('Voir la couverture', 'See the cover') }, h('span.thumb', {}, picture(file('cover.png'), t('Couverture de la vidéo', 'Cover of the video'), { key: 'cover' })))),
      checks(seen, output.job), versions(output))));
  // One main action a screen: the final cut on a draft, then whatever its panel leads to.
  const [lead, ...others] = made.querySelectorAll('.btn.main');
  if (output.quality !== 'final') others.forEach((item) => item.classList.remove('main'));
  else if (others.length) lead.classList.remove('main');
  return made;
}

function versions(output) {
  const done = finished();
  if (done.length < 2) return null;
  return h('section.versions', {}, h('h2', {}, t('Versions', 'Versions')), h('ul', {}, [...done].reverse().slice(0, 6).map((item) => h('li', {}, h('button', { type: 'button', class: item.job === output.job ? 'on' : '', 'data-key': 'j' + item.job, onclick: () => { app.jobId = item.job; draw(); } },
    h('span.mono', {}, 'v' + item.revision), h('span', {}, item.quality === 'final' ? t('finale', 'final') : t('brouillon', 'draft'), item.aside ? t(', autre accroche', ', another hook') : ''), h('span.dim', {}, new Date(item.at).toLocaleTimeString(t('fr-FR', 'en-GB'), { hour: '2-digit', minute: '2-digit' })))))));
}

const plain = (text) => (text || '').replace(/\*/g, '');
const line = (screen, label, what) => h('a', { href: `#/p/${app.project.id}/${screen}` }, h('span.dim', {}, label), h('strong', {}, what.pop ? what : h('span.clip-text', { 'data-whole': '' }, what)), icon('arrow'));

function speaker() {
  const voice = app.plan.voice || {};
  if (voice.engine === 'recorded') return t('La tienne', 'Yours');
  if (voice.engine === 'none') return t('Sans voix', 'No voice');
  return voice.name && voice.engine && voice.engine !== 'auto' ? voice.name[0].toUpperCase() + voice.name.slice(1).replace(/_/g, ' ') : t('Choisie par DemoCut', 'Chosen by DemoCut');
}

function before() {
  const { style } = app.project;
  const scenes = boardScenes();
  const total = scenes.length ? scenes[scenes.length - 1].start + scenes[scenes.length - 1].duration : 0;
  const lost = app.job && app.job.state === 'failed';
  if (!app.plan) {
    return h('div.empty', {}, h('div.say', {}, h('h1', {}, t('Bientôt ta ', 'Soon, your '), h('em', {}, t('vidéo', 'video'))),
      h('p', {}, t('Il faut d’abord une histoire : elle se monte depuis tes rushes.', 'It needs a story first: it is cut from your rushes.')),
      h('div.row', {}, h('a.btn.main.big', { href: `#/p/${app.project.id}/rushes`, 'data-key': 'torushes' }, h('span', {}, t('Aller aux rushes', 'Go to the rushes')), icon('arrow')))), gallery());
  }
  return h('div.proof', {}, h('div.sheet', { 'aria-hidden': 'true' }, scenes.slice(0, 8).map((item) => h('figure', {}, h('span.thumb', {}, item.src ? picture(item.src, '', { key: 'sheet' + item.id }) : h('span.wait')), h('figcaption.mono', {}, h('span', {}, timecode(item.start)))))),
    h('div.launch', {}, h('div.say', {}, h('h1', {}, t('On ', 'Let’s '), h('em', {}, t('monte', 'cut'))),
      h('p', {}, t(`${scenes.length} scènes, environ ${seconds(total, 0)}. Le brouillon sort plus vite, un peu moins net : assez pour juger le rythme et les textes.`, `${scenes.length} scenes, about ${seconds(total, 0)}. The draft is quicker and a little rougher, enough to judge the pace and the words.`)),
      lost && h('p.problem', { role: 'alert' }, said(app.job.error || '')),
      !app.about.motion && h('p.hint', {}, t('Sans Node, DemoCut monte avec son moteur FFmpeg : même histoire, moins de mouvement.', 'Without Node, DemoCut cuts with its FFmpeg engine: same story, less motion.')),
      h('div.row', {}, button(t('Monter un brouillon', 'Render a draft'), { class: 'main big', id: 'draft', onclick: () => startRender('draft') }),
        button(t('Version finale', 'Final cut'), { class: 'big', id: 'final', 'data-tip': '1080 × 1920', onclick: () => startRender('final') }))),
      h('nav.recap', { 'aria-label': t('Ce qui part au montage', 'What goes to the cut') },
        line('story', t('Histoire', 'Story'), plain(scenes[0] && (scenes[0].scene.headline || scenes[0].scene.title || scenes[0].scene.voice))),
        line('style', 'Style', [h('i'), lookOf(style).name]),
        line('voice', t('Voix', 'Voice'), speaker()),
        h('button', { type: 'button', id: 'for', onclick: client.pick }, h('span.dim', {}, t('Pour', 'For')), h('strong', {}, h('span.clip-text', { 'data-whole': '' }, client.nameOf())), icon('arrow')))));
}

export function view() {
  if (running()) return live();
  const output = shown();
  if (output && !(app.job && app.job.state === 'failed')) return result(output);
  return before();
}

export function enter() {
  if (app.jobId && !app.job) follow(app.jobId);
  client.ready(draw);
  if (!running() && app.job && app.job.state === 'cancelled') { app.job = null; toast(t('Rendu annulé', 'Render cancelled')); }
}
