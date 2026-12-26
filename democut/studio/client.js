// Who the video is for: their brand on it, a page for their eyes, and what they answered.

import { call, fileUrl, studio } from './api.js';
import { app, complain, during, go, loadBoard, pickScene, refresh, startRender } from './app.js';
import { resultsChanged } from './render.js';
import { bytes, many, said, t } from './i18n.js';
import { button, copy, dialog, h, hexField, icon, iconButton, timecode, toast } from './ui.js';

let known = null;               // every client, with their logo as a picture
let habit = null;               // how a new project is signed
const pages = new Map();        // the review page of each render, once made

async function load() {
  [{ clients: known }, habit] = await Promise.all([studio('clients'), studio('signing')]);
  return known;
}
export const current = () => (known || []).find((item) => item.id === app.project.client) || null;
/** Asks for the clients once, then draws again. */
export function ready(redraw) {
  if (!known && (app.project.client || app.project.signing.signature === 'brand')) load().then(redraw, complain);
}
/** The user's own brand, which signs their videos like a client's signs theirs. */
const mine = () => (known || []).find((item) => item.mine) || null;
export const nameOf = () => { const client = current(); return client ? client.name : app.project.client || t('Toi', 'You'); };

/** A white logo is shown on ink, any other on paper: the same choice as the end card's. */
function sight(event) {
  const image = event.target;
  const [w, h] = [48, Math.max(1, Math.round(48 * image.naturalHeight / (image.naturalWidth || 1)))];
  const canvas = document.createElement('canvas');
  Object.assign(canvas, { width: w, height: h });
  const brush = canvas.getContext('2d');
  brush.drawImage(image, 0, 0, w, h);
  const { data } = brush.getImageData(0, 0, w, h);
  let [sum, seen] = [0, 0];
  for (let at = 0; at < data.length; at += 4) {
    sum += (0.2126 * data[at] + 0.7152 * data[at + 1] + 0.0722 * data[at + 2]) * data[at + 3];
    seen += data[at + 3];
  }
  if (image.parentNode) image.parentNode.classList.toggle('night', seen > 0 && sum / seen > 170);
}
const seenLogo = (src, alt) => h('img', { onload: sight, src, alt });

const badge = (client, letters = 'DC') => h('span.brand', { style: client && client.accent ? { '--own': client.accent } : {} }, client && client.logo
  ? seenLogo(client.logo, '') : h('span.mono', { 'aria-hidden': 'true' }, client ? client.name.slice(0, 2).toUpperCase() : letters));

async function choose(id) {
  try {
    const done = await call('set_client', { project: app.project.id, client: id });
    done.notes.forEach((note) => toast(said(note)));
    resultsChanged();
    await refresh();
    loadBoard();
  } catch (error) { complain(error); }
}

/** The user's own video: whose mark ends it, and whether the texts name DemoCut. */
async function sign(given) {
  try {
    if (app.project.client && given.signature) await call('set_client', { project: app.project.id, client: null });
    const done = await call('set_signature', { project: app.project.id, ...given });
    done.notes.forEach((note) => toast(said(note)));
    resultsChanged();
    await refresh();
    loadBoard();
  } catch (error) { complain(error); }
}

const read = (file) => new Promise((done, failed) => {
  const reader = new FileReader();
  reader.onload = () => done(reader.result);
  reader.onerror = () => failed(reader.error);
  reader.readAsDataURL(file);
});

