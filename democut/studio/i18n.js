// Two languages, written side by side where they are used: t('Rendu', 'Render').

let lang = localStorage.getItem('democut.lang') || 'fr';

export const language = () => lang;
// French holds its double punctuation to the word before it, at the end of a line too.
const held = (text) => (typeof text === 'string' ? text.replace(/« /g, '«\u00a0').replace(/ ([»:!?;])/g, '\u00a0$1') : text);
export const t = (fr, en) => (lang === 'fr' ? held(fr) : en);
export function setLanguage(next) {
  lang = next;
  localStorage.setItem('democut.lang', next);
  document.documentElement.lang = next;
}
document.documentElement.lang = lang;

export const number = (value, digits = 0) => value.toLocaleString(lang === 'fr' ? 'fr-FR' : 'en-GB', {
  minimumFractionDigits: digits, maximumFractionDigits: digits,
});
/** A language of the videos, whatever the one of the screens. */
export const TONGUES = { fr: ['français', 'French'], en: ['anglais', 'English'], nl: ['néerlandais', 'Dutch'], de: ['allemand', 'German'], es: ['espagnol', 'Spanish'], it: ['italien', 'Italian'] };
export const tongue = (code) => t(...(TONGUES[(code || '').slice(0, 2)] || [code || '', code || '']));
export const seconds = (value, digits = 1) => number(value, digits) + ' s';
export const bytes = (value) => (value >= 1e6 ? number(value / 1e6, 1) + t(' Mo', ' MB')
  : Math.max(1, Math.round(value / 1000)) + t(' Ko', ' kB'));
export const many = (count, fr, en, frMany = fr + 's', enMany = en + 's') => (
  number(count) + ' ' + t(count > 1 ? frMany : fr, count === 1 ? en : enMany));

