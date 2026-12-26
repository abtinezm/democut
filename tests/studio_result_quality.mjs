// Exercise the real result view with a simulated DOM and saved QA reports.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../democut/studio/render.js', import.meta.url), 'utf8')
  .replace(/^import .*;$/gm, '').replace(/^export /gm, '');
const h = (tag, attrs, ...children) => ({
  tag, attrs, children: children.flat(Infinity).filter((item) => item != null && item !== false),
  querySelectorAll() { return []; }, querySelector() { return null; },
});
const text = (element) => typeof element === 'object'
  ? (element.children || []).map(text).join('') : String(element);
const find = (element, tag) => {
  if (!element || typeof element !== 'object') return null;
  if (element.tag === tag) return element;
  return element.children.map((child) => find(child, tag)).find(Boolean);
};
let language = 'en';
const app = {project: {id: 'review'}, outputs: [], fresh: null};
const context = vm.createContext({
  app, h, draw: () => {}, t: (fr, en) => language === 'fr' ? fr : en,
  fileUrl: () => '/local-file', player: () => h('video', {}),
  publish: {outdated: () => false, panel: () => null},
  client: {panel: () => null}, choices: () => null,
  seconds: String, bytes: String, checkName: String, checkFound: String,
  icon: () => null, picture: () => null,
  button: (label, attrs) => h('button', attrs, label),
  setTimeout: () => 0,
});
vm.runInContext(source + `
  globalThis.show = (output, qa, fresh) => {
    screen = null;
    app.fresh = fresh ? output.job : null;
    results.set(output.job, {qa, cuts: [0], duration: 24, width: 1080,
                             height: 1920, bytes: 1000});
    return result(output);
  };
`, context);

for (const qa of [null, {status: 'pass', checks: []},
  ...['pass', 'needs_review', 'fail'].map((status) => ({status,
    checks: [{check: 'legibility', status, detail: 'Measured on the real frame'}]}))]) {
  for (language of ['fr', 'en']) {
    for (const fresh of [false, true]) {
      const output = {job: 'r1', quality: 'final', folder: 'outputs/r1'};
      const heading = text(find(context.show(output, qa, fresh), 'h1'));
      assert.doesNotMatch(heading, /ready to post|prête à publier/i,
        `resolution is not approval: ${JSON.stringify({qa, language, fresh})}`);
      assert.equal(heading, fresh ? (language === 'fr' ? 'C’est monté' : 'It is cut')
        : (language === 'fr' ? 'Ta version finale' : 'Your final cut'));
    }
  }
}
const draft = context.show({job: 'r2', quality: 'draft', folder: 'outputs/r2'}, null, false);
assert.equal(text(find(draft, 'h1')), 'Your draft');
console.log('Result quality claims passed (DOM simulation, FR/EN).');