/** The dialog: pick a client, or write one down. */
export async function pick(edit = false) {
  try { await load(); } catch (error) { complain(error); return; }
  const inside = h('div.sheet-box.clients');
  const box = dialog(t('Pour qui est cette vidéo', 'Who this video is for'), inside);

  function list() {
    const { signature, credit, link } = app.project.signing;
    const own = mine();
    const row = (on, pressed, sign, name, about, more) => h('li', { class: on ? 'on' : '' },
      h('button.who', { type: 'button', 'aria-pressed': String(on), ...pressed }, sign, h('span', {}, h('strong', {}, name), h('span.dim', {}, about))), more);
    const edit = (client) => button(t('Modifier', 'Edit'), { class: 'low plain', 'aria-label': t('Modifier ', 'Edit ') + client.name, onclick: () => form(client) });
    const signed = (id, ...rest) => row(!app.project.client && signature === id, { id: 'sign-' + id, onclick: async () => { await sign({ signature: id }); list(); } }, ...rest);
    const others = known.filter((client) => !client.mine);
    const usual = habit.signature === signature && habit.credit === credit && habit.link === link;
    const thank = h('input', { type: 'checkbox', id: 'credit', checked: credit, onchange: async () => { await sign({ credit: thank.checked }); list(); } });
    const usualLink = t('Lien en bio', 'Link in bio');
    const linked = h('input', { type: 'checkbox', id: 'linked', checked: link !== '', onchange: async () => { await sign({ link: linked.checked ? null : '' }); list(); } });
    const address = h('input', { type: 'text', id: 'end-link', value: link || '', placeholder: usualLink, maxlength: '32', autocomplete: 'off', spellcheck: 'false', 'aria-label': t('Lien affiché à la fin', 'Link shown at the end'),
      onchange: async () => { await sign({ link: address.value.trim() || null }); list(); } });
    const always = h('input', { type: 'checkbox', id: 'habit', checked: usual, disabled: usual, onchange: async () => {
      try { habit = await call('set_signature', { signature, credit, link }); toast(t('Noté pour tes prochaines vidéos', 'Noted for your next videos')); } catch (error) { complain(error); }
      list();
    } });
    inside.replaceChildren(h('h2', {}, t('Pour ', 'For '), h('em', {}, t('qui', 'whom')), ' ?'),
      h('h3', {}, t('Pour toi', 'For you')),
      h('ul.whos', {},
        signed('democut', badge(null), 'DemoCut', t('La vidéo finit sur sa signature', 'The video ends on its signature')),
        signed('neutral', badge(null, '—'), t('Sans marque', 'No mark'), t('Ton appel à l’action, et rien d’autre', 'Your call to action, and nothing else')),
        own ? signed('brand', badge(own), own.name, own.link || t('Ta marque', 'Your brand'), edit(own))
          : row(false, { id: 'my-brand', onclick: () => form(null, true) }, badge(null, '+'), t('Ta marque', 'Your brand'), t('Ton nom, ton logo, ta couleur et ton lien', 'Your name, logo, colour and link'))),
      app.project.client ? '' : h('div.signing', {},
        // A brand brings its own link.
        signature !== 'brand' && h('div.row', {}, h('label.check', {}, linked, h('span', {}, t('Afficher un lien à la fin', 'Show a link at the end'))), link !== '' && address),
        h('label.check', {}, thank, h('span', {}, t('Citer DemoCut dans le texte du post', 'Name DemoCut in the post text'))),
        h('label.check', {}, always, h('span', {}, t('Signer ainsi mes prochaines vidéos', 'Sign my next videos this way')))),
      h('h3', {}, t('Pour un client', 'For a client')),
      others.length ? h('ul.whos', {}, others.map((client) => row(client.id === app.project.client, { onclick: async () => { box.close(); await choose(client.id); } }, badge(client), client.name, client.link || t('Lien en bio', 'Link in bio'), edit(client))))
        : h('p.hint', {}, t('Sa marque ferme la vidéo, et la page de relecture porte son nom.', 'Their brand closes the video, and the review page carries their name.')),
      h('div.row', {}, button(t('Nouveau client', 'New client'), { id: 'new-client', onclick: () => form(null) }, 'plus'), button(t('Fermer', 'Close'), { class: 'plain', onclick: () => box.close() })));
  }

  function form(client, self = Boolean(client && client.mine)) {
    const given = { logo: undefined, accent: client ? client.accent : null };
    const field = (label, value, more = {}) => {
      const input = h('input', { type: 'text', value: value || '', autocomplete: 'off', ...more });
      return [h('label.field', {}, h('span', {}, label), input), input];
    };
    const [nameRow, name] = field(t('Nom', 'Name'), client && client.name, { maxlength: '40', id: 'client-name' });
    const [linkRow, link] = field(t('Lien affiché à la fin', 'Link shown at the end'), client && client.link, { maxlength: '32', placeholder: 'acme.com', spellcheck: 'false', id: 'client-link' });
    const [paperRow, paper] = field(t('Accord écrit', 'Written agreement'), client && client.agreement, { maxlength: '400', placeholder: t('E-mail du 12 mai 2026', 'Email of 12 May 2026'), id: 'client-agreement' });
    const shown = h('span.brand.wide');
    const paint = () => shown.replaceChildren(given.logo || (client && client.logo && given.logo !== null)
      ? seenLogo(given.logo || client.logo, t('Logo choisi', 'Chosen logo')) : h('span.dim', {}, t('Aucun logo', 'No logo')));
    const file = h('input', { type: 'file', hidden: true, id: 'client-logo', accept: 'image/png,image/jpeg,image/webp',
      onchange: async () => { if (file.files[0]) { try { given.logo = await read(file.files[0]); paint(); } catch (error) { complain(error); } } } });
    const colour = h('input', { type: 'color', value: given.accent || '#F05133', 'aria-label': t('Couleur de la marque', 'Colour of the brand'), oninput: () => { given.accent = colour.value; written.value = colour.value.toUpperCase(); own.checked = true; } });
    const written = hexField(t('Couleur de la marque, en hexadécimal', 'Colour of the brand, in hexadecimal'), colour.value, (value) => { given.accent = value; colour.value = value.toLowerCase(); own.checked = true; });
    const own = h('input', { type: 'checkbox', checked: Boolean(given.accent), onchange: () => { given.accent = own.checked ? colour.value : null; } });
    const problem = h('p.problem', { role: 'alert', hidden: true });
    const save = async (event) => {
      event.preventDefault();
      try {
        const done = await studio('save_client', { ...(client ? { client: client.id } : {}), name: name.value.trim(), link: link.value.trim() || null,
          accent: given.accent, ...(self ? { mine: true } : { agreement: paper.value.trim() }), ...(given.logo === undefined ? {} : { logo: given.logo }) });
        await load();
        if (client) { resultsChanged(); await refresh(); loadBoard(); list(); }
        else if (self) { await sign({ signature: 'brand' }); list(); } else { box.close(); await choose(done.client.id); }
      } catch (error) { problem.hidden = false; problem.textContent = said(error.problems ? error.problems[0] : error.message); }
    };
    paint();
    inside.replaceChildren(h('h2', {}, client ? client.name : self ? [t('Ta ', 'Your '), h('em', {}, t('marque', 'brand'))] : [t('Nouveau ', 'New '), h('em', {}, 'client')]),
      h('form.fields', { onsubmit: save }, nameRow,
        h('div.field', {}, h('span', {}, 'Logo'), h('div.row', {}, shown, button(t('Choisir', 'Choose'), { onclick: () => file.click() }), iconButton('close', t('Retirer le logo', 'Remove the logo'), { onclick: () => { given.logo = null; paint(); } }), file)),
        h('div.field', {}, h('span', {}, t('Couleur', 'Colour')), h('div.row', {}, colour, written, h('label.check', {}, own, self ? t('Utiliser cette couleur dans mes vidéos', 'Use this colour in my videos') : t('Utiliser cette couleur dans ses vidéos', 'Use this colour in their videos')))),
        linkRow, !self && paperRow,
        !self && h('p.hint', {}, t('Garde l’accord du client pour son logo, son nom et ses images. DemoCut note sa date, il ne le vérifie pas.', 'Keep the client’s agreement for the logo, the name and the pictures. DemoCut notes its date, it does not check it.')),
        problem,
        h('div.row', {}, button(t('Enregistrer', 'Save'), { type: 'submit', class: 'main', id: 'client-save' }), button(t('Retour', 'Back'), { onclick: list }),
          client && h('button.btn.plain.end', { type: 'button', onclick: async () => {
            try { await call('remove_client', { client: client.id }); await load(); list(); } catch (error) { problem.hidden = false; problem.textContent = said(error.message); }
          } }, t('Supprimer', 'Delete')))));
    name.focus();
  }
  if (edit === true && current()) form(current());
  else list();
}

