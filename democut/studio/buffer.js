// Through the user's own Buffer account, for who has one. Nothing leaves before this opens, and
// nothing is sent before the yes that only this page gives.

import { call, studio } from './api.js';
import { app, complain, during, refresh, startRender, working } from './app.js';
import { said, t } from './i18n.js';
import { button, choices, h, icon, toast } from './ui.js';

const PLAN = 'https://buffer.com/pricing';
const LABELS = { ai: () => t('contenu généré par IA', 'AI-generated content'), brand: () => t('ta marque', 'your brand'), paid: () => t('partenariat rémunéré', 'paid partnership') };

let open = false;
let door = null;                // where the key is, once asked
let knocking = false;
let sending = '';
const asked = new Map();        // what the user chose, for each video and platform
const seen = new Map();         // what the server said of it

const when = (said) => new Date(said).toLocaleString(t('fr-FR', 'en-GB'), { weekday: 'long', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
const local = (date) => new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

/** The day planned on the calendar, or tomorrow, at half past six in the evening. */
function evening() {
  const day = app.project.planned ? new Date(app.project.planned + 'T18:30') : new Date();
  if (day.getTime() > Date.now() + 36e5 && app.project.planned) return local(day);
  const next = new Date();
  next.setDate(next.getDate() + 1);
  next.setHours(18, 30, 0, 0);
  return local(next);
}

function wishes(output, platform) {
  const key = output.job + platform.id;
  if (!asked.has(key)) asked.set(key, { mode: 'draft', at: evening(), channel: '', keep: false, again: false });
  return asked.get(key);
}

const request = (output, platform, caption, wish) => ({ project: app.project.id, job: output.job, platform: platform.id, caption, mode: wish.mode, keep_mark: wish.keep,
  ...(wish.channel ? { channel: wish.channel } : {}), ...(wish.mode === 'reminder' && wish.at ? { at: new Date(wish.at).toISOString() } : {}) });

/** What would be sent now. The last answer stays until the next one is there, but no yes is given to it. */
function read(output, platform, given, stamp, redraw) {
  const slot = output.job + platform.id;
  const key = stamp + JSON.stringify(given) + platform.steps.map((step) => Number(step.done)).join('');
  const kept = seen.get(slot);
  if (!kept || kept.key !== key) {
    seen.set(slot, { key, ready: kept && kept.ready, late: true });
    const keep = (more) => { if (seen.get(slot).key === key) seen.set(slot, { key, ...more }); };
    call('prepare_post', given).then((ready) => keep({ ready }), (error) => keep({ problem: said((error.problems || [error.message])[0]) })).then(redraw);
  }
  return seen.get(slot);
}

const outside = (address, text, more = {}) => h('a.btn', { href: address, target: '_blank', rel: 'noopener noreferrer', ...more }, h('span', {}, text), icon('arrow'));

function keyForm(redraw) {
  const take = async (job) => { try { door = await job(); seen.clear(); } catch (error) { complain(error); } redraw(); };
  if (!door.store) {
    return [h('p.hint', {}, t(`Cet ordinateur n’a pas de coffre où garder une clé. Mets-la dans la variable ${door.variable}, puis relance DemoCut.`, `This computer has no safe place to keep a key. Put it in the variable ${door.variable}, then start DemoCut again.`)),
      h('div.row', {}, outside(door.page, t('Créer une clé', 'Make a key')))];
  }
  const field = h('input', { type: 'password', id: 'buffer-key', 'data-key': 'buffer-key', 'data-live': '', autocomplete: 'off', spellcheck: 'false', required: true, minlength: '8', placeholder: t('Colle ta clé Buffer', 'Paste your Buffer key'), 'aria-label': t('Clé Buffer', 'Buffer key') });
  return [h('p.hint', {}, t(`Crée une clé dans les réglages de Buffer, avec tous les accès, et colle‑la ici. Elle va dans ${said(door.store)}, jamais dans un fichier de DemoCut.`, `Make a key in Buffer’s settings, with every access, and paste it here. It goes to your ${door.store}, never to a file of DemoCut.`)),
    h('form.row.online', { onsubmit: (event) => { event.preventDefault(); const key = field.value.trim(); field.value = ''; take(() => studio('keep_buffer_key', { key })); } }, field, button(t('Brancher', 'Connect'), { type: 'submit', id: 'buffer-connect' })),
    h('div.row', {}, outside(door.page, t('Créer une clé', 'Make a key')), h('a.dim', { href: PLAN, target: '_blank', rel: 'noopener noreferrer' }, t('Ce que Buffer offre gratuitement', 'What Buffer gives for free')))];
}

/** What stands in the way, with the way out when there is one here. */
function obstacle(item, output, wish, redraw, retry) {
  const again = async () => {
    if (!app.project.client && app.project.signing.signature === 'democut') {
      try { await call('set_signature', { project: app.project.id, signature: 'neutral' }); await refresh(); } catch (error) { complain(error); return; }
    }
    startRender(output.quality);
  };
  const ways = {
    signature: () => [button(t('Remonter sans cette carte', 'Render without this card'), { id: 'unsign', onclick: again }), button(t('La garder', 'Keep it'), { class: 'plain', id: 'keep-mark', onclick: () => { wish.keep = true; redraw(); } })],
    qa: () => button(t('Remonter', 'Render again'), { onclick: () => startRender(output.quality) }),
    key: () => button(t('Donner une clé', 'Give a key'), { onclick: () => { door = null; redraw(); } }),
    buffer: () => button(t('Réessayer', 'Try again'), { onclick: retry }, 'again'),
  };
  for (const name of ['channel', 'closed', 'phone']) ways[name] = () => [outside('https://publish.buffer.com/channels', t('Ouvrir Buffer', 'Open Buffer')), button(t('Revérifier', 'Check again'), { class: 'plain', onclick: retry })];
  return h('li', {}, h('span', {}, said(item.text)), ways[item.id] && h('div.row', {}, ways[item.id]()));
}

/** What became of the last send. */
function state(send, look) {
  const reminder = send.mode === 'reminder';
  const line = (name, title, more, ...acts) => h('div.made', {}, icon(name), h('span', {}, h('strong', {}, title), h('span.dim', {}, more)), acts);
  if (send.state === 'sent') {
    return line('check', reminder ? t('Rappel programmé dans Buffer', 'Reminder set in Buffer') : t('Brouillon posé dans Buffer', 'Draft waiting in Buffer'),
      `${send.channel} · ${reminder ? t('ton téléphone sonnera ', 'your phone will ring ') + when(send.due) : t('rien n’est publié', 'nothing is published')}`, outside(send.url, t('Ouvrir Buffer', 'Open Buffer'), { id: 'buffer-open' }));
  }
  if (send.state === 'unsure' || send.state === 'sending') {
    return line('warn', send.state === 'sending' ? t('En route vers Buffer', 'On its way to Buffer') : t('La réponse de Buffer s’est perdue', 'Buffer’s answer was lost'),
      send.state === 'sending' ? send.channel : t('Elle y est peut-être déjà : à vérifier avant de renvoyer.', 'It may be there already: check before sending again.'),
      button(t('Regarder', 'Look'), { id: 'buffer-look', onclick: look }, 'again'));
  }
  if (send.state === 'absent') return line('warn', t('Buffer n’a pas reçu cette vidéo', 'Buffer did not get this video'), t('Tu peux la renvoyer.', 'You can send it again.'));
  return send.error ? h('p.problem', { role: 'alert' }, said(send.error)) : null;
}

export function section(output, platform, caption, stamp, redraw, reread) {
  const send = platform.buffer;
  const wish = wishes(output, platform);
  const slot = output.job + platform.id;
  const title = h('h3', {}, 'Buffer');
  const post = { project: app.project.id, job: output.job, platform: platform.id };
  const go = (first) => {
    sending = slot;
    during(t('J’envoie à Buffer', 'Sending to Buffer'), async (signal) => {
      if (first) await studio('confirm_send', first);
      const { send: now } = await call('send_post', post, signal);
      if (now.state === 'sent') { wish.again = false; toast(t('C’est dans Buffer. Rien n’est publié.', 'It is in Buffer. Nothing is published.')); }
    }).then(() => { sending = ''; seen.delete(slot); reread(); });
  };
  if (app.busy && sending === slot) return h('section.buffer', {}, title, working());
  const past = send && state(send, () => go(null));
  if (send && ['unsure', 'sending'].includes(send.state)) return h('section.buffer', {}, title, past);
  if (send && send.state === 'sent' && !wish.again) {
    return h('section.buffer', {}, title, past, h('div.row', {}, button(t('L’envoyer encore', 'Send it again'), { class: 'plain', id: 'buffer-again', onclick: () => { wish.again = open = true; redraw(); } })));
  }
  if (!open) {
    return h('section.buffer', {}, title, past, h('p.hint', {}, t('Si tu utilises Buffer, DemoCut y dépose la vidéo et son texte, en brouillon ou en rappel sur ton téléphone. Jamais en ligne.', 'If you use Buffer, DemoCut puts the video and its text there, as a draft or as a reminder on your phone. Never online.')),
      h('div.row', {}, button(t('Préparer dans Buffer', 'Prepare in Buffer'), { id: 'buffer-start', onclick: () => { open = true; redraw(); } })));
  }
  const close = button(t('Fermer', 'Close'), { class: 'plain', id: 'buffer-close', onclick: () => { open = wish.again = false; redraw(); } });
  if (!door) {
    if (!knocking) {
      knocking = true;
      studio('buffer').then((found) => { door = found; }, (error) => { open = false; complain(error); }).then(() => { knocking = false; redraw(); });
    }
    return h('section.buffer', {}, title, h('span.wait', { style: { height: '96px' } }));
  }
  if (!door.key) return h('section.buffer', {}, title, past, keyForm(redraw), h('div.row', {}, close));

  const given = request(output, platform, caption, wish);
  const { ready, late, problem } = read(output, platform, given, stamp, redraw);
  const retry = () => { seen.delete(slot); redraw(); };
  const forget = async () => { try { door = await studio('forget_buffer_key'); seen.clear(); } catch (error) { complain(error); } redraw(); };
  const known = ready || { channels: [], blocked: [], labels: [], by_hand: [], ready: false };
  const channel = known.channels.find((item) => item.id === known.channel);
  const left = platform.steps.filter((step) => step.need === 'must' && known.by_hand.some((item) => item.id === step.id));
  const at = h('input', { type: 'datetime-local', id: 'buffer-at', 'data-key': 'buffer-at', value: wish.at, min: local(new Date()), 'aria-label': t('Quand sonner', 'When to ring'), onchange: () => { wish.at = at.value; redraw(); } });
  const yes = () => go({ ...given, confirmation: ready.confirmation, again: wish.again });
  return h('section.buffer', {}, title, past,
    known.channels.length > 1 && choices('channel', t('Compte', 'Account'), known.channels.map((item) => [item.id, item.name]), known.channel || '', (value) => { wish.channel = value; redraw(); }),
    choices('send', t('Comment l’envoyer', 'How to send it'), [
      ['draft', [t('Brouillon', 'Draft'), h('small', {}, t('il attend dans Buffer', 'it waits in Buffer'))], t('Brouillon', 'Draft')],
      ['reminder', [t('Rappel', 'Reminder'), h('small', {}, t('ton téléphone sonne', 'your phone rings'))], t('Rappel', 'Reminder')]], wish.mode, (value) => { wish.mode = value; redraw(); }),
    wish.mode === 'reminder' && h('label.row.at', {}, h('span', {}, t('Sonner le', 'Ring on')), at),
    problem && h('p.problem', { role: 'alert' }, problem),
    !ready && !problem && h('span.wait', { style: { height: '96px' } }),
    known.blocked.length > 0 && h('ul.obstacles', {}, known.blocked.map((item) => obstacle(item, output, wish, redraw, retry))),
    known.ready && h('div.yes', {},
      h('p', {}, t('Partent vers ', 'Going to '), h('strong', {}, channel.name), t(' : la vidéo, et le texte affiché plus haut, tel quel.', ': the video, and the text shown above, as it is.')),
      known.labels.length > 0 && h('p.dim', {}, t('Étiquettes posées par Buffer : ', 'Labels set by Buffer: ') + known.labels.map((name) => LABELS[name]()).join(', ')),
      left.length > 0 && [h('p.dim', {}, t('Restera à faire au moment de publier :', 'Left to do when you post:')), h('ul', {}, left.map((step) => h('li', {}, step.text)))],
      output.quality === 'draft' && h('p.problem', {}, t('Cette vidéo est un brouillon, pas la version finale.', 'This video is a draft render, not the final one.')),
      wish.mode === 'reminder' && h('p.dim', {}, t('Buffer ne publiera pas : il te prévient, et tu publies depuis ton téléphone.', 'Buffer will not post: it tells you, and you post from your phone.'))),
    h('div.row', {}, known.ready && button(t('Confirmer et envoyer', 'Confirm and send'), { id: 'buffer-send', disabled: Boolean(late) || ready.text !== platform.text || ready.title !== platform.title, onclick: yes }), close,
      door.key === 'store' && button(t('Oublier la clé', 'Forget the key'), { class: 'plain', id: 'buffer-forget', onclick: forget })));
}
