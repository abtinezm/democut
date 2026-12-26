// What a screen reader is told on a screen of the Studio: names, roles, headings, regions and what
// the keyboard can reach. Returns a list of remarks; run by tools/studio_tour.py in both engines.
// It does not replace somebody listening to VoiceOver, and docs/phase27-studio.md says so.
(() => {
  const said = [];
  const root = document.querySelector('dialog[open]') || document.body;
  const seen = (node) => {
    const box = node.getBoundingClientRect();
    if (!box.width || !box.height || node.closest('[hidden]')) return false;
    const folded = node.closest('details:not([open])');
    if (folded && !(node.closest('summary') && node.closest('summary').parentNode === folded)) return false;
    return getComputedStyle(node).visibility !== 'hidden';
  };
  const words = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const what = (node) => `${node.tagName.toLowerCase()}${node.id ? '#' + node.id : ''}${node.getAttribute('class') ? '.' + node.getAttribute('class').trim().replace(/\s+/g, '.') : ''} "${words(node.innerText || node.value).slice(0, 40)}"`;
  const mute = (node) => node.closest('[aria-hidden=true]');
  const all = [...root.querySelectorAll('*')].filter(seen);
  const REACH = 'a[href], button, input, select, textarea, summary, audio[controls], video[controls], [tabindex]';
  const acts = (node) => node.matches(REACH) && !node.disabled && node.getAttribute('tabindex') !== '-1';

  // The words inside a node, as a screen reader gathers them: pictures by their name, hidden parts not.
  const inside = (node) => [...node.childNodes].map((child) => {
    if (child.nodeType === 3) return child.data;
    if (child.nodeType !== 1 || child.getAttribute('aria-hidden') === 'true' || child.hidden) return '';
    if (getComputedStyle(child).display === 'none') return '';
    return child.getAttribute('aria-label') || (child.matches('img') ? child.alt : inside(child)) + ' ';
  }).join('');
  const named = (node) => {
    const by = (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map((id) => document.getElementById(id));
    if (by.length) return words(by.map((one) => one && inside(one)).join(' '));
    if (words(node.getAttribute('aria-label'))) return words(node.getAttribute('aria-label'));
    if (node.labels && node.labels.length) return words([...node.labels].map(inside).join(' '));
    if (node.matches('img')) return words(node.alt);
    if (node.matches('input[type=submit], input[type=button]')) return words(node.value);
    if (node.matches('input, select, textarea, video, audio, section, aside, nav, dialog, [role=listbox], [role=radiogroup]')) return words(node.title);
    return words(inside(node)) || words(node.title);
  };

  for (const node of all.filter((one) => one.matches(REACH + ', [role=button], [role=option], [role=img], video, audio'))) {
    if (mute(node)) { if (acts(node)) said.push('reached by the keyboard, hidden from a screen reader: ' + what(node)); continue; }
    if (node.matches('main, section, [role=tooltip]')) continue;
    const name = named(node);
    if (!name) said.push(`no name: ${what(node)} ${node.outerHTML.slice(0, 90)}`);
    // WCAG 2.5.3: somebody who speaks to the computer says what is written on the button.
    const label = node.getAttribute('aria-label');
    const written = node.matches('a, button, summary') ? words(node.innerText) : '';
    if (label && written && /\p{L}{2}/u.test(written) && !words(label).toLowerCase().includes(written.toLowerCase())) said.push(`named "${label}", written "${written.slice(0, 50)}": ${node.tagName.toLowerCase()}`);
    if (name && node.placeholder && !label && !(node.labels && node.labels.length)) said.push('named by its placeholder only: ' + what(node));
  }
  for (const node of all) {
    if (Number(node.getAttribute('tabindex')) > 0) said.push('an order of its own (tabindex): ' + what(node));
    if (node.matches('img') && !node.hasAttribute('alt')) said.push('a picture without alt: ' + node.src.slice(0, 80));
    const outer = node.matches('a[href], button, input, select, textarea, summary') && node.parentElement.closest('a[href], button, [role=option]');
    if (outer) said.push(`${what(node)} inside ${what(outer)}`);
    for (const attr of ['aria-controls', 'aria-labelledby', 'aria-describedby', 'aria-activedescendant', 'aria-owns']) {
      for (const id of (node.getAttribute(attr) || '').split(/\s+/).filter(Boolean)) if (!document.getElementById(id)) said.push(`${attr} names nothing (${id}): ${what(node)}`);
    }
    // A hand under the pointer promises something to press.
    if (getComputedStyle(node).cursor === 'pointer' && node.parentElement && getComputedStyle(node.parentElement).cursor !== 'pointer' && !node.closest(`${REACH.replace('[tabindex]', '[tabindex]:not(main)')}, label, [role=option]`)) said.push('pressed with a mouse only: ' + what(node));
  }

  const PARENTS = { option: '[role=listbox], select', tab: '[role=tablist]', listitem: '[role=list], ul, ol', radio: '[role=radiogroup]', menuitem: '[role=menu]', row: '[role=table], [role=grid], table' };
  const ROLES = 'alert status dialog img listbox option combobox radiogroup radio tooltip group region list listitem progressbar tab tablist tabpanel note log timer separator presentation none button link navigation search'.split(' ');
  for (const node of all.filter((one) => one.hasAttribute('role'))) {
    const role = node.getAttribute('role');
    if (!ROLES.includes(role)) said.push(`an unknown role, ${role}: ${what(node)}`);
    if (PARENTS[role] && !node.closest(PARENTS[role])) said.push(`a ${role} on its own: ${what(node)}`);
    if (role === 'progressbar' && !node.hasAttribute('aria-valuenow')) said.push('a gauge without its value: ' + what(node));
    if (/^(listbox|radiogroup|img|dialog|region|group|tablist|progressbar)$/.test(role) && !named(node)) said.push(`a ${role} without a name: ${what(node)}`);
  }
  for (const list of all.filter((one) => one.matches('ul, ol'))) for (const child of list.children) if (!child.matches('li, script, template')) said.push(`${child.tagName.toLowerCase()} straight inside a list: ${what(list)}`);

  const titles = all.filter((one) => /^H[1-6]$/.test(one.tagName) && !mute(one));
  const firsts = titles.filter((one) => one.tagName === 'H1');
  if (root === document.body && firsts.length !== 1) said.push(`${firsts.length} first headings${firsts.length ? ': ' + firsts.map(what).join(', ') : ''}`);
  let depth = root === document.body ? 0 : 1;
  for (const title of titles) {
    const level = Number(title.tagName[1]);
    if (level > depth + 1) said.push(`from heading ${depth} to ${level}: ${what(title)}`);
    if (!words(inside(title))) said.push('an empty heading: ' + what(title));
    depth = level;
  }
  if (!document.documentElement.lang) said.push('the page does not say its language');
  if (!document.title.trim()) said.push('the page has no title');
  if (root !== document.body && !named(root)) said.push('a dialog without a name');
  for (const kind of ['nav', 'aside', 'section[aria-label]']) {
    const names = all.filter((one) => one.matches(kind) && !mute(one)).map(named);
    if (kind !== 'section[aria-label]' && names.length > 1 && names.some((name) => !name)) said.push(`several <${kind}>, some without a name`);
    names.filter((name, at) => name && names.indexOf(name) !== at).forEach((name) => said.push(`two regions named "${name}"`));
  }
  // The same words that lead to two places are one place for somebody who lists the buttons.
  const told = new Map();
  for (const node of all.filter((one) => acts(one) && one.matches('button, a[href]') && !mute(one))) {
    const name = `${node.tagName === 'A' ? 'links' : 'buttons'} named "${named(node)}"`;
    const goes = node.getAttribute('href') || '';
    if (told.has(name)) { const other = told.get(name); if (!goes || other.goes !== goes) other.count += 1; } else told.set(name, { goes, count: 1 });
  }
  for (const [name, { count }] of told) if (count > 1) said.push(`${count} different ${name}`);
  return [...new Set(said)];
})()
