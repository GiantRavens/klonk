// The Settings page and the Lua dispatcher must agree on action names. A page
// that sends a name settings.lua does not handle shows "Unknown settings
// action" and the control does nothing.
//
// This runs the page's real script against a small stand-in for the browser,
// operates every control it can find, and records each action the page posts
// to Klonk. Every recorded name must have a handler in settings.lua. It also
// ticks several ambient rows and checks the page asks for each sound by name.
// Run from the repository root: node tests/settings_actions_test.js
'use strict';
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..', 'Klonk.spoon');
const html = fs.readFileSync(path.join(root, 'settings.html'), 'utf8');
const lua = fs.readFileSync(path.join(root, 'settings.lua'), 'utf8');

let checks = 0;
const ok = (cond, label) => { checks++; if (!cond) throw new Error(label); };

// ---- a stand-in DOM: enough for the page to build itself and wire its controls
const elements = [];
function classList() {
  const set = new Set();
  return { add: (...c) => c.forEach((x) => set.add(x)), remove: (...c) => c.forEach((x) => set.delete(x)),
    contains: (c) => set.has(c), toggle: (c, on) => { const want = on === undefined ? !set.has(c) : !!on; want ? set.add(c) : set.delete(c); return want; } };
}
function element(tag, id) {
  const el = { tagName: String(tag || 'div').toUpperCase(), id: id || '', children: [], dataset: {}, style: {},
    classList: classList(), attributes: {}, listeners: {}, hidden: false, value: '', checked: false,
    textContent: '', className: '', options: [], disabled: false, open: false, selectionStart: 0 };
  el.setAttribute = (k, v) => { el.attributes[k] = String(v); };
  el.getAttribute = (k) => (k in el.attributes ? el.attributes[k] : null);
  el.removeAttribute = (k) => { delete el.attributes[k]; };
  el.append = (...kids) => { for (const kid of kids) { el.children.push(kid); if (kid && kid.tagName === 'OPTION') el.options.push(kid); } };
  el.appendChild = (kid) => { el.append(kid); return kid; };
  el.prepend = (...kids) => { el.children.unshift(...kids); };
  el.replaceChildren = (...kids) => { el.children = []; el.options = []; el.append(...kids); };
  el.remove = () => {};
  el.addEventListener = (type, fn) => { (el.listeners[type] = el.listeners[type] || []).push(fn); };
  el.removeEventListener = () => {};
  el.dispatchEvent = (event) => { fire(el, event.type); return true; };
  el.querySelector = (sel) => find(el, sel)[0] || null;
  el.querySelectorAll = (sel) => find(el, sel);
  el.focus = () => {}; el.blur = () => {}; el.click = () => fire(el, 'click');
  el.scrollIntoView = () => {}; el.setSelectionRange = () => {}; el.select = () => {};
  el.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 20, right: 100, bottom: 20 });
  el.getContext = () => new Proxy({}, { get: () => () => ({}) });
  el.closest = () => null; el.matches = () => false; el.contains = () => false;
  Object.defineProperty(el, 'innerHTML', { get: () => '', set: () => { el.children = []; el.options = []; } });
  Object.defineProperty(el, 'firstChild', { get: () => el.children[0] || null });
  elements.push(el);
  return el;
}
// Descendants matching the few selector shapes the page uses.
function find(scope, sel) {
  const out = [];
  const test = (el) => sel.split(',').some((part) => {
    part = part.trim();
    let m;
    if ((m = part.match(/^\[data-([\w-]+)\]$/))) return m[1] in el.dataset;
    if ((m = part.match(/^\.([\w-]+)$/))) return el.classList.contains(m[1]) || (' ' + el.className + ' ').includes(' ' + m[1] + ' ');
    if ((m = part.match(/^input\[type=(\w+)\]$/))) return el.tagName === 'INPUT' && el.type === m[1];
    if ((m = part.match(/^[a-z]+$/))) return el.tagName === part.toUpperCase();
    return false;
  });
  const walk = (el) => { for (const kid of el.children || []) { if (kid && kid.tagName) { if (test(kid)) out.push(kid); walk(kid); } } };
  if (scope === document) { for (const el of staticElements) if (test(el)) out.push(el); } else walk(scope);
  return out;
}
// Every element the page's HTML declares with an id or a data- attribute.
const byId = new Map();
const staticElements = [];
const markup = html.slice(0, html.indexOf('<script>'));
for (const m of markup.matchAll(/<([a-z0-9]+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*\/?>/g)) {
  const attrs = {};
  for (const a of m[2].matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) attrs[a[1]] = a[2] === undefined ? '' : a[2];
  if (!('id' in attrs) && !Object.keys(attrs).some((k) => k.startsWith('data-'))) continue;
  const el = element(m[1], attrs.id);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('data-')) el.dataset[k.slice(5)] = v;
    else if (k === 'class') { el.className = v; v.split(/\s+/).forEach((c) => c && el.classList.add(c)); }
    else if (k === 'type') el.type = v;
    else if (k === 'hidden') el.hidden = true;
    else el.attributes[k] = v;
  }
  if (attrs.id) byId.set(attrs.id, el);
  staticElements.push(el);
}
ok(byId.has('ambient-layers') && byId.has('ambientOn') && byId.has('status'), 'the page markup was read');

