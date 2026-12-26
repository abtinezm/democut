// Keeps the shell of the Studio, so its window opens and can say that the server sleeps.
// Nothing of a project is ever kept here: those files stay in their folder.

const NAME = 'democut-shell-21';
const SHELL = ['/', '/tokens.css', '/studio.css', '/app.js', '/api.js', '/i18n.js', '/ui.js', '/accessibility.js', '/home.js', '/rushes.js', '/story.js',
  '/look.js', '/voice.js', '/render.js', '/client.js', '/publish.js', '/buffer.js', '/radar.js', '/series.js', '/versions.js', '/others.js', '/setup.js', '/results.js', '/wordmark.svg', '/wordmark-ink.svg', '/icon.svg', '/show/cli.jpg',
  '/fonts/BricolageGrotesque96pt-ExtraBold.ttf', '/fonts/BricolageGrotesque-Bold.ttf', '/fonts/InstrumentSerif-Italic.ttf',
  '/fonts/JetBrainsMono-Regular.ttf', '/fonts/JetBrainsMono-Bold.ttf', '/fonts/Barlow-Regular.ttf', '/fonts/Barlow-Bold.ttf'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(NAME).then((kept) => kept.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys().then((names) => Promise.all(names.filter((name) => name !== NAME).map((name) => caches.delete(name))))
    .then(() => self.clients.claim()));
});
// The server first: it is on this machine, and what it serves is never out of date.
self.addEventListener('fetch', (event) => {
  const { pathname, origin } = new URL(event.request.url);
  if (event.request.method !== 'GET' || origin !== location.origin || !SHELL.includes(pathname)) return;
  event.respondWith(fetch(event.request).then((answer) => {
    if (answer.ok) { const copy = answer.clone(); caches.open(NAME).then((kept) => kept.put(pathname, copy)); }
    return answer;
  }).catch(() => caches.match(pathname)));
});
