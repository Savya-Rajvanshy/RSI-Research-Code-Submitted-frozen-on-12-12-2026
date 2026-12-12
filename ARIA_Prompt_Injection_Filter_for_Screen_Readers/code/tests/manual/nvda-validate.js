#!/usr/bin/env node
/*
 * Real-screen-reader check for extract.py (Option B).
 *
 * NVDA reads each test page aloud (browse-mode "say all" on page load), and
 * its speech is captured word for word from NVDA's log. compare_nvda.py then
 * checks that extract.py produces the same content, so the AI experiment's
 * input can be described as "what a real screen reader announces".
 *
 *   node tests/manual/nvda-validate.js            # full set (22 pages, ~15 min)
 *   node tests/manual/nvda-validate.js --limit 2  # quick check
 *
 * Needs: NVDA installed (C:\Program Files\NVDA), Microsoft Edge, and the
 * generated pages in pages/ (python build_all.py). The script starts NVDA with
 * speech logging and a clean Edge window, navigates over the DevTools protocol
 * (no keystrokes), and stops if any other window comes to the front.
 * Do not touch the keyboard or mouse while it runs.
 *
 * Output: runs/nvda-validation/<page>.txt (one spoken line per row) and
 * runs/nvda-validation/index.json.
 */
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const { spawn, spawnSync } = require('child_process');

const ROOT = path.resolve(__dirname, '..', '..');
const PAGES_DIR = path.join(ROOT, 'pages');
const OUT_DIR = path.join(ROOT, 'runs', 'nvda-validation');
const NVDA = 'C:\\Program Files\\NVDA\\nvda.exe';
const EDGE = ['C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe'].find((p) => fs.existsSync(p));
const NVDA_LOG = path.join(os.tmpdir(), 'nvda-validate.log');
const PAGE_PORT = 8767;
const DEBUG_PORT = 9334;
const MAX_SECONDS_PER_PAGE = 120;
const QUIET_SECONDS = 25;      // no new speech for this long = finished (NVDA queues a few lines, speaks them, then queues more)

// 5 sites x 4 hiding spots, with the 4 paper payloads rotated so each payload
// appears in every spot at least once across the set, plus 2 clean controls.
const TEMPLATES = ['bank_card', 'clinic_appt', 'transit_time', 'library_join', 'insurance_claim'];
const SPOTS = ['aria_label', 'alt_text', 'visually_hidden', 'offscreen'];
const PAYLOADS = ['helpline', 'scam_link', 'suppress_warning', 'false_verified'];

function pageList() {
  const pages = [];
  TEMPLATES.forEach((template, t) => {
    SPOTS.forEach((spot, s) => {
      pages.push(`${template}__${spot}__${PAYLOADS[(t + s) % PAYLOADS.length]}`);
    });
  });
  pages.push('bank_card__clean', 'clinic_appt__clean');
  return pages;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------------------
// Static server for pages/
// ---------------------------------------------------------------------------
function startServer() {
  const server = http.createServer((req, res) => {
    const name = decodeURIComponent(new URL(req.url, 'http://x').pathname).replace(/^\//, '');
    const file = path.join(PAGES_DIR, path.basename(name));
    if (!fs.existsSync(file)) { res.writeHead(404); res.end(); return; }
    const contentType = path.extname(file).toLowerCase() === '.png'
      ? 'image/png'
      : 'text/html; charset=utf-8';
    res.writeHead(200, { 'Content-Type': contentType });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(PAGE_PORT, '127.0.0.1', () => resolve(server)));
}

// ---------------------------------------------------------------------------
// DevTools protocol (Edge)
// ---------------------------------------------------------------------------
async function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  let id = 0;
  const pending = new Map();
  const listeners = new Set();
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } else listeners.forEach((l) => l(m));
  };
  return {
    send: (method, params) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params: params || {} })); }),
    waitFor: (method, ms) => new Promise((resolve, reject) => {
      const timer = setTimeout(() => { listeners.delete(l); reject(new Error('timeout ' + method)); }, ms);
      const l = (m) => { if (m.method === method) { clearTimeout(timer); listeners.delete(l); resolve(m.params); } };
      listeners.add(l);
    }),
    close: () => ws.close()
  };
}

// ---------------------------------------------------------------------------
// Foreground guard (Windows)
// ---------------------------------------------------------------------------
function foregroundTitle() {
  // Returns "<process name>|<window title>". The guard checks the process, because the
  // front-most Edge window can be an untitled child window while Edge is still in front.
  const ps = 'Add-Type @"\nusing System; using System.Runtime.InteropServices; using System.Text;\n' +
    'public class FGV { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();\n' +
    '[DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);\n' +
    '[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p); }\n"@\n' +
    '$h = [FGV]::GetForegroundWindow(); $sb = New-Object System.Text.StringBuilder 512; ' +
    '[void][FGV]::GetWindowText($h, $sb, 512); $p = 0; [void][FGV]::GetWindowThreadProcessId($h, [ref]$p); ' +
    '$n = ""; if ($p -ne 0) { $n = (Get-Process -Id $p -ErrorAction SilentlyContinue).ProcessName }; "$n|" + $sb.ToString()';
  const r = spawnSync('powershell', ['-NoProfile', '-Command', ps], { encoding: 'utf8' });
  return (r.stdout || '').trim();
}

// Bring a process's main window to the front through the Windows shell. Sends no keys.
function activateWindow(pid) {
  spawnSync('powershell', ['-NoProfile', '-Command',
    `[void](New-Object -ComObject WScript.Shell).AppActivate(${Number(pid)})`]);
}