const sent = [];
const document = {
  getElementById: (id) => { if (!byId.has(id)) throw new Error('the script asks for #' + id + ', which the page does not declare'); return byId.get(id); },
  createElement: (tag) => element(tag),
  createTextNode: (text) => ({ nodeType: 3, textContent: String(text) }),
  createDocumentFragment: () => element('fragment'),
  querySelector: (sel) => find(document, sel)[0] || null,
  querySelectorAll: (sel) => find(document, sel),
  addEventListener: () => {}, removeEventListener: () => {},
  activeElement: null, body: element('body'), documentElement: element('html'), hidden: false,
};
const window = {
  webkit: { messageHandlers: { klonkSettings: { postMessage: (message) => sent.push(message) } } },
  addEventListener: () => {}, removeEventListener: () => {}, scrollTo: () => {},
  matchMedia: () => ({ matches: false, addEventListener: () => {} }),
  requestAnimationFrame: () => 0, cancelAnimationFrame: () => {},
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  devicePixelRatio: 1, innerWidth: 820, innerHeight: 850,
};
function fire(el, type) {
  const event = { type, target: el, currentTarget: el, key: 'Enter', preventDefault() {}, stopPropagation() {} };
  const handler = el['on' + type];
  const fns = (typeof handler === 'function' ? [handler] : []).concat(el.listeners[type] || []);
  for (const fn of fns) fn.call(el, event);
  return fns.length;
}

// ---- run the page's own script
const script = html.slice(html.lastIndexOf('<script>') + 8, html.lastIndexOf('</script>'));
const names = ['window', 'document', 'setTimeout', 'clearTimeout', 'setInterval', 'clearInterval',
  'requestAnimationFrame', 'cancelAnimationFrame', 'Mini', 'Image', 'navigator', 'performance', 'getComputedStyle', 'matchMedia'];
const noTimer = () => 0;
require(path.join(root, 'performer', 'mini.js'));
// The page declares its state with let/const, so the test drives it through an
// exported handle appended to the same script scope.
const run = new Function(...names, script + '\n;return {send, state:()=>state};');
const page = run(window, document, noTimer, () => {}, noTimer, () => {}, noTimer, () => {},
  globalThis.Mini, function Image() {}, { userAgent: 'test' }, { now: () => 0 }, window.getComputedStyle, window.matchMedia);
ok(typeof window.klonkReceive === 'function', 'the page installs its message receiver');
ok(sent.some((m) => m.action === 'ready'), 'the page announces itself with "ready"');

// ---- give it a library: three ambient sounds, none in the mix yet
const ambient = ['rain', 'wind', 'campfire-night'];
const state = {
  muted: false, keyboardOn: true, keys: true, mouse: true, scroll: true, clickSet: '', clickSource: 'quiet',
  patternable: false, patternText: '', patternCustom: false, keyboard: 'quiet', volume: 0.5,
  ambientOn: false, ambientMix: [], ambientVols: {}, desktopOn: true, desktop: 'forest.mov',
  speed: 1, cadence: 20, battery: false, reduceMotion: false, batteryPaused: false,
  presenter: false, specialOnly: false, preview: '', previewName: '', stale: false,
  aerials: { collections: [], active: false }, recentSets: [], recentAmbient: [], recentWallpapers: [],
  catalog: {
    sets: [{ name: 'quiet', title: 'Quiet', about: '', category: 'mechanical', performed: false, clicks: true },
      { name: 'loud', title: 'Loud', about: '', category: 'mechanical', performed: false, clicks: true }],
    ambient: ambient.map((name) => ({ name, category: 'bundled' })),
    wallpapers: [{ name: 'forest.mov', title: 'forest', category: 'personal' }],
    speeds: [{ rate: 1, label: 'Normal' }], cadences: [0, 20], categories: [], aerialCollections: [],
  },
};
window.klonkReceive({ state });

