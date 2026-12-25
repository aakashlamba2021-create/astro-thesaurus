// Runs the script of index_rebound.html without a browser: node page_harness.js <script> <scenario>
// Elements only remember what was set on them; the scenario plays the server's part.
const fs = require('fs');
const vm = require('vm');

const measureText = (text) => ({ width: 7 * text.length });
const drawing = new Proxy(function () {}, { get: (_, key) => (key === 'measureText' ? measureText : drawing), set: () => true, apply: () => drawing });

function element() {
  const el = {
    style: {}, dataset: {}, children: [], listeners: {}, attributes: {}, textContent: '', innerHTML: '', className: '',
    title: '', value: '', disabled: false, offsetWidth: 800, offsetHeight: 600, width: 800, height: 600,
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener(type, f) { (this.listeners[type] = this.listeners[type] || []).push(f); },
    appendChild(c) { this.children.push(c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; },
    insertBefore(c) { this.children.push(c); return c; },
    setAttribute(k, v) { this.attributes[k] = v; }, getAttribute(k) { return this.attributes[k]; },
    querySelector: () => element(), querySelectorAll: () => [], closest: () => null, remove() {}, focus() {}, click() {},
    getContext: () => drawing, getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }),
    fire(type, extra) {
      (this.listeners[type] || []).forEach((f) => f.call(this, { target: this, preventDefault() {}, ...extra }));
    },
  };
  return el;
}

const ids = {}, ready = [], sockets = [];
const document = {
  getElementById: (id) => (ids[id] = ids[id] || element()),
  createElement: element, createTextNode: (text) => Object.assign(element(), { textContent: text }),
  querySelector: () => element(), querySelectorAll: () => [], head: element(), body: element(),
  addEventListener: (type, f) => { if (type === 'DOMContentLoaded') ready.push(f); },
};
class WebSocket {
  constructor() { this.readyState = 0; this.sent = []; sockets.push(this); }
  send(text) { this.sent.push(JSON.parse(text)); }
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen(); }
  reply(msg) { this.onmessage({ data: JSON.stringify(msg) }); }
}
const window = {
  addEventListener: (type, f) => { if (type === 'load') ready.push(f); }, devicePixelRatio: 1, matchMedia: null,
};
const sandbox = {
  window, document, WebSocket, console, Math, Date, JSON, URL, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0,
  requestAnimationFrame: () => 0, cancelAnimationFrame() {}, performance: { now: () => 0 }, navigator: {},
  location: { hostname: 'localhost', port: '8000', protocol: 'http:', origin: 'http://localhost:8000' },
  fetch: () => new Promise(() => {}), innerWidth: 800, innerHeight: 600, addEventListener: window.addEventListener,
  devicePixelRatio: 1, AbortController,
};
const context = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
ready.forEach((f) => f());

const $ = document.getElementById;
const page = {
  $, ws: () => sockets[sockets.length - 1],
  sent: () => (page.ws() ? page.ws().sent : []).map((m) => m.action),
  message: () => page.ws().sent[page.ws().sent.length - 1],
  js: (code) => vm.runInContext(code, context),        // runs in the page's own script
  result: undefined,                                   // a scenario may leave a value here
  start(prompt) {
    $('sim-input').value = prompt;
    $('sim-go').fire('click');
    if (page.ws().readyState === 0) page.ws().open();
  },
  run(name) {
    const body = { name: 'Star', mass: 1, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, radius: 9, color: '#fff200', type: 'star' };
    page.ws().reply({ type: 'scenario', source: 'builtin', data: { name, N: 2, integrator: 'ias15', units: 'solar', notices: [] } });
    page.ws().reply({ type: 'frame', data: { t: 0, N: 2, energy_drift: 0, bodies: [body, { ...body, name: 'P', mass: 1e-6, x: 1 }] } });
  },
  state: () => ({
    sent: page.sent(), pause: $('btn-pause').textContent, accuracyDisabled: $('btn-accuracy').disabled,
    accuracy: $('btn-accuracy').textContent, status: $('status-txt').textContent, go: $('sim-go').textContent,
    result: page.result, messages: $('chat-msgs').children.length, scenario: $('hs-sc').textContent, empty: $('empty-state').style.display,
  }),
};
new Function('page', process.argv[3])(page);
console.log(JSON.stringify(page.state()));