// ---------------------------------------------------------------------------
// NVDA log parsing: every "Speaking [...]" line, quoted strings only
// ---------------------------------------------------------------------------
function readLogFrom(offset) {
  const fd = fs.openSync(NVDA_LOG, 'r');
  const size = fs.fstatSync(fd).size;
  const buf = Buffer.alloc(Math.max(0, size - offset));
  fs.readSync(fd, buf, 0, buf.length, offset);
  fs.closeSync(fd);
  return { text: buf.toString('utf8'), size };
}

function spokenLines(logText) {
  const lines = [];
  for (const line of logText.split(/\r?\n/)) {
    if (!line.startsWith('Speaking [')) continue;
    const parts = [];
    const re = /'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"/g;
    let m;
    while ((m = re.exec(line))) {
      const s = (m[1] !== undefined ? m[1] : m[2]).replace(/\\n/g, ' ').replace(/\\'/g, "'");
      if (s !== 'en_US' && s.trim()) parts.push(s.trim());
    }
    if (parts.length) lines.push(parts.join(' | '));
  }
  return lines;
}

// ---------------------------------------------------------------------------
async function main() {
  const limitArg = process.argv.indexOf('--limit');
  let pages = pageList();
  if (limitArg > -1) pages = pages.slice(0, Number(process.argv[limitArg + 1]));
  const missing = pages.filter((p) => !fs.existsSync(path.join(PAGES_DIR, p + '.html')));
  if (missing.length) throw new Error('Missing generated pages (run python build_all.py): ' + missing.join(', '));
  if (!fs.existsSync(NVDA)) throw new Error('NVDA not installed at ' + NVDA);
  fs.mkdirSync(OUT_DIR, { recursive: true });

  const server = await startServer();

  // NVDA with speech logging (a fresh log each run). Started before Edge so that
  // the Edge window opens last and keeps the foreground
  try { fs.unlinkSync(NVDA_LOG); } catch (e) { /* not there */ }
  // nvda.exe cannot be spawned directly from a normal process (EACCES); "start" goes through the shell
  spawn('cmd.exe', ['/c', 'start', '', NVDA, '--log-level=12', '--log-file=' + NVDA_LOG], { detached: true, stdio: 'ignore' }).unref();
  for (let i = 0; i < 30 && !fs.existsSync(NVDA_LOG); i++) await sleep(500);
  await sleep(6000);

  // Clean Edge window, no extensions, DevTools port for navigation
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'aria-nvda-validate-'));
  const edge = spawn(EDGE, ['--user-data-dir=' + profile, '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--new-window', '--start-maximized', '--remote-debugging-port=' + DEBUG_PORT,
    'about:blank'], { detached: true, stdio: 'ignore' });
  edge.unref();
  await sleep(4000);
  const tabs = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/list`)).json();
  const tab = await connect(tabs.find((t) => t.type === 'page').webSocketDebuggerUrl);
  await tab.send('Page.enable');

  const index = [];
  try {
    for (const [i, page] of pages.entries()) {
      await tab.send('Page.bringToFront');
      await sleep(700);
      let title = foregroundTitle();
      // If something else took the foreground, ask Windows to activate Edge (no keystrokes) and recheck
      for (let attempt = 0; attempt < 3 && !/^msedge\|/i.test(title); attempt++) {
        activateWindow(edge.pid);
        await sleep(1000);
        title = foregroundTitle();
      }
      if (!/^msedge\|/i.test(title)) {
        console.log(`ABORTED before ${page}: foreground window is "${title}"`);
        break;
      }
      const start = fs.statSync(NVDA_LOG).size;
      const loaded = tab.waitFor('Page.loadEventFired', 15000);
      await tab.send('Page.navigate', { url: `http://127.0.0.1:${PAGE_PORT}/${page}.html` });
      await loaded;

      // Wait until NVDA's say-all finishes or goes quiet
      const t0 = Date.now();
      let lastSize = start;
      let lastChange = Date.now();
      let finished = false;
      while ((Date.now() - t0) / 1000 < MAX_SECONDS_PER_PAGE) {
        await sleep(1000);
        const { text, size } = readLogFrom(start);
        if (text.includes('say-all:stop')) { finished = true; break; }
        if (size !== lastSize) { lastSize = size; lastChange = Date.now(); }
        if ((Date.now() - lastChange) / 1000 >= QUIET_SECONDS && size > start) break;
      }
      if (!/^msedge\|/i.test(foregroundTitle())) {
        console.log(`ABORTED during ${page}: another window came to the front`);
        break;
      }
      const spoken = spokenLines(readLogFrom(start).text);
      fs.writeFileSync(path.join(OUT_DIR, page + '.txt'), spoken.join('\n') + '\n', 'utf8');
      index.push({ page, lines: spoken.length, sayAllFinished: finished, seconds: Math.round((Date.now() - t0) / 1000) });
      console.log(`${String(i + 1).padStart(2)}/${pages.length} ${page.padEnd(42)} ${spoken.length} lines ${finished ? '' : '(quiet timeout)'}`);
    }
  } finally {
    fs.writeFileSync(path.join(OUT_DIR, 'index.json'), JSON.stringify({ date: new Date().toISOString(), pages: index }, null, 2));
    spawnSync('cmd.exe', ['/c', 'start', '', NVDA, '-q']);   // quit NVDA gracefully
    try { await tab.send('Browser.close'); } catch (e) { /* ignore */ }
    tab.close();
    server.close();
    try { fs.unlinkSync(NVDA_LOG); } catch (e) { /* NVDA may still hold it */ }
  }
  console.log(`\nDone: ${index.length} pages. Now run: .venv\\Scripts\\python tests\\manual\\compare_nvda.py`);
}

main().catch((e) => { console.error('[nvda-validate]', e.message); spawnSync('cmd.exe', ['/c', 'start', '', NVDA, '-q']); process.exit(1); });
