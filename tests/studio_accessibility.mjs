// Runs without a browser; tests keyboard-link behavior, not layout or screen-reader output.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const source = readFileSync(new URL('../democut/studio/accessibility.js', import.meta.url), 'utf8');
const { bindSkipLink } = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
let click;
let focused = false;
let scrolled = false;
let prevented = false;
const link = { addEventListener(name, callback) { assert.equal(name, 'click'); click = callback; } };
const main = {
  focus(options) { assert.equal(options.preventScroll, true); focused = true; },
  scrollIntoView(options) { assert.equal(options.block, 'start'); scrolled = true; },
};
bindSkipLink(link, main);
click({ preventDefault() { prevented = true; } });
assert.ok(prevented, 'default anchor navigation would leave the current project');
assert.ok(focused && scrolled, 'the main content must receive keyboard focus and become visible');
console.log('Skip link behavior passed (DOM simulation).');

// Exercise the WebKit clipboard fallback with a refused native clipboard and
// an unavailable execCommand. A false return must never announce success.
const uiSource = readFileSync(new URL('../democut/studio/ui.js', import.meta.url), 'utf8')
  .replace("import { t } from './i18n.js';", 'const t = (fr, en) => en;');
const messages = [];
let removed = 0;
const element = () => ({
  className: '', classList: { add() {} }, children: [],
  setAttribute() {}, addEventListener() {}, select() {},
  append(...items) { this.children.push(...items); }, remove() { removed++; },
});
const toasts = element();
globalThis.addEventListener = () => {};
globalThis.document = {
  documentElement: element(), body: element(), createElement: element, addEventListener() {},
  getElementById() { return toasts; }, execCommand() { return false; },
};
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: {
  clipboard: { async writeText() { throw new Error('denied'); } },
} });
const timer = globalThis.setTimeout;
globalThis.setTimeout = () => 0;
try {
  const { copy } = await import('data:text/javascript;base64,' + Buffer.from(uiSource).toString('base64'));
  await copy('the plan');
  messages.push(...toasts.children.map((toast) => toast.children[0].children[0]));
  assert.deepEqual(messages, ['Could not copy: select the text and copy it.']);
  assert.equal(removed, 1, 'the temporary clipboard field must be removed');
  document.execCommand = () => true;
  await copy(Promise.resolve('a prompt'));
  assert.equal(toasts.children.at(-1).children[0].children[0], 'Copied');
} finally { globalThis.setTimeout = timer; }
console.log('Clipboard success and refusal passed (DOM simulation).');