const decided = (review) => h('span.stamp', { class: review.decision === 'approved' ? 'yes' : 'no' }, review.decision === 'approved' ? t('Validée', 'Approved') : t('À corriger', 'To change'));

function letter(version) {
  const { name } = app.project;
  return t(`Bonjour,\n\nVoici la version ${version} de la vidéo « ${name} ».\nOuvrez le fichier joint dans votre navigateur : la vidéo se lit dedans, vous pouvez noter vos remarques au bon moment, puis valider ou demander des changements.\nQuand c’est fait, copiez vos retours et répondez-moi avec.\n\nMerci !`,
    `Hello,\n\nHere is version ${version} of the video “${name}”.\nOpen the attached file in your browser: the video plays in it, you can write notes at the right moment, then approve it or ask for changes.\nOnce done, copy your feedback and send it back to me.\n\nThank you!`);
}

/** What the page of a finished render says of the client. */
export function panel(output, seen, redraw) {
  ready(redraw);
  const client = current();
  const page = pages.get(output.job);
  const stale = seen.resign;
  const { signature } = app.project.signing;
  const own = signature === 'brand' ? mine() : null;
  const reviews = (app.project.reviews || []).filter((item) => item.job === output.job);
  const notes = app.project.comments.filter((item) => item.job === output.job);
  const field = h('textarea', { 'data-key': 'answer', 'data-live': '', id: 'answer', rows: 5, 'aria-label': t('Réponse du client', 'The client’s answer'),
    placeholder: t('Colle ici ses retours, ou un message comme « 0:07 le logo est trop petit »', 'Paste their feedback here, or a message like “0:07 the logo is too small”') });
  const bring = async () => {
    const text = field.value.trim();
    if (!text) { field.focus(); return; }
    try {
      const answered = await call('import_feedback', { project: app.project.id, job: output.job, text });
      field.value = '';
      answered.notes.forEach((note) => toast(said(note)));
      await refresh();
      if (answered.decision === 'approved') toast(answered.by ? t('Validée par ', 'Approved by ') + answered.by : t('Validée', 'Approved'));
      else toast(answered.added.length ? many(answered.added.length, 'remarque ajoutée', 'note added', 'remarques ajoutées', 'notes added') : t('Rien de nouveau dans ce message', 'Nothing new in this message'));
    } catch (error) { complain(error); }
  };
  const make = () => during(t('Je prépare la page', 'Making the page'), async (signal) => {
    pages.set(output.job, await call('review_page', { project: app.project.id, job: output.job }, signal));
  });
  return [
    h('div.for', {}, badge(client || own, signature === 'neutral' ? '—' : 'DC'), h('span', {}, h('strong', {}, app.project.client ? nameOf() : t('Pour toi', 'For you')),
      h('span.dim', {}, app.project.client ? t('Son logo et son lien ferment la vidéo', 'Their logo and link close the video')
        : signature === 'neutral' ? t('La vidéo finit sans aucune marque', 'The video ends with no mark at all')
          : signature === 'brand' ? t('Ta marque ferme la vidéo', 'Your brand closes the video') : t('La vidéo finit sur la signature de DemoCut', 'The video ends on DemoCut’s signature'))),
    button(t('Changer', 'Change'), { id: 'pick-client', onclick: pick })),
    client && !client.agreement && h('p.stale', {}, t('Aucun accord écrit noté pour ce client.', 'No written agreement is noted for this client.'), button(t('Le noter', 'Note it'), { id: 'agree', onclick: () => pick(true) })),
    stale && h('p.stale', {}, seen.signature ? t(`Cette vidéo est signée ${seen.signature}.`, `This video is signed ${seen.signature}.`) : t('Cette vidéo ne porte aucune marque.', 'This video carries no mark.'), button(t('Remonter', 'Render again'), { id: 'resign', onclick: () => startRender(output.quality) })),
    h('h2', {}, t('Page de relecture', 'Review page')),
    h('p.hint', {}, t('Un seul fichier, à joindre à ton e-mail. Le client regarde la vidéo dans son navigateur, sans compte, note ses remarques et valide. C’est toi qui l’envoies.', 'One file to attach to your email. The client watches the video in a browser, with no account, writes notes and approves. You send it yourself.')),
    page ? [h('div.made', {}, icon('check'), h('span', {}, h('strong', {}, page.file.split('/').pop()), h('span.dim', {}, `${t('version', 'version')} ${page.version} · ${bytes(page.bytes)}`)),
      h('a.btn.main', { id: 'page-save', href: fileUrl(app.project.id, page.file, output.job) + '&download=1', download: page.file.split('/').pop(), 'aria-label': t('Enregistrer la page de relecture', 'Save the review page') }, icon('down'), h('span', {}, t('Enregistrer', 'Save'))),
      button(t('Ouvrir le dossier', 'Open the folder'), { 'aria-label': t('Ouvrir le dossier de la page de relecture', 'Open the folder of the review page'), onclick: () => studio('reveal', { project: app.project.id, job: output.job }).catch(complain) }, 'folder')),
    page.notes.map((note) => h('p.problem', {}, said(note))),
    h('div.copyable', {}, h('p', {}, letter(page.version)), button(t('Copier', 'Copy'), { 'aria-label': t('Copier le message au client', 'Copy the message to the client'), onclick: () => copy(letter(page.version)) }, 'copy'))]
      : h('div.row', {}, app.busy ? h('span.working', {}, app.busy.label) : button(t('Créer la page', 'Make the page'), { id: 'make-page', class: app.project.client && !stale ? 'main' : '', onclick: make }, 'film')),
    h('h2', {}, t('Ses retours', 'Their feedback')),
    reviews.length ? h('ul.reviews', {}, reviews.map((item) => h('li', {}, decided(item), h('strong', {}, item.by || t('Sans nom', 'No name')), h('span.dim', {}, new Date(item.at).toLocaleString(t('fr-FR', 'en-GB'), { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }))))) : null,
    notes.length ? h('ul.heard', {}, notes.map((item) => h('li', { class: item.status }, h('span.mono', {}, item.moment === undefined ? t('Général', 'General') : timecode(item.moment)), h('span', {}, item.text),
      item.scene && app.plan.scenes.some((scene) => scene.id === item.scene) && button(t('Voir la scène', 'See the scene'), { class: 'low', 'data-key': 'seen' + item.id, onclick: () => { go('story'); setTimeout(() => pickScene(item.scene, true), 60); } })))) : null,
    h('div.paste', {}, field, h('div.row', {}, button(t('Ajouter ses retours', 'Add their feedback'), { id: 'bring', onclick: bring }, 'plus'))),
  ];
}
