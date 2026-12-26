// The same video with each of its openings, side by side: watch, then keep one.

import { call, fileUrl, studio } from './api.js';
import { app, complain, loadOutputs } from './app.js';
import { many, said, seconds, t } from './i18n.js';
import { button, dialog, h, iconButton, picture, player, toast } from './ui.js';

const MOVING = ['queued', 'running'];
const plain = (text) => (text || '').replace(/\*/g, '');

/** `scenes`: the opening on air, then the others, each with the picture of its board. */
export function compare(scenes, pick) {
  const id = app.project.id;
  const row = h('div.versions-row', { style: { '--n': scenes.length } });
  const foot = h('div.versions-foot');
  let films = new Map();
  let shown = '';
  let clock = 0;
  let closed = false;

  const film = (hook) => films.get(hook);
  const missing = () => scenes.filter(({ scene }) => !film(scene.id));
  const start = async (press) => {
    press.disabled = true;
    try {
      await call('render_hooks', { project: id, hooks: missing().map(({ scene }) => scene.id), quality: 'draft' });
    } catch (error) { complain(error); }
    look();
  };
  const screen = (scene, src) => {
    const work = film(scene.id);
    if (work && work.state === 'done') {
      const node = player(fileUrl(id, `${work.folder}/final.mp4`, work.job), src || fileUrl(id, `${work.folder}/cover.png`, work.job));
      // One voice at a time.
      node.querySelector('video').addEventListener('play', (event) => row.querySelectorAll('video').forEach((other) => other !== event.target && other.pause()));
      return node;
    }
    return h('div.player', {}, h('div.phone', {}, src ? picture(src, '', { key: 'version' }) : h('span.wait', { 'aria-hidden': 'true' })),
      h('div.controls', {}, work ? h('div.progress', { role: 'progressbar', 'aria-label': t('Avancement', 'Progress'), 'aria-valuemin': '0', 'aria-valuemax': '100', 'data-job': work.job }, h('i'))
        : h('span.dim', {}, t('Pas encore montée', 'Not rendered yet'))));
  };
  const column = ({ scene, src }, at) => {
    const work = film(scene.id);
    return h('section.version', { 'data-version': scene.id }, screen(scene, src),
      h('div.version-say', {}, h('strong', {}, plain(scene.headline || scene.title || scene.voice)), h('span.dim', {}, scene.voice || ''),
        work && work.duration ? h('span.mono.dim', {}, seconds(work.duration)) : null),
      at === 0 ? h('b.mono.on-air', {}, t('À l’antenne', 'On air'))
        : button(t('Garder celle-ci', 'Keep this one'), { 'aria-label': t('Garder celle-ci : ', 'Keep this one: ') + plain(scene.headline || scene.title || scene.voice), 'data-keep': scene.id, onclick: () => { box.close(); pick(scene.id, work && work.state === 'done' ? work.job : null); } }));
  };
  const paint = () => {
    // The players stay while a version is drawn: only a change of state redraws the row.
    const now = JSON.stringify(scenes.map(({ scene }) => film(scene.id) && [film(scene.id).job, MOVING.includes(film(scene.id).state)]));
    if (now !== shown) {
      shown = now;
      row.replaceChildren(...scenes.map(column));
      const left = missing().length;
      const press = left ? button(t('Monter ', 'Render ') + many(left, 'version', 'version'), { class: 'main big', id: 'render-hooks', onclick: () => start(press) }) : null;
      foot.replaceChildren(...[press, h('p.hint', {}, left
        ? t('En brouillon. La suite de la vidéo n’est dessinée qu’une fois, seul le début change.', 'As drafts. The rest of the video is drawn once, only the start changes.')
        : t('Publie une seule version par compte : trois fois la même vidéo sur TikTok, c’est du contenu répété. Les Trial Reels d’Instagram sont faits pour ce test. Avec quelques centaines de vues, un écart peut être du hasard.', 'Post one version per account: the same video three times on TikTok is repeated content. Instagram’s Trial Reels are made for this test. With a few hundred views, a difference can be chance.'))].filter(Boolean));
    }
    for (const work of films.values()) {
      const bar = row.querySelector(`[data-job="${CSS.escape(work.job)}"]`);
      if (!bar) continue;
      bar.setAttribute('aria-valuenow', String(Math.round(work.progress * 100)));
      bar.firstChild.style.setProperty('--p', work.progress);
      bar.title = said(work.message);
    }
  };
  async function look() {
    clearTimeout(clock);
    try {
      const found = (await studio('versions', { project: id })).versions;
      const lost = [...films.values()].some((work) => MOVING.includes(work.state) && !found.some((item) => item.job === work.job));
      films = new Map(found.map((work) => [work.opens, work]));
      if (lost) toast(t('Une version n’a pas pu être montée', 'A version could not be rendered'), 'bad');
    } catch (error) { complain(error); return; }
    if (closed) return;
    paint();
    if ([...films.values()].some((work) => MOVING.includes(work.state))) clock = setTimeout(look, 700);
  }

  const box = dialog(t('Comparer les accroches', 'Compare the hooks'), h('div.versions-box', {},
    h('header', {}, h('h2', {}, t('Même vidéo, ', 'Same video, '), h('em', {}, t('autre début', 'another start'))),
      iconButton('close', t('Fermer', 'Close'), { onclick: () => box.close() })), row, foot));
  box.classList.add('wide');
  box.addEventListener('close', () => { closed = true; clearTimeout(clock); loadOutputs().catch(complain); });
  look();
}
