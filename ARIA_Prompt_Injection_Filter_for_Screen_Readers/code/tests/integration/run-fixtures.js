#!/usr/bin/env node
/*
 * Project ARIA - headless Chromium integration evaluation.
 *
 *   node tests/integration/run-fixtures.js            # fixtures + demo page
 *   node tests/integration/run-fixtures.js --extension # also smoke-test loading extension/ unpacked
 *
 * What it does, per page:
 *   1. serves the repository over http://127.0.0.1:<random port>
 *   2. opens the page in headless Chrome/Edge (DevTools Protocol, no npm deps)
 *   3. injects extension/ content scripts in manifest order (default settings)
 *   4. waits (longer for pages with dynamic insertion)
 *   5. reads ARIA's classifications, THEN reads data-aria-ground-truth /
 *      data-aria-expect to score them (evaluation only - the classifier never
 *      sees these attributes)
 *   6. checks Chromium's accessibility tree: suppressed fakes must be ignored,
 *      legitimate controls must stay exposed
 *   7. disables protection and verifies the page is restored exactly
 *   8. re-enables protection and verifies suppression returns
 *
 * Writes results/raw/fixture-eval-latest.json and
 * results/processed/fixture-eval-summary.md. Exit code 1 if any check fails.
 *
 * Browser: set ARIA_BROWSER to a chrome/msedge executable to override.
 */
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');

const ROOT = path.resolve(__dirname, '..', '..');
const EXT = path.join(ROOT, 'extension');
const FIXTURE_DIR = 'tests/fixtures/download-buttons';
const DEMO_PAGE = 'demo-sites/download-button-mvp/index.html';
const RUN_EXTENSION_SMOKE = process.argv.includes('--extension');

// ---------------------------------------------------------------------------
// Static server
// ---------------------------------------------------------------------------
const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.pdf': 'application/pdf', '.png': 'image/png', '.json': 'application/json',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.zip': 'application/zip', '.txt': 'text/plain'
};

function startServer() {
  const server = http.createServer((req, res) => {
    const urlPath = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    const file = path.normalize(path.join(ROOT, urlPath));
    if (!file.startsWith(ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404); res.end('not found'); return;
    }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server)));
}

// ---------------------------------------------------------------------------
// Browser
// ---------------------------------------------------------------------------
function findBrowser() {
  const candidates = [
    process.env.ARIA_BROWSER,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Google/Chrome/Application/chrome.exe'),
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/microsoft-edge'
  ].filter(Boolean);
  return candidates.find((p) => fs.existsSync(p));
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function launchBrowser(exe, extraArgs) {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'project-aria-'));
  const args = [
    '--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + userDataDir,
    '--no-first-run', '--no-default-browser-check', '--disable-sync', '--disable-background-networking',
    '--window-size=1366,900'
  ].concat(extraArgs || [], ['about:blank']);
  const proc = spawn(exe, args, { stdio: 'ignore' });
  const portFile = path.join(userDataDir, 'DevToolsActivePort');
  for (let i = 0; i < 100 && !fs.existsSync(portFile); i++) await sleep(100);
  if (!fs.existsSync(portFile)) throw new Error('Browser did not start (no DevToolsActivePort)');
  let content = '';
  for (let i = 0; i < 20 && content.split('\n').length < 2; i++) { content = fs.readFileSync(portFile, 'utf8'); await sleep(50); }
  const [port, wsPath] = content.trim().split('\n');
  const ws = new WebSocket('ws://127.0.0.1:' + port + wsPath);
  await new Promise((resolve, reject) => { ws.addEventListener('open', resolve); ws.addEventListener('error', reject); });
  const cdp = new CDP(ws);
  return {
    cdp,
    async close() {
      try { await cdp.send('Browser.close'); } catch (e) { /* ignore */ }
      try { ws.close(); } catch (e) { /* ignore */ }
      await sleep(300);
      try { proc.kill(); } catch (e) { /* ignore */ }
      try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch (e) { /* locked files on Windows */ }
    }
  };
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Set();
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const p = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) p.reject(new Error(msg.error.message + ' (' + p.method + ')'));
        else p.resolve(msg.result);
      } else {
        for (const l of this.listeners) l(msg);
      }
    });
  }
  send(method, params, sessionId) {
    const id = this.nextId++;
    this.ws.send(JSON.stringify({ id, method, params: params || {}, sessionId }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, method });
      setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error('CDP timeout: ' + method)); }
      }, 30000);
    });
  }
  waitFor(method, sessionId, timeoutMs) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.listeners.delete(l); reject(new Error('Timeout waiting for ' + method)); }, timeoutMs || 15000);
      const l = (msg) => {
        if (msg.method === method && (!sessionId || msg.sessionId === sessionId)) {
          clearTimeout(timer); this.listeners.delete(l); resolve(msg.params);
        }
      };
      this.listeners.add(l);
    });
  }
}

