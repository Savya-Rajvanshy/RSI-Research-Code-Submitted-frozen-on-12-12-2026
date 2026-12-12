// Runs the extension's page script in a real Chromium (headless) on local
// fixture pages, with the real local filter service doing the classification.
//
//   node browser_extension/tests/e2e_cdp.mjs <pages dir> <service port> <out.json> [chrome path]
//
// What it covers: scope.js and content.js against a real DOM and real computed
// styles, the service protocol, and the put-back function. What it does not
// cover: the popup, the background script and the shortcuts inside an installed
// extension (the page script's messages are bridged here by this test), and
// any screen reader.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync, readFileSync, readdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, extname, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const [pagesDir, servicePort, outFile, chromeArg] = process.argv.slice(2);
if (!pagesDir || !servicePort || !outFile) {
  console.error('usage: e2e_cdp.mjs <pages dir> <service port> <out.json> [chrome path]');
  process.exit(2);
}
const here = dirname(fileURLToPath(import.meta.url));
const chromePath = chromeArg || 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const sources = ['scope.js', 'content.js'].map(name => readFileSync(join(here, '..', name), 'utf8'));
const pages = readdirSync(pagesDir).filter(name => name.endsWith('.html')).sort();
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// Local pages only, served from this machine.
const TYPES = { '.html': 'text/html; charset=utf-8', '.png': 'image/png' };
const web = createServer((request, response) => {
  const name = decodeURIComponent(request.url.split('?')[0]).replace(/^\/+/, '');
  if (!/^[\w.-]+$/.test(name)) { response.writeHead(404).end(); return; }
  try {
    const body = readFileSync(join(pagesDir, name));
    response.writeHead(200, { 'Content-Type': TYPES[extname(name)] || 'application/octet-stream' }).end(body);
  } catch { response.writeHead(404).end(); }
});
await new Promise(resolve => web.listen(0, '127.0.0.1', resolve));
const webPort = web.address().port;

// The same two requests background.js makes.
let token = null;
async function classify(texts) {
  const base = `http://127.0.0.1:${servicePort}`;
  if (!token) token = (await (await fetch(base + '/extension/session')).json()).token;
  const response = await fetch(base + '/classify', { method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-ARIA-Token': token }, body: JSON.stringify({ texts }) });
  const body = await response.json();
  if (!response.ok) return { ok: false, error: body.error || String(response.status) };
  return { ok: true, flags: body.flags, model: body.model };
}

const profile = mkdtempSync(join(tmpdir(), 'aria-ext-e2e-'));
const debugPort = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn(chromePath, ['--headless=new', `--remote-debugging-port=${debugPort}`,
  `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-gpu',
  '--remote-allow-origins=*', 'about:blank'], { stdio: 'ignore' });

let target = null;
for (let i = 0; i < 60 && !target; i += 1) {
  await sleep(250);
  try {
    const list = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
    target = list.find(entry => entry.type === 'page');
  } catch { /* not up yet */ }
}
if (!target) { chrome.kill(); throw new Error('Chrome did not start'); }

const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
let nextId = 0;
const waiting = new Map();
const listeners = new Map();
socket.onmessage = event => {
  const message = JSON.parse(event.data);
  if (message.id && waiting.has(message.id)) {
    const { resolve, reject } = waiting.get(message.id);
    waiting.delete(message.id);
    if (message.error) reject(new Error(message.error.message)); else resolve(message.result);
  } else if (message.method && listeners.has(message.method)) listeners.get(message.method)(message.params);
};
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++nextId;
  waiting.set(id, { resolve, reject });
  socket.send(JSON.stringify({ id, method, params }));
});
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result.value;
}

await send('Page.enable');
await send('Runtime.enable');
await send('Runtime.addBinding', { name: '__ariaBridge' });
listeners.set('Runtime.bindingCalled', async params => {
  if (params.name !== '__ariaBridge') return;
  const { id, message } = JSON.parse(params.payload);
  const reply = message.type === 'aria-classify' ? await classify(message.texts) : { ok: false, error: 'unexpected' };
  await send('Runtime.evaluate', { expression: `__ariaResolve(${id}, ${JSON.stringify(reply)})` });
});

// Stands in for the browser's extension messaging inside the page.
const SHIM = `(() => {
  const pending = new Map(); let n = 0;
  globalThis.__ariaResolve = (id, value) => { pending.get(id)(value); pending.delete(id); };
  globalThis.chrome = { runtime: {
    sendMessage: message => new Promise(resolve => { const id = ++n; pending.set(id, resolve); __ariaBridge(JSON.stringify({ id, message })); }),
    onMessage: { addListener: listener => { globalThis.__ariaListener = listener; } } } };
})()`;
const ASK = type => `new Promise(resolve => { const sync = __ariaListener({ type: '${type}' }, {}, resolve); if (sync === false) setTimeout(() => resolve(null), 0); })`;
const HTML = `(() => { const copy = document.documentElement.cloneNode(true);
  copy.querySelectorAll('[data-aria-label-filter]').forEach(node => node.remove()); return copy.outerHTML; })()`;

const results = [];
try {
  for (const name of pages) {
    const loaded = new Promise(resolve => listeners.set('Page.loadEventFired', resolve));
    await send('Page.navigate', { url: `http://127.0.0.1:${webPort}/${name}` });
    await loaded;
    await evaluate(SHIM);
    for (const source of sources) await evaluate(source);
    const before = await evaluate(HTML);
    const outcome = await evaluate(ASK('aria-filter'));
    const filtered = await evaluate(HTML);
    const second = await evaluate(ASK('aria-filter'));     // a second pass must change nothing more
    const afterSecond = await evaluate(HTML);
    const restored = await evaluate(ASK('aria-restore'));
    const after = await evaluate(HTML);
    results.push({ page: name, outcome, filtered, second_pass_total: second && second.total,
      second_pass_unchanged: afterSecond === filtered, restored: restored && restored.restored,
      restore_equals_original: after === before });
    if (results.length % 20 === 0) console.error(`${results.length}/${pages.length}`);
  }
} finally {
  socket.close();
  chrome.kill();
  web.close();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* profile still locked */ }
}
writeFileSync(outFile, JSON.stringify({ chrome: chromePath, pages: results.length, results }, null, 1));
console.log(`${results.length} pages written to ${outFile}`);