// What the engine says while it works, and what its checks are called.
const SAID = [
  [/^waiting for its turn/, 'en attente'],
  [/^gathering the pictures/, 'je rassemble les images'],
  [/^looking for the pictures/, 'je cherche les images du plan'],
  [/^voice, layout and sound/, 'voix, mise en page et son'],
  [/^voice/, 'la voix'],
  [/^laying the scenes out/, 'mise en page des scènes'],
  [/^preparing the renderer/, 'je prépare le moteur de rendu'],
  [/^scenes(?!\/)/, 'les scènes'],
  [/^imported plan$/, 'Plan importé'],
  [/^frame (\d+) of (\d+)/, 'image $1 sur $2'],
  [/^drawing frames/, 'dessin des images'],
  [/^drawing/, 'dessin des scènes'],
  [/^assembling/, 'assemblage'],
  [/^encoding/, 'encodage'],
  [/^cover/, 'couverture, planche et post'],
  [/^checking/, 'contrôle qualité'],
  [/^done/, 'terminé'],
  [/^cancelled/, 'annulé'],
  [/^failed/, 'échec'],
  [/^offline$/, 'DemoCut ne répond plus. Relance python -m democut studio.'],
  [/^waiting for (.+)$/, '$1 réfléchit'],
  [/^it lasts (\d+) seconds, under.*/, 'La vidéo dure $1 s, c’est trop court : ajoute un rush, '
    + 'une capture ou un README, ou écris une scène de plus.'],
  [/^it lasts (\d+) seconds, over the (\d+).*/, 'La vidéo dure $1 s, une version longue s’arrête à $2 : retire une scène.'],
  [/^there is no plan yet/, 'il n’y a pas encore de plan'],
  [/^a long version needs (\d+) real proofs, there are (\d+) here.*/, 'Une version longue demande $1 vraies preuves, il y en a $2 ici : '
    + 'ajoute un enregistrement ou des captures d’autres moments. Étirée, elle marcherait moins bien que la courte.'],
  [/^there are about (\d+) seconds to show.*/, 'Il y a environ $1 s à montrer sans se répéter, et une version longue en dure 60 au moins : '
    + 'ajoute un enregistrement ou des captures.'],
  [/^the long version is there already: (\S+)\. .*/, 'La version longue existe déjà : $1'],
  [/^this project is a long version already.*/, 'C’est déjà la version longue.'],
  [/^no line of the documents tells the problem.*/, 'Tes documents ne disent pas quel problème le produit règle : dis-le dans les premières scènes.'],
  [/^no line of the documents tells what this does not do.*/, 'Tes documents ne disent pas ce que le produit ne fait pas. Une scène qui le dit rend le reste crédible.'],
  [/^this video is already in (\w+)/, 'Cette vidéo est déjà dans cette langue.'],
  [/^these words are in (\w+), not in (\w+)/, 'Cette réponse n’est pas dans la langue demandée.'],
  [/^(\S+): the translation is missing/, 'Il manque la traduction de $1'],
  [/^(\S+): no such line in this video/, '$1 n’existe pas dans cette vidéo'],
  [/^(\S+): the numbers must stay the same: (.+) became (.+)/, 'Un nombre a changé dans $1 : $2 est devenu $3'],
  [/^expected an object: each key.*/, 'Je ne trouve pas de traduction dans cette réponse. Colle-la entière.'],
  [/^the documents are in (\w+) and the video in (\w+).*/, 'Tes documents et la vidéo n’ont pas la même langue ($1, $2) : '
    + 'seules la première et la dernière scène parlent. Ton IA peut écrire la suite, toi aussi.'],
  [/^not in the draft, for lack of time: (.+)/, 'Pas de place cette fois pour : $1'],
  [/^(.+) is not used yet: finding each line.*/, '$1 attend : sans whisper, DemoCut ne sait pas où commence chaque phrase. '
    + 'Installe-le (python -m democut voices install whisper) ou écris les mots exacts de chaque scène.'],
  [/^(.+) could not be transcribed.*/, 'Je n’ai pas pu transcrire $1'],
  [/^no speech was heard in (.+)/, 'Je n’entends personne parler dans $1'],
  [/^nothing can be shown yet.*/, 'Rien à montrer pour l’instant : ajoute un rush, une capture ou un README qui raconte quelque chose.'],
  [/^input (\S+) is used by the current plan \((.+)\).*/, '$1 sert dans le montage ($2). Retire d’abord ces scènes.'],
  [/^(.+): no such file/, 'Je ne trouve pas $1'],
  [/^(.+): give the full path.*/, '$1 : donne le chemin complet'],
  [/^(.+): DemoCut does not read keys.*/, '$1 : DemoCut ne lit ni clés, ni mots de passe, ni fichiers .env'],
  [/^(.+): its (?:size|duration) cannot be read.*/, '$1 est abîmé, je ne peux pas le lire'],
  [/^(.+): (.+) is over the (.+) limit.*/, '$1 est trop lourd : $2 pour $3 au plus'],
  [/^(.+): no README, no package file.*/, '$1 : ni README, ni fichier de projet, ni image dans ce dossier'],
  [/^this is a whole disk or home folder.*/, 'C’est tout un disque : donne le dossier du projet'],
  [/^a project holds (\d+) (?:inputs|comments) at most/, 'Un projet s’arrête à $1'],
  [/^there is no plan in this answer.*/, 'Il n’y a pas de plan dans cette réponse : aucune liste de scènes'],
  [/^the answer holds no JSON object/, 'Je ne trouve pas de plan dans cette réponse. Colle-la entière.'],
  [/^the answer is not valid JSON.*/, 'La réponse est coupée ou abîmée. Colle-la entière.'],
  [/^(Claude Code|Codex) did not answer in (\d+) minutes/, '$1 n’a pas répondu en $2 minutes'],
  [/^(Claude Code|Codex) gave no answer[^:]*: (.*)/, '$1 n’a rien répondu : $2'],
  [/^(Claude Code|Codex) is not installed.*/, '$1 n’est pas installé ici'],
  [/^interrupted: render again/, 'Le rendu a été interrompu. Relance-le.'],
  [/^accent (#\w+) -> (#\w+) as \w+, to stay legible.*/, '$1 devient $2 pour rester lisible'],
  [/^the project is being changed by someone else.*/, 'Quelqu’un d’autre modifie ce projet. Réessaie.'],
  [/^no written agreement is noted for this client.*/, 'Aucun accord écrit noté pour ce client : demande-le avant de publier'],
  [/^this render still ends on DemoCut's mark.*/, 'Cette vidéo finit encore sur la signature de DemoCut : remonte-la avant de l’envoyer.'],
  [/^the name, the script or the post text says DemoCut.*/, 'Le nom, le script ou le texte du post cite DemoCut : corrige-les si le client ne doit pas le lire.'],
  [/^the page weighs (\d+) MB.*/, 'La page pèse $1 Mo : passe par un service de transfert, beaucoup de messageries la refuseront.'],
  [/^logo: SVG is not read here.*/, 'Le SVG n’est pas lu ici : exporte le logo en PNG à fond transparent, 800 pixels de large ou plus.'],
  [/^logo: expected a PNG, JPG or WebP.*/, 'Le logo doit être une image PNG, JPG ou WebP.'],
  [/^logo: the file is too large.*/, 'Ce logo est trop lourd.'],
  [/^there is already a client "?'?([\w-]+).*/, 'Il y a déjà un client « $1 ».'],
  [/^name: expected 1 to (\d+) characters.*/, 'Donne un nom, $1 caractères au plus.'],
  [/^client (\S+) is used by (.+): set_client.*/, 'Ce client sert encore dans : $2. Change-le d’abord dans ces projets.'],
  [/^there is no brand of your own yet.*/, 'Tu n’as pas encore de marque : donne-lui un nom et un logo.'],
  [/^the user's own brand is there already.*/, 'Tu as déjà une marque : modifie-la.'],
  [/^your brand (\S+) signs (.+): set_signature.*/, 'Ta marque signe encore : $2. Choisis d’abord une autre signature.'],
  [/^this render does not end on the client's brand.*/, 'Cette vidéo ne finit pas encore sur la marque du client : remonte-la avant de l’envoyer.'],
  [/^this video is for client (\S+): it ends.*/, 'Cette vidéo est pour un client : elle finit sur sa marque.'],
  [/^no decision is written in it.*/, 'Aucune décision écrite : compté comme « à corriger ».'],
  [/^approved, with notes.*/, 'Validée, avec des remarques : lis-les avant de livrer.'],
  [/^(.+): the text has (\d+) characters, the platform takes (\d+)$/, '$1 : le texte fait $2 caractères, la plateforme en accepte $3.'],
  [/^url: expected an address of (.+), starting.*/, 'Donne une adresse de $1, qui commence par https://'],
  [/^the radar could not look: GitHub's hourly limit.*/, 'GitHub limite le nombre de questions par heure. Réessaie dans une heure.'],
  [/^the radar could not look: DEMOCUT_OFFLINE.*/, 'DemoCut est réglé pour ne rien lire en ligne (DEMOCUT_OFFLINE).'],
  [/^the radar could not look: .*/, 'GitHub ne répond pas. Vérifie ta connexion et réessaie.'],
  [/^.*\. This is the list of (\S+)$/, 'GitHub ne répond pas pour l’instant : voici la liste du $1.'],
  [/^some numbers are missing: .*/, 'Il manque des chiffres : un service n’a pas répondu, ou la limite horaire de GitHub est atteinte.'],
  [/^there is already a series '([\w-]+)'.*/, 'Il y a déjà une série « $1 ». Ajoute-lui des épisodes, ou prends un autre nom.'],
  [/^episode: (\S+) is already episode (\d+)/, 'L’épisode $2 existe déjà : $1'],
  [/^the queue holds (\d+) renders at most/, 'La file s’arrête à $1 rendus'],
  [/^(\S+) has no plan yet: left out/, '$1 n’a pas encore d’histoire : laissé de côté'],
  [/^(\S+) is posted already: left out/, '$1 est déjà posté : laissé de côté'],
  [/^(\S+) has a final of this plan already: left out/, '$1 est déjà monté : laissé de côté'],
  [/^(\S+) was cut short: started again/, '$1 avait été interrompu : je le reprends'],
  [/^this series has no voice of its own yet.*/, 'Pas encore de voix commune : chaque épisode prend la voix automatique, ou celle de son plan.'],
  [/^(\S+) is archived: .*/, '$1 est archivé : son auteur ne s’en occupe plus.'],
  [/^(\S+) is a copy of another repository: .*/, '$1 est la copie d’un autre dépôt : montre l’original, ou dis ce que celui-ci change.'],
  [/^(\S+) is a copy of (\S+): .*/, '$1 est une copie de $2 : montre l’original, ou dis ce que celle-ci change.'],
  [/^(\S+) has a licence of its own: .*/, '$1 a une licence maison : lis-la avant de le montrer.'],
  [/^(\S+) has no licence: .*/, '$1 n’a pas de licence : demande à son auteur avant de montrer son travail.'],
  [/^(\S+) has no README that could be read/, '$1 : aucun README lisible.'],
  [/^nothing of (\S+) can be shown yet: .*/, 'Rien de $1 ne se voit encore : installe-le et filme-le.'],
  [/^the pictures of its README were left there: .*/, 'Les images de son README sont restées là-bas : sa licence ne le permet pas simplement. Filme-le toi-même, ou demande à l’auteur.'],
  [/^GitHub did not give the licence.*/, 'GitHub n’a donné ni la licence, ni la version, ni les étoiles (limite horaire ou réseau) : vérifie la licence avant de montrer une image de ce dépôt.'],
  [/^(\S+): there is no public repository there/, '$1 : aucun dépôt public à cette adresse.'],
  [/^(\S+): no picture of the site: no browser.*/, '$1 : pas de photo du site, aucun navigateur trouvé (Chrome, Edge, Chromium).'],
  [/^(\S+): no picture of the site: the page stays empty/, '$1 : pas de photo du site, la page reste vide.'],
  [/^(\S+): no picture of the site: .*/, '$1 : pas de photo du site, la page ne s’est pas chargée.'],
  [/^(?:\S+: )?(\S+) answered HTTP (\d+)/, '$1 a refusé la lecture (HTTP $2).'],
  [/^(?:\S+: )?refused: this address leads to a private network/, 'Refusé : cette adresse mène à un réseau privé.'],
  [/^(\S+): the page holds almost no text.*/, '$1 : presque aucun texte à lire sur la page.'],
  [/^pocket: its model is not on this machine yet: (.*)/, 'La voix de cette langue n’est pas encore sur cet ordinateur : $1'],
  [/^read (\d+) (hours|days) after posting: kept.*/, 'Lus trop tôt ou trop tard : gardés, mais pas comparés aux autres.'],
  [/^more reactions than views.*/, 'Plus de réactions que de vues : vérifie les chiffres.'],
  [/^fewer views than before.*/, 'Moins de vues qu’à la lecture d’avant : vérifie les chiffres.'],
  [/^at: the video was not online yet.*/, 'La vidéo n’était pas encore en ligne à cette date.'],
  [/^macOS Keychain$/, 'le trousseau de macOS'],
  [/^Windows Credential Manager$/, 'le gestionnaire d’identifiants de Windows'],
  [/^Secret Service$/, 'le trousseau de ta session'],
  [/^say first what the video promotes.*/, 'Dis d’abord ce que la vidéo promeut, plus haut : la mention légale en dépend.'],
  [/^the client has not approved this version yet/, 'Le client n’a pas encore validé cette version : vois l’onglet Client.'],
  [/^DemoCut's own card ends this video.*/, 'La vidéo finit sur la carte de DemoCut.'],
  [/^the quality check failed on this video.*/, 'Le contrôle qualité a refusé cette vidéo.'],
  [/^the text is too long for (.+)/, 'Le texte est trop long pour $1 : raccourcis la légende.'],
  [/^Buffer needs the network.*/, 'Buffer demande le réseau, et DemoCut est réglé pour rester hors ligne (--offline ou DEMOCUT_OFFLINE).'],
  [/^no Buffer key yet.*/, 'Pas encore de clé Buffer.'],
  [/^no (.+) account is connected to this Buffer/, 'Aucun compte $1 n’est relié à ce Buffer.'],
  [/^choose one of the (\d+) accounts/, 'Choisis un des $1 comptes.'],
  [/^Buffer lost its access to (.+): connect it again there/, 'Buffer a perdu l’accès à $1 : relie-le à nouveau là-bas.'],
  [/^no phone has Buffer's app.*/, 'Aucun téléphone n’a l’application Buffer avec ses notifications : le rappel ne sonnerait nulle part.'],
  [/^at: expected a date and a time.*/, 'Donne le jour et l’heure du rappel.'],
  [/^at: a reminder is set between.*/, 'Un rappel se pose entre dix minutes et un an à l’avance.'],
  [/^this computer has nowhere safe to keep a key: set (\S+) instead/, 'Cet ordinateur n’a pas de coffre où garder une clé : utilise la variable $1.'],
  [/^this does not look like a Buffer key/, 'Ça ne ressemble pas à une clé Buffer.'],
  [/^the key could not be (kept|removed).*/, 'Le trousseau a refusé : ouvre-le, puis recommence.'],
  [/^Buffer does not know this key.*/, 'Buffer ne connaît pas cette clé : crées-en une autre dans ses réglages.'],
  [/^this Buffer key may not do that.*/, 'Cette clé Buffer n’a pas tous les accès : crées-en une autre, avec tous.'],
  [/^Buffer asks to wait (\d+) seconds.*/, 'Trop de demandes : Buffer veut attendre $1 secondes.'],
  [/^Buffer asks to wait.*/, 'Trop de demandes : Buffer veut attendre un peu.'],
  [/^Buffer did not answer.*/, 'Buffer n’a pas répondu comme prévu : vérifie la connexion, puis recommence.'],
  [/^Buffer did not keep the video/, 'Buffer n’a pas gardé la vidéo.'],
  [/^Buffer could not read the video/, 'Buffer n’a pas pu lire la vidéo.'],
  [/^Buffer refused: /, 'Buffer a refusé : '],
  [/^Buffer answered:? /, 'Réponse de Buffer : '],
  [/^the video weighs (\d+) MB and Buffer takes (\d+).*/, 'La vidéo pèse $1 Mo et Buffer en prend $2 à la fois.'],
  [/^the video changed since the user said yes.*/, 'La vidéo a changé depuis ton accord : confirme à nouveau.'],
  [/^it changed since it was shown.*/, 'Quelque chose a changé depuis l’affichage : relis, puis confirme.'],
  [/^nobody knows yet whether the last send arrived.*/, 'On ne sait pas encore si le dernier envoi est arrivé : regarde d’abord dans Buffer.'],
  [/^this video is already in Buffer.*/, 'Cette vidéo est déjà dans Buffer pour cette plateforme.'],
  [/^it is on its way to Buffer.*/, 'Elle est en route vers Buffer.'],
  [/^another send took over.*/, 'Un autre envoi a pris la suite : celui-ci n’a rien créé.'],
  [/^the user has not said yes to this send.*/, 'Il faut d’abord confirmer cet envoi.'],
  [/^a cookie notice was refused before filming/, 'Le bandeau de cookies a été refusé avant de filmer.'],
  [/^this page does not scroll, so nothing moves by itself.*/, 'Cette page ne défile pas, donc rien n’y bouge tout seul : demande à ton IA de la filmer avec des étapes (film_page).'],
  [/^a public page is only read: what it wanted to send to (.+?) was refused.*/, 'Une page publique est seulement lue : ce qu’elle voulait envoyer à $1 a été refusé. Ce sont souvent ses statistiques ; un formulaire ou un compte n’y marcherait pas non plus.'],
  [/^(\S+) did not open: is the app running\?/, '$1 ne répond pas : ton app est-elle lancée ?'],
  [/^(\S+) did not open/, '$1 ne s’est pas ouvert.'],
  [/^no browser was found to film with.*/, 'Aucun navigateur pour filmer : installe Chrome, Edge ou Chromium, ou monte d’abord une vidéo, ce qui en apporte un.'],
  [/^DEMOCUT_OFFLINE is set: no page of the web is opened/, 'DemoCut est réglé pour rester hors ligne (DEMOCUT_OFFLINE) : aucune page du web n’est ouverte.'],
  [/^the browser stopped while filming (\S+?):.*/, 'Le navigateur s’est arrêté en filmant $1 : recommence.'],
  [/^the browser drew nothing of (.+)/, 'Le navigateur n’a rien affiché de $1.'],
  [/^text: no note and no decision in it.*/, 'Je ne trouve ni remarque ni décision. Une remarque ressemble à « 0:07 le logo est trop petit ».'],
];
const SAID_EN = [
  [/^(\S+ )?(#\w+) -> (#\w+) pour rester lisible en texte et filets sur la base (\w+)/,
    '$1$2 becomes $3 so that type and thin lines read on $4'],
  [/^(\S+ )?(#\w+) -> (#\w+) pour des aplats vifs et lisibles/, '$1$2 becomes $3 for vivid, readable areas'],
  [/^(\S+) est trop neutre : accent volt conservé/, '$1 is too neutral: volt is kept'],
  [/^accent (#\w+) -> (#\w+) as \w+, to stay legible.*/, '$1 becomes $2 to stay readable'],
  [/^this page does not scroll, so nothing moves by itself.*/, 'This page does not scroll, so nothing moves in it by itself: ask your AI to film it with steps (film_page).'],
  [/^offline$/, 'DemoCut stopped answering. Start python -m democut studio again.'],
];

export function said(text) {
  for (const [shape, words] of lang === 'fr' ? SAID : SAID_EN) {
    if (shape.test(text)) return t(...Array(2).fill(text.replace(shape, words)));
  }
  return text;
}

const CHECKS = {
  exists: ['Le fichier existe', 'The file exists'],
  probe: ['Le fichier se lit', 'The file opens'],
  streams: ['Format vertical 1080p, H.264 et AAC', 'Vertical 1080p, H.264 and AAC'],
  decode: ['Chaque image se décode', 'Every frame decodes'],
  duration: ['Durée pour TikTok et Reels', 'Length for TikTok and Reels'],
  faststart: ['Démarre sans attendre', 'Starts without waiting'],
  audio_level: ['Volume du son', 'Loudness'],
  captions: ['Sous-titres calés', 'Captions in time'],
  frames: ['Aucune image vide', 'No empty frame'],
  masks: ['Masques bien en place', 'Masks in place'],
  cover: ['Couverture', 'Cover'],
  layout: ['Rien ne se chevauche', 'Nothing overlaps'],
  rhythm: ['Rythme du montage', 'Pace of the cut'],
  legibility: ['Textes lisibles', 'Readable text'],
  on_screen_text: ['Mots à l’écran', 'Words on screen'],
  keyword: ['Mot-clé partout', 'Keyword everywhere'],
  editorial: ['Règles éditoriales', 'Editorial rules'],
  deliverables: ['Tous les fichiers livrés', 'Every file delivered'],
  voice: ['Voix du plan', 'Voice of the plan'],
  speech_intelligibility: ['Voix bien comprise', 'Voice understood'],
};
// What a check found, for the person who can do something about it. The rest stays as it was said.
const FOUND = [
  [/^cue \d+ lasts ([\d.]+)s$/, 'Un sous-titre ne reste que $1 s à l’écran.', 'One caption stays only $1 s on screen.'],
  [/^subtitles cover only (\d+)% of the video$/, 'La voix ne couvre que $1 % de la vidéo.', 'The voice covers only $1% of the video.'],
  [/^proof height under (\d+)% in: (.+)$/, 'Images larges, donc petites sur un téléphone : $2. Cadre plus serré, ou filme en hauteur.',
    'Wide pictures, so small on a phone: $2. Frame closer, or record upright.'],
  [/^([\d.]+)s is under the (\d+)s floor$/, 'La vidéo dure $1 s, il en faut au moins $2.', 'It lasts $1 s and needs at least $2.'],
  [/^([\d.]+)s is over the (\d+)s ceiling$/, 'La vidéo dure $1 s, $2 au plus.', 'It lasts $1 s, $2 at most.'],
  [/^hook runs to ([\d.]+)s \(limit ([\d.]+)s\)$/, 'L’accroche dure $1 s, au lieu de $2 s au plus.', 'The hook lasts $1 s instead of $2 s at most.'],
  [/^proof starts at ([\d.]+)s \(limit ([\d.]+)s\)$/, 'La première preuve arrive à $1 s, au lieu de $2 s au plus.', 'The first proof comes at $1 s instead of $2 s at most.'],
  [/^(.+) is missing from (.+)$/, (keyword, places) => [`« ${keyword} » manque : ${places.replace('the voice', 'voix').replace('the picture', 'image').replace('every caption', 'une des légendes')}.`, `“${keyword}” is missing from ${places}.`]],
  [/^the render recorded no event timeline.*$/, 'Le moteur FFmpeg ne note pas ses effets : regarde la vidéo pour juger son rythme.', 'The FFmpeg engine does not note its effects: watch the video to judge its pace.'],
  [/^scripted narration is missing.*$/, 'Pas de voix : rien à écouter.', 'No voice: nothing to listen to.'],
  [/^not verified: faster-whisper is not installed.*$/, 'Pas vérifié : whisper n’est pas installé.', 'Not checked: whisper is not installed.'],
  [/^rendered without a speech engine.*$/, 'Montée sans voix : les sous-titres suivent une vitesse de lecture.', 'Rendered without a voice: the captions follow a reading speed.'],
  [/^word error rate (\d+)% against the script.*$/, 'Mots mal entendus à la réécoute : $1 %.', 'Words misheard when listened to again: $1%.'],
  [/^heard as something else: (.+)$/, 'À réécouter : $1.', 'Listen again to: $1.'],
];
export const checkFound = (detail) => (detail || '').split('; ').map((part) => {
  const seen = FOUND.find(([shape]) => shape.test(part));
  if (seen && typeof seen[1] === 'function') return t(...seen[1](...part.match(seen[0]).slice(1)));
  return seen ? part.replace(seen[0], t(seen[1], seen[2])).replace(/(\d)\.(\d)/g, t('$1,$2', '$1.$2')) : part;
}).join(' ');
export const checkName = (name) => (CHECKS[name] ? t(...CHECKS[name]) : name.replace(/_/g, ' '));

const KINDS = {
  video: ['Vidéo', 'Video'], gif: ['GIF', 'GIF'], image: ['Image', 'Image'], audio: ['Audio', 'Audio'],
  text: ['Texte', 'Text'], document: ['Document', 'Document'], repo: ['Dossier', 'Folder'], url: ['Page web', 'Web page'],
};
export const kindName = (kind) => (KINDS[kind] ? t(...KINDS[kind]) : kind);

const SCENES = {
  title: ['Titre', 'Title'], capture: ['Capture', 'Capture'], terminal: ['Terminal', 'Terminal'],
  artifact: ['Document', 'Artifact'], split: ['Avant / après', 'Split'], cta: ['Appel', 'Call'],
};
export const sceneName = (type) => (SCENES[type] ? t(...SCENES[type]) : type);
