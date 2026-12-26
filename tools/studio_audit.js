// What a harsh designer would measure on a screen of the Studio. Returns a list of remarks;
// run by tools/studio_tour.py at every width, in both languages.
(() => {
  const said = [];
  const main = document.querySelector('dialog[open]') || document.body;
  const seen = (node) => {
    const box = node.getBoundingClientRect();
    if (!box.width || !box.height) return false;
    const folded = node.closest('details:not([open])');
    if (folded && !node.closest('summary')) return false;
    if (node.closest('[hidden], .offscreen, .skip, #drop, #tip, #toasts, .toast')) return false;
    const style = getComputedStyle(node);
    return style.visibility !== 'hidden' && Number(style.opacity) > 0.05;
  };
  const what = (node) => `${node.tagName.toLowerCase()}${node.className && node.className.baseVal === undefined ? '.' + String(node.className).trim().replace(/\s+/g, '.') : ''} "${(node.innerText || node.value || '').trim().slice(0, 40).replace(/\s+/g, ' ')}"`;
  const all = [...main.querySelectorAll('*')].filter((node) => !(node instanceof SVGElement) && seen(node));
  const worded = all.filter((node) => [...node.childNodes].some((child) => child.nodeType === 3 && child.data.trim()) && !['OPTION', 'STYLE', 'SCRIPT', 'TEXTAREA'].includes(node.tagName));
  const rows = (node) => {
    const range = document.createRange();
    const lines = [];
    const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const text = walk.currentNode;
      for (const word of text.data.matchAll(/\S+/g)) {
        range.setStart(text, word.index);
        range.setEnd(text, word.index + word[0].length);
        const box = range.getBoundingClientRect();
        if (!box.height) continue;
        const middle = box.top + box.height / 2;
        const last = lines[lines.length - 1];
        if (last && Math.abs(last.middle - middle) < box.height * 0.6) { last.words += 1; last.right = Math.max(last.right, box.right); } else lines.push({ middle, words: 1, left: box.left, right: box.right });
      }
    }
    return lines;
  };

  const sizes = new Map();
  for (const node of worded) {
    if (node.closest('kbd, .face, .cap, pre')) continue;
    const size = Math.round(parseFloat(getComputedStyle(node).fontSize));
    if (!sizes.has(size)) sizes.set(size, what(node));
  }
  if (sizes.size > 4) said.push(`sizes: ${[...sizes].sort((a, b) => b[0] - a[0]).map(([size, one]) => `${size} ${one}`).join(' | ')}`);

  for (const node of main.querySelectorAll('.btn, .link, .step, .choice span, .choice small, .stamp, .tag, .chip, .kicker, .look button, .machine, .is, h3, summary, .stages li, .label, .state, .card .lab, figcaption .mono, .legend span')) {
    if (seen(node) && !node.closest('.c-shades, .c-words') && rows(node).length > 1) said.push('wraps: ' + what(node));
    if (seen(node) && node.scrollWidth > node.clientWidth + 1 && node.clientWidth && getComputedStyle(node).display !== 'inline') said.push('spills: ' + what(node));
  }
  for (const node of main.querySelectorAll('.choice, .btn, .chip')) if (seen(node) && node.scrollHeight > node.clientHeight + 2) said.push('spills below: ' + what(node));
  for (const node of all) {
    const style = getComputedStyle(node);
    if (style.textOverflow === 'ellipsis' && node.scrollWidth > node.clientWidth + 1 && !node.closest('[data-whole], [data-tip]')) said.push('cut without a tip: ' + what(node));
    if (node.matches('.icon-btn') && !node.dataset.tip) said.push('icon without a tip: ' + node.outerHTML.slice(0, 80));
  }
  for (const node of main.querySelectorAll('h1, h2, p, .hook-say strong, .hook-say span')) {
    if (!seen(node) || node.closest('.copyable, .prompter ol, .excerpt, .percent, .gain')) continue;
    const lines = rows(node);
    const last = lines[lines.length - 1];
    if (lines.length > 1 && last.words === 1 && !node.matches('.home h1')) said.push('orphan: ' + what(node));
  }
  const wide = document.documentElement.scrollWidth;
  if (wide > innerWidth) said.push(`the page is ${wide} wide in ${innerWidth}`);
  for (const node of worded) {
    const box = node.getBoundingClientRect();
    if ((box.right > innerWidth + 1 || box.left < -1) && !node.closest('.reels, .look-row, .gallery-row, .timeline, #timeline, .strip')) said.push('off the page: ' + what(node));
  }
  const firsts = [...main.querySelectorAll('.btn.main')].filter(seen);
  // A render under way, or a notebook with nothing to note today, asks for nothing.
  if (firsts.length !== (document.querySelector('.live, .results .posts') && !document.querySelector('.due') ? 0 : 1) && main === document.body) said.push(`${firsts.length} main actions: ${firsts.map(what).join(', ')}`);
  for (const node of main.querySelectorAll('.wait')) if (seen(node)) { said.push('still waiting: ' + what(node.parentNode)); break; }
  for (const node of main.querySelectorAll('img')) if (seen(node) && node.complete && !node.naturalWidth) said.push('broken picture: ' + node.src);

  // Words with something laid over them.
  for (const node of worded) {
    if (!node.innerText.trim()) continue;     // folded away
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const box of range.getClientRects()) {
      const [x, y] = [box.right - 3, box.top + box.height / 2];
      if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
      const top = document.elementFromPoint(x, y);
      if (!top || node.contains(top) || top.contains(node) || top.closest('#tip, #toasts, input')) continue;
      let cut = false;
      for (let at = node.parentElement; at && at !== document.body; at = at.parentElement) {
        const frame = at.getBoundingClientRect();
        if (getComputedStyle(at).overflowY !== 'visible' && (x > frame.right || y > frame.bottom - 2 || x < frame.left || y < frame.top)) cut = true;
      }
      if (cut) continue;
      said.push(`covered by ${what(top)}: ${what(node)}`);
      break;
    }
  }

  // Contrast of the words with the first solid ground under them.
  const parse = (text) => {
    const wideColour = /color\(srgb ([\d.e-]+) ([\d.e-]+) ([\d.e-]+)(?: \/ ([\d.]+))?/.exec(text);
    if (wideColour) return [...wideColour.slice(1, 4).map((part) => part * 255), wideColour[4] === undefined ? 1 : Number(wideColour[4])];
    const parts = (text.match(/[\d.]+/g) || []).map(Number);
    return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
  };
  const channel = (part) => { const v = part / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const light = (one) => 0.2126 * channel(one[0]) + 0.7152 * channel(one[1]) + 0.0722 * channel(one[2]);
  const over = (top, under) => [0, 1, 2].map((at) => top[at] * top[3] + under[at] * (1 - top[3])).concat(1);
  const told = new Set();
  for (const node of worded) {
    if (node.closest('.face, .cap, .ground, .home h1 em, [aria-disabled=true], .shut, :disabled, .thumb, .cover, .clip')) continue;
    const layers = [];
    let solid = null;
    for (let at = node; at; at = at.parentElement) {
      const style = getComputedStyle(at);
      if (style.backgroundImage !== 'none') { solid = null; layers.length = 0; break; }
      const ground = parse(style.backgroundColor);
      if (ground[3] >= 1) { solid = ground; break; }
      if (ground[3] > 0) layers.push(ground);
    }
    if (!solid) continue;
    const ground = layers.reverse().reduce((under, top) => over(top, under), solid);
    const style = getComputedStyle(node);
    let type = parse(style.color);
    for (let at = node; at; at = at.parentElement) type = [type[0], type[1], type[2], type[3] * Number(getComputedStyle(at).opacity)];
    const [high, low] = [light(over(type, ground)), light(ground)].sort((a, b) => b - a);
    const ratio = (high + 0.05) / (low + 0.05);
    const large = parseFloat(style.fontSize) >= 22;
    const line = `pale (${ratio.toFixed(1)}): ${what(node)}`;
    if (ratio < (large ? 3 : 4.5) && !told.has(line)) { told.add(line); said.push(line); }
  }

  // The largest rectangle with nothing in it, as a part of the window.
  if (main === document.body) {
    const step = 20;
    const across = Math.ceil(innerWidth / step);
    const down = Math.ceil(innerHeight / step);
    const taken = Array.from({ length: down }, () => new Uint8Array(across));
    const block = (box) => {
      for (let y = Math.max(0, Math.floor(box.top / step)); y < Math.min(down, box.bottom / step); y += 1) {
        for (let x = Math.max(0, Math.floor(box.left / step)); x < Math.min(across, box.right / step); x += 1) taken[y][x] = 1;
      }
    };
    for (const node of all) if (node.matches('img, video, input, button, .btn, .strip, textarea, pre, .thumb, .wave')) block(node.getBoundingClientRect());
    const range = document.createRange();
    for (const node of worded) for (const child of node.childNodes) if (child.nodeType === 3 && child.data.trim()) { range.selectNodeContents(child); for (const box of range.getClientRects()) block(box); }
    const heights = new Array(across).fill(0);
    let best = 0;
    let where = '';
    for (let y = 0; y < down; y += 1) {
      for (let x = 0; x < across; x += 1) heights[x] = taken[y][x] ? 0 : heights[x] + 1;
      for (let x = 0; x < across; x += 1) {
        let least = heights[x];
        for (let to = x; to < across && least; to += 1) {
          least = Math.min(least, heights[to]);
          const area = least * (to - x + 1);
          if (area > best) { best = area; where = `${(to - x + 1) * step}x${least * step} at ${x * step},${(y - least + 1) * step}`; }
        }
      }
    }
    const part = best / across / down;
    if (part > 1 / 3) said.push(`dead space: ${Math.round(part * 100)} % (${where})`);
  }
  return [...new Set(said)];
})()