// ---- adding ambient sounds: one row per library sound, each asks for its own sound
const rows = byId.get('ambient-layers').children;
ok(rows.length === ambient.length, 'the mix shows one row per library sound, got ' + rows.length);
const control = (row, type) => find(row, 'input[type=' + type + ']')[0];
sent.length = 0;
for (const row of rows) { const box = control(row, 'checkbox'); ok(box, 'each row has a checkbox'); box.checked = true; fire(box, 'change'); }
ok(sent.length === ambient.length, 'ticking ' + ambient.length + ' sounds sends ' + ambient.length + ' requests, got ' + sent.length);
sent.forEach((m, i) => {
  ok(m.action === 'ambientLayer', 'a ticked row sends ambientLayer');
  ok(m.value && m.value.name === ambient[i] && m.value.on === true, 'row ' + i + ' asks to add ' + ambient[i]);
  ok(Number.isInteger(m.id), 'each request carries an id for its answer');
});
ok(new Set(sent.map((m) => m.id)).size === sent.length, 'each request has its own id');
sent.length = 0;
const slider = control(rows[1], 'range'); slider.value = '30'; fire(slider, 'change');
ok(sent.length === 1 && sent[0].action === 'ambientLayerVolume' && sent[0].value.name === ambient[1] && sent[0].value.volume === 0.3,
  'a row slider sends that sound\'s level');
sent.length = 0;
const box = control(rows[0], 'checkbox'); box.checked = false; fire(box, 'change');
ok(sent.length === 1 && sent[0].value.name === ambient[0] && sent[0].value.on === false, 'unticking a row asks to remove that sound');

// The mix as Klonk reports it back: three sounds in, and the rows show it.
window.klonkReceive({ state: Object.assign({}, state, { catalog: undefined, ambientOn: true, ambientMix: ambient.slice(), ambientVols: { wind: 0.3 } }) });
const shown = byId.get('ambient-layers').children;
ok(shown.length === ambient.length && [...shown].every((row) => control(row, 'checkbox').checked), 'all three sounds show as in the mix');
ok(/3 sounds in the mix/.test(byId.get('ambient-summary').textContent), 'the card says three sounds are in the mix');
ok(byId.get('stale-banner').hidden === true, 'no reload notice while the code is current');
window.klonkReceive({ state: Object.assign({}, page.state(), { stale: true }) });
ok(byId.get('stale-banner').hidden === false, 'a reload notice shows when Klonk changed after it was loaded');

// ---- operate every control and collect each action name the page can send
sent.length = 0;
let fired = 0;
for (const muted of [false, true]) {          // the preview button sends a different action while muted
  window.klonkReceive({ state: Object.assign({}, page.state(), { muted, patternable: true, preview: '' }) });
  for (const el of elements.slice()) {
    for (const type of ['change', 'click', 'input', 'toggle']) {
      try { fired += fire(el, type); } catch (error) { /* a control with nothing to act on in this stand-in */ }
    }
  }
}
window.klonkReceive({ state: Object.assign({}, page.state(), { preview: 'keyboard' }) });
fire(byId.get('preview-keyboard'), 'click');
const actions = new Set(sent.map((m) => m.action));
for (const literal of script.matchAll(/send\('(\w+)'/g)) actions.add(literal[1]);   // names written out in the script
ok(fired > 40, 'controls were operated, got ' + fired);
for (const expected of ['ambientOn', 'ambientLayer', 'ambientLayerVolume', 'keyboardOn', 'desktopOn', 'volume', 'mute',
  'allOn', 'allOff', 'previewKeyboard', 'unmutePreviewKeyboard', 'stopPreview', 'folder', 'reload', 'keys', 'presenter']) {
  ok(actions.has(expected), 'operating the page reaches the "' + expected + '" action');
}

const handled = new Set([...lua.matchAll(/action == "(\w+)"/g)].map((m) => m[1]));
handled.add('thumbnail');                      // answered in the message callback, before the dispatcher
ok(handled.size > 30, 'the dispatcher\'s action names were read from settings.lua');
const unknown = [...actions].filter((name) => !handled.has(name)).sort();
ok(unknown.length === 0, 'the page sends actions settings.lua does not handle: ' + unknown.join(', '));

console.log(`settings action tests: ${checks} passed (${actions.size} page actions, all handled)`);
