// The server, seen from the page: operations, the Studio's own questions, uploads, events.

const KEY = 'democut.token';

export class Failure extends Error {
  constructor(error, status) {
    super(error.message || 'failed');
    this.code = error.code || 'failed';
    this.problems = error.problems || [this.message];
    this.status = status;
  }
}

function readToken() {
  const given = new URLSearchParams(location.hash.slice(1)).get('token');
  if (given) {
    localStorage.setItem(KEY, given);
    // The address bar is shared, photographed and remembered: the token leaves it at once.
    history.replaceState(null, '', location.pathname);
  }
  return localStorage.getItem(KEY) || '';
}

let token = readToken();

/** The application's own window opens with a ticket, good once, that buys the token. */
export async function enterWithTicket() {
  const ticket = new URLSearchParams(location.hash.slice(1)).get('ticket');
  if (!ticket) return;
  history.replaceState(null, '', location.pathname);
  try {
    token = (await post('/api/enter', { ticket })).token;
    localStorage.setItem(KEY, token);
  } catch (error) {
    // An old ticket on a window that already has its token is no trouble.
    if (error.status !== 401) throw error;
  }
}
export const hasToken = () => Boolean(token);

export function useToken(text) {
  const found = /token=([\w-]+)/.exec(text);
  token = found ? found[1] : text.trim();
  localStorage.setItem(KEY, token);
}

async function answer(reply) {
  let body = {};
  try { body = await reply.json(); } catch { /* an empty answer says enough */ }
  if (!reply.ok) throw new Failure(body.error || body, reply.status);
  return body;
}

async function post(path, given, signal) {
  let reply;
  try {
    reply = await fetch(path, {
      method: 'POST', signal, body: JSON.stringify(given),
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Failure({ code: 'offline', message: 'offline' }, 0);
  }
  return answer(reply);
}

export const call = (name, given = {}, signal) => post('/api/' + name, given, signal);
export const studio = (name, given = {}, signal) => post('/api/studio/' + name, given, signal);
export const alive = () => fetch('/api/health').then((reply) => reply.ok, () => false);

export function fileUrl(project, path, version = '') {
  const safe = path.split('/').map(encodeURIComponent).join('/');
  return `/api/projects/${project}/files/${safe}?token=${encodeURIComponent(token)}`
    + (version ? '&v=' + encodeURIComponent(version) : '');
}

export function upload(project, file, progress = () => {}) {
  // fetch cannot tell how much was sent.
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('POST', `/api/projects/${project}/upload?name=${encodeURIComponent(file.name)}`);
    request.setRequestHeader('Authorization', 'Bearer ' + token);
    request.setRequestHeader('Content-Type', 'application/octet-stream');
    request.upload.onprogress = (event) => event.lengthComputable && progress(event.loaded / event.total);
    request.onerror = () => reject(new Failure({ code: 'offline', message: 'offline' }, 0));
    request.onload = () => {
      let body = {};
      try { body = JSON.parse(request.responseText); } catch { /* same as above */ }
      if (request.status < 300) resolve(body);
      else reject(new Failure(body.error || body, request.status));
    };
    request.send(file);
  });
}

function listen(path, names, told) {
  const source = new EventSource(path + '?token=' + encodeURIComponent(token));
  for (const name of names) {
    source.addEventListener(name, (event) => {
      told(name, JSON.parse(event.data));
      if (name === 'done') source.close();
    });
  }
  return source;
}

export const followJob = (job, told) => listen(`/api/jobs/${job}/events`, ['progress', 'done'], told);
export const followProjects = (told) => listen('/api/events', ['project'], told);