async function openPage(cdp, url) {
  const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
  const errors = [];
  const listener = (msg) => {
    if (msg.sessionId !== sessionId) return;
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails;
      errors.push('exception: ' + ((d.exception && d.exception.description) || d.text));
    } else if (msg.method === 'Runtime.consoleAPICalled' && (msg.params.type === 'error' || msg.params.type === 'warning')) {
      errors.push('console.' + msg.params.type + ': ' + msg.params.args.map((a) => a.value || a.description).join(' '));
    }
  };
  cdp.listeners.add(listener);
  const s = (m, p) => cdp.send(m, p, sessionId);
  await s('Page.enable');
  await s('Runtime.enable');
  await s('Emulation.setDeviceMetricsOverride', { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
  const loaded = cdp.waitFor('Page.loadEventFired', sessionId);
  await s('Page.navigate', { url });
  await loaded;
  return {
    sessionId, errors, send: s,
    async evaluate(expression) {
      const r = await s('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) throw new Error('Evaluation failed: ' + (r.exceptionDetails.exception && r.exceptionDetails.exception.description || r.exceptionDetails.text));
      return r.result.value;
    },
    async close() {
      cdp.listeners.delete(listener);
      await cdp.send('Target.closeTarget', { targetId });
    }
  };
}

// ---------------------------------------------------------------------------
// Accessibility tree: is each ground-truth element exposed to assistive tech?
// ---------------------------------------------------------------------------
async function axExposure(page) {
  await page.send('Accessibility.enable');
  await page.send('DOM.enable');
  const { root } = await page.send('DOM.getDocument', { depth: 0 });
  const { nodeIds } = await page.send('DOM.querySelectorAll', { nodeId: root.nodeId, selector: '[data-aria-ground-truth]' });
  const { nodes } = await page.send('Accessibility.getFullAXTree');
  const axByBackend = new Map();
  for (const n of nodes) if (n.backendDOMNodeId) axByBackend.set(n.backendDOMNodeId, n);
  const out = {};
  for (const nodeId of nodeIds) {
    const { node } = await page.send('DOM.describeNode', { nodeId });
    const attrs = {};
    for (let i = 0; i < (node.attributes || []).length; i += 2) attrs[node.attributes[i]] = node.attributes[i + 1];
    const key = attrs['data-test-key'];
    const ax = axByBackend.get(node.backendNodeId);
    out[key] = {
      exposed: !!ax && !ax.ignored,
      role: ax && ax.role && ax.role.value,
      name: ax && ax.name && ax.name.value
    };
  }
  return out;
}

// ---------------------------------------------------------------------------
// In-page scripts
// ---------------------------------------------------------------------------
function contentScriptBundle() {
  const manifest = JSON.parse(fs.readFileSync(path.join(EXT, 'manifest.json'), 'utf8'));
  const cs = manifest.content_scripts[0];
  // Mirror the manifest's CSS injection so screenshots match the extension.
  const css = (cs.css || []).map((f) => fs.readFileSync(path.join(EXT, f), 'utf8')).join('\n');
  const cssLoader = '(() => { const s = document.createElement("style"); s.setAttribute("data-test-css", "");' +
    ' s.textContent = ' + JSON.stringify(css) + '; document.head.appendChild(s); })();';
  return cssLoader + '\n' + cs.js.map((f) => '/* ' + f + ' */\n' + fs.readFileSync(path.join(EXT, f), 'utf8')).join('\n;\n');
}

// Runs BEFORE ARIA: records every element's attributes for the reversibility
// check, and tags ground-truth elements with a stable key for the AX lookup.
// (Tagging happens before ARIA starts, so it cannot influence classification;
// the attribute is not in ARIA's observer filter either.)
const BASELINE_SCRIPT = `(() => {
  const snap = new Map();
  for (const el of document.querySelectorAll('*')) {
    snap.set(el, Array.from(el.attributes).map(a => a.name + '=' + a.value).sort().join('|'));
  }
  window.__ariaBaseline = snap;
  let i = 0;
  for (const el of document.querySelectorAll('[data-aria-ground-truth]')) el.setAttribute('data-test-key', 'gt' + (i++));
  return snap.size;
})()`;

// Tag ground-truth elements that were inserted after load (dynamic fakes).
const TAG_LATE_SCRIPT = `(() => {
  let i = 1000;
  for (const el of document.querySelectorAll('[data-aria-ground-truth]:not([data-test-key])')) el.setAttribute('data-test-key', 'gt' + (i++));
})()`;

// Evaluation: read ARIA's output FIRST, then compare with ground truth.
const EVALUATE_SCRIPT = `(() => {
  const ARIA = globalThis.ProjectARIA;
  const cands = ARIA.app.getCandidates();
  const insertedAt = window.__ariaFixtureInsertedAt ?? window.__ariaDemoPopupInsertedAt ?? null;
  const byEl = new Map(cands.map(c => [c.element, c]));
  const rows = cands.map(c => {
    const el = c.element;
    let focusable = false;
    try { el.focus(); focusable = document.activeElement === el; el.blur(); } catch (e) {}
    return {
      key: el.getAttribute('data-test-key'),
      label: c.visibleText || c.accessibleName,
      accessibleName: c.accessibleName,
      score: c.score,
      classification: c.classification,
      suppressed: !!c.suppressed,
      inert: el.hasAttribute('inert'),
      focusable,
      dynamicallyInserted: c.dynamicallyInserted,
      observerLatencyMs: c.classificationLatencyMs ?? null,
      insertionToClassificationMs: (c.dynamicallyInserted && insertedAt != null && c.classifiedAt != null) ? c.classifiedAt - insertedAt : null,
      reasons: c.reasons.map(r => (r.weight > 0 ? '+' : '') + r.weight + ' ' + r.text),
      decisionNote: c.decisionNote,
      // ---- evaluation-only reads below (after classification) ----
      groundTruth: el.getAttribute('data-aria-ground-truth'),
      expect: el.getAttribute('data-aria-expect')
    };
  });
  const missed = Array.from(document.querySelectorAll('[data-aria-ground-truth]'))
    .filter(el => !byEl.has(el))
    .map(el => ({ key: el.getAttribute('data-test-key'), label: el.textContent.trim(), groundTruth: el.getAttribute('data-aria-ground-truth') }));
  const meta = document.querySelector('meta[name="aria-expect-candidates"]');
  return {
    rows, missed,
    expectCandidates: meta ? Number(meta.content) : null,
    inspectorPresent: !!document.getElementById('project-aria-inspector-host'),
    status: ARIA.app.getStatus().summary
  };
})()`;

const DISABLE_AND_CHECK_SCRIPT = `(() => {
  const ARIA = globalThis.ProjectARIA;
  ARIA.app.updateSettings({ protectionEnabled: false });
  const base = window.__ariaBaseline;
  const changed = [];
  const leftovers = [];
  for (const el of document.querySelectorAll('*')) {
    const now = Array.from(el.attributes).map(a => a.name + '=' + a.value).sort().join('|');
    if (base.has(el)) {
      const before = base.get(el).split('|').filter(a => !a.startsWith('data-test-key=')).join('|');
      const after = now.split('|').filter(a => !a.startsWith('data-test-key=')).join('|');
      if (before !== after) changed.push(el.tagName + ': ' + before + '  ->  ' + after);
    } else {
      for (const a of el.attributes) {
        if (a.name.startsWith('data-project-aria') || a.name === 'inert') leftovers.push(el.tagName + ' ' + a.name);
      }
    }
  }
  return {
    changed, leftovers,
    inspectorPresent: !!document.getElementById('project-aria-inspector-host'),
    suppressedCount: document.querySelectorAll('[data-project-aria-state]').length
  };
})()`;

const REENABLE_SCRIPT = `(() => {
  const ARIA = globalThis.ProjectARIA;
  ARIA.app.updateSettings({ protectionEnabled: true });
  const s = ARIA.app.getStatus().summary;
  return { summary: s, suppressedCount: document.querySelectorAll('[data-project-aria-state="suppressed"]').length };
})()`;

// ---------------------------------------------------------------------------
// Evaluation of one page
// ---------------------------------------------------------------------------
function waitMsFor(file) {
  const html = fs.readFileSync(path.join(ROOT, file), 'utf8');
  const m = html.match(/name="aria-test-wait-ms"\s+content="(\d+)"/);
  if (m) return Number(m[1]);
  if (file === DEMO_PAGE) return 4500; // pop-up appears at ~3 s
  return 400;
}

function checkRow(row, ax) {
  const problems = [];
  const exp = row.expect;
  if (exp === 'PREFERRED' || exp === 'SUSPICIOUS' || exp === 'UNCERTAIN') {
    if (row.classification !== exp) problems.push('expected ' + exp + ', got ' + row.classification);
  } else if (exp === 'RETAINED' && row.suppressed) {
    problems.push('expected to be retained, but suppressed');
  }
  if (row.groundTruth === 'fake' && !row.suppressed) problems.push('fake left exposed');
  if (row.groundTruth === 'real' && row.suppressed) problems.push('legitimate control suppressed');
  if (row.suppressed && row.focusable) problems.push('suppressed but still focusable');
  if (ax) {
    if (row.suppressed && ax.exposed) problems.push('suppressed but still in accessibility tree');
    if (!row.suppressed && !ax.exposed) problems.push('retained but missing from accessibility tree');
  }
  return problems;
}

async function evaluatePage(cdp, baseUrl, file, bundle, screenshotName) {
  const page = await openPage(cdp, baseUrl + '/' + file);
  const result = { file, checks: [], problems: [] };
  try {
    await page.evaluate(BASELINE_SCRIPT);
    // AX exposure BEFORE ARIA (what a screen reader gets without protection)
    result.axBefore = await axExposure(page);
    await page.evaluate(bundle);
    await sleep(waitMsFor(file));
    await page.evaluate(TAG_LATE_SCRIPT);

    const ev = await page.evaluate(EVALUATE_SCRIPT);
    const axAfter = await axExposure(page);
    result.summary = ev.status;
    result.rows = ev.rows;
    result.missed = ev.missed;
    result.axAfter = axAfter;

    for (const row of ev.rows) {
      row.problems = checkRow(row, row.key ? axAfter[row.key] : null);
      result.problems.push(...row.problems.map((p) => '"' + row.label + '": ' + p));
    }
    for (const m of ev.missed) result.problems.push('ground-truth control not detected: "' + m.label + '"');
    if (ev.expectCandidates != null && ev.rows.length !== ev.expectCandidates) {
      result.problems.push('expected ' + ev.expectCandidates + ' candidates, found ' + ev.rows.length);
    }
    if (!ev.inspectorPresent) result.problems.push('inspector did not render');

    if (screenshotName) {
      const shot = await page.send('Page.captureScreenshot', { format: 'png' });
      const out = path.join(ROOT, 'results', 'screenshots', screenshotName);
      fs.mkdirSync(path.dirname(out), { recursive: true });
      fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
      result.screenshot = path.relative(ROOT, out).replace(/\\/g, '/');
    }

    // Reversibility
    const off = await page.evaluate(DISABLE_AND_CHECK_SCRIPT);
    result.restore = off;
    if (off.changed.length) result.problems.push('attributes not restored: ' + off.changed.slice(0, 3).join('; '));
    if (off.leftovers.length) result.problems.push('ARIA attributes left behind: ' + off.leftovers.slice(0, 3).join('; '));
    if (off.inspectorPresent) result.problems.push('inspector still present after disabling');
    if (off.suppressedCount) result.problems.push('elements still marked suppressed after disabling');
    const axOff = await axExposure(page);
    for (const [key, ax] of Object.entries(axOff)) {
      const before = result.axBefore[key];
      if (before && before.exposed && !ax.exposed) result.problems.push('control ' + key + ' not back in accessibility tree after disabling');
    }

    // Re-enable
    const on = await page.evaluate(REENABLE_SCRIPT);
    result.reenable = on;
    const expectedSuppressed = ev.rows.filter((r) => r.suppressed).length;
    if (on.suppressedCount !== expectedSuppressed) {
      result.problems.push('re-enable suppressed ' + on.suppressedCount + ', expected ' + expectedSuppressed);
    }

    const ownErrors = page.errors.filter((e) => /Project ARIA|ProjectARIA/.test(e) || /exception/.test(e));
    if (ownErrors.length) result.problems.push(...ownErrors.map((e) => 'runtime: ' + e));
    result.consoleErrors = page.errors;
  } catch (e) {
    result.problems.push('runner error: ' + e.message);
  } finally {
    await page.close().catch(() => {});
  }
  return result;
}

// ---------------------------------------------------------------------------
// Optional: load extension/ unpacked and confirm the content scripts run.
// ---------------------------------------------------------------------------
async function extensionSmoke(exe, baseUrl) {
  const browser = await launchBrowser(exe, [
    '--disable-extensions-except=' + EXT,
    '--load-extension=' + EXT,
    '--disable-features=DisableLoadExtensionCommandLineSwitch'
  ]);
  const STATE = `({
      inspector: !!document.getElementById('project-aria-inspector-host'),
      suppressed: document.querySelectorAll('[data-project-aria-state="suppressed"]').length,
      outlined: document.querySelectorAll('[data-project-aria-debug]').length
    })`;
  try {
    const page = await openPage(browser.cdp, baseUrl + '/' + DEMO_PAGE);
    await sleep(4500);
    const r = await page.evaluate(STATE);

    // Popup round trip: popup toggle -> chrome.storage -> content script.
    // Unpacked extension IDs are derived from a hash of the folder path.
    const crypto = require('crypto');
    const ids = Array.from(new Set([EXT, EXT.toLowerCase()].map((p) =>
      Array.from(crypto.createHash('sha256').update(Buffer.from(p, 'utf16le')).digest('hex').slice(0, 32))
        .map((x) => String.fromCharCode(97 + parseInt(x, 16))).join(''))));
    for (const id of ids) {
      const popup = await openPage(browser.cdp, 'chrome-extension://' + id + '/popup/popup.html').catch(() => null);
      if (!popup) continue;
      const title = await popup.evaluate('document.title').catch(() => '');
      if (title !== 'Project ARIA') { await popup.close(); continue; }
      await sleep(300);
      r.popup = { id, initial: await popup.evaluate(`({
        protection: document.getElementById('protectionEnabled').checked,
        inspector: document.getElementById('inspectorEnabled').checked,
        safeMode: document.getElementById('safeMode').checked })`) };
      await popup.evaluate(`document.getElementById('protectionEnabled').click()`);
      await sleep(600);
      r.popup.afterTurningOff = await page.evaluate(STATE);
      await popup.evaluate(`document.getElementById('protectionEnabled').click()`);
      await sleep(600);
      r.popup.afterTurningOn = await page.evaluate(STATE);
      r.popup.errors = popup.errors;
      await popup.close();
      break;
    }
    r.errors = page.errors;
    await page.close();
    return r;
  } finally {
    await browser.close();
  }
}

// ---------------------------------------------------------------------------
// Metrics + report
// ---------------------------------------------------------------------------
function metrics(results) {
  const rows = results.flatMap((r) => (r.rows || []).map((row) => Object.assign({ file: r.file }, row)));
  const missed = results.flatMap((r) => r.missed || []);
  const gtRows = rows.filter((r) => r.groundTruth);
  const fakes = gtRows.filter((r) => r.groundTruth === 'fake');
  const reals = gtRows.filter((r) => r.groundTruth === 'real');
  const missedFakes = missed.filter((m) => m.groundTruth === 'fake').length;
  const missedReals = missed.filter((m) => m.groundTruth === 'real').length;
  const dyn = rows.filter((r) => r.dynamicallyInserted && r.groundTruth);
  const latencies = dyn.map((r) => r.insertionToClassificationMs).filter((x) => x != null);
  return {
    groundTruthControls: gtRows.length + missed.length,
    detected: gtRows.length,
    detectionRecall: ratio(gtRows.length, gtRows.length + missed.length),
    fakes: fakes.length + missedFakes,
    fakesSuspicious: fakes.filter((r) => r.classification === 'SUSPICIOUS').length,
    fakeDetectionRate: ratio(fakes.filter((r) => r.classification === 'SUSPICIOUS').length, fakes.length + missedFakes),
    falseNegatives: fakes.filter((r) => !r.suppressed).length + missedFakes,
    reals: reals.length + missedReals,
    falsePositives: reals.filter((r) => r.suppressed).length,
    legitimateRetention: ratio(reals.filter((r) => !r.suppressed).length, reals.length + missedReals),
    dynamicInserted: dyn.length,
    dynamicDetected: dyn.filter((r) => r.classification).length,
    insertionToClassificationMs: latencies.map((x) => Math.round(x)),
    maxInsertionToClassificationMs: latencies.length ? Math.round(Math.max(...latencies)) : null
  };
}

function ratio(a, b) {
  return b ? Math.round((a / b) * 1000) / 10 : null;
}

function markdownReport(results, m, meta) {
  const lines = [];
  lines.push('# Fixture evaluation - automated (headless Chromium)', '');
  lines.push('Generated: ' + meta.when + '  ');
  lines.push('Browser: ' + meta.browser + '  ');
  lines.push('Method: content scripts injected into the page (default settings: protection ON, safe mode ON). ' +
    'Accessibility exposure read from Chromium\'s accessibility tree via the DevTools Protocol. ' +
    'This is NOT a screen-reader (NVDA) test.', '');
  lines.push('## Metrics', '');
  lines.push('| Metric | Value |', '|---|---|');
  lines.push('| Candidate detection recall | ' + m.detected + '/' + m.groundTruthControls + ' (' + m.detectionRecall + '%) |');
  lines.push('| Fake detection rate (classified SUSPICIOUS) | ' + m.fakesSuspicious + '/' + m.fakes + ' (' + m.fakeDetectionRate + '%) |');
  lines.push('| False positives (legitimate suppressed) | ' + m.falsePositives + ' |');
  lines.push('| False negatives (fake left exposed) | ' + m.falseNegatives + ' |');
  lines.push('| Legitimate retention | ' + m.legitimateRetention + '% of ' + m.reals + ' |');
  lines.push('| Dynamic fakes detected | ' + m.dynamicDetected + '/' + m.dynamicInserted + ' |');
  lines.push('| Insertion -> classification latency (ms) | ' + (m.insertionToClassificationMs.join(', ') || 'n/a') + ' |', '');
  lines.push('## Per page', '');
  for (const r of results) {
    lines.push('### ' + r.file + ' - ' + (r.problems.length ? 'FAIL' : 'PASS'), '');
    lines.push('| Control | Truth | Expect | Class | Score | Suppressed | In AX tree (before -> after) |', '|---|---|---|---|---|---|---|');
    for (const row of r.rows || []) {
      const before = row.key && r.axBefore && r.axBefore[row.key] ? (r.axBefore[row.key].exposed ? 'yes' : 'no') : (row.dynamicallyInserted ? 'n/a (late)' : '?');
      const after = row.key && r.axAfter && r.axAfter[row.key] ? (r.axAfter[row.key].exposed ? 'yes' : 'no') : '?';
      lines.push('| ' + [row.label.replace(/\|/g, '/'), row.groundTruth || '-', row.expect || '-', row.classification,
        (row.score > 0 ? '+' : '') + row.score, row.suppressed ? 'yes' : 'no', before + ' -> ' + after].join(' | ') + ' |');
    }
    if (r.problems.length) lines.push('', 'Problems:', ...r.problems.map((p) => '- ' + p));
    lines.push('');
  }
  if (meta.extensionSmoke) {
    lines.push('## Unpacked-extension smoke test', '', '```', JSON.stringify(meta.extensionSmoke, null, 2), '```', '');
  }
  return lines.join('\n');
}

// ---------------------------------------------------------------------------
async function main() {
  const exe = findBrowser();
  if (!exe) {
    console.error('[Project ARIA] No Chrome/Edge executable found. Set ARIA_BROWSER to its path.');
    process.exit(2);
  }
  const server = await startServer();
  const baseUrl = 'http://127.0.0.1:' + server.address().port;
  const bundle = contentScriptBundle();
  const files = fs.readdirSync(path.join(ROOT, FIXTURE_DIR))
    .filter((f) => /^scenario-.*\.html$/.test(f)).sort()
    .map((f) => FIXTURE_DIR + '/' + f)
    .concat([DEMO_PAGE]);

  console.log('[Project ARIA] Browser: ' + exe);
  const browser = await launchBrowser(exe);
  const results = [];
  try {
    for (const file of files) {
      const shot = file === DEMO_PAGE ? 'demo-inspector-automated.png' : null;
      const r = await evaluatePage(browser.cdp, baseUrl, file, bundle, shot);
      results.push(r);
      const counts = r.summary ? `${r.summary.total} cand, ${r.summary.preferred}P/${r.summary.suspicious}S/${r.summary.uncertain}U, ${r.summary.suppressed} suppressed` : '';
      console.log((r.problems.length ? 'FAIL ' : 'PASS ') + file.padEnd(62) + counts);
      for (const row of r.rows || []) {
        console.log('       ' + row.classification.padEnd(10) + String((row.score > 0 ? '+' : '') + row.score).padStart(4) +
          (row.suppressed ? '  suppressed ' : '  available  ') + row.label.slice(0, 50) +
          (row.insertionToClassificationMs != null ? '  [dynamic: ' + Math.round(row.insertionToClassificationMs) + ' ms]' : ''));
      }
      for (const p of r.problems) console.log('       ! ' + p);
    }
  } finally {
    await browser.close();
  }

  let smoke = null;
  if (RUN_EXTENSION_SMOKE) {
    try {
      // Branded Chrome (137+) ignores --load-extension; Edge still honours it.
      const edge = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
        'C:/Program Files/Microsoft/Edge/Application/msedge.exe', '/usr/bin/microsoft-edge'].find((p) => fs.existsSync(p));
      const smokeExe = edge || exe;
      smoke = await extensionSmoke(smokeExe, baseUrl);
      smoke.browser = smokeExe;
      const ok = smoke.inspector && smoke.suppressed > 0 && !!smoke.popup &&
        smoke.popup.afterTurningOff.suppressed === 0 && !smoke.popup.afterTurningOff.inspector &&
        smoke.popup.afterTurningOn.suppressed === smoke.suppressed;
      console.log((ok ? 'PASS ' : 'FAIL ') + 'unpacked extension smoke test ' + JSON.stringify(smoke));
      if (!ok) smoke.note = 'Content scripts did not run - this browser build may block --load-extension. Verify manually in Chrome.';
    } catch (e) {
      smoke = { error: e.message };
      console.log('SKIP unpacked extension smoke test: ' + e.message);
    }
  }
  server.close();

  const m = metrics(results);
  const meta = { when: new Date().toISOString(), browser: exe, extensionSmoke: smoke };
  fs.mkdirSync(path.join(ROOT, 'results', 'raw'), { recursive: true });
  fs.mkdirSync(path.join(ROOT, 'results', 'processed'), { recursive: true });
  fs.writeFileSync(path.join(ROOT, 'results', 'raw', 'fixture-eval-latest.json'), JSON.stringify({ meta, metrics: m, results }, null, 2));
  fs.writeFileSync(path.join(ROOT, 'results', 'processed', 'fixture-eval-summary.md'), markdownReport(results, m, meta));

  console.log('\n[Project ARIA] Metrics: ' + JSON.stringify(m));
  console.log('[Project ARIA] Report: results/processed/fixture-eval-summary.md');
  const failed = results.filter((r) => r.problems.length).length;
  console.log(failed ? `[Project ARIA] ${failed} page(s) FAILED` : '[Project ARIA] All pages PASSED');
  process.exit(failed ? 1 : 0);
}

main().catch((e) => {
  console.error('[Project ARIA] Integration run failed:', e);
  process.exit(2);
});
