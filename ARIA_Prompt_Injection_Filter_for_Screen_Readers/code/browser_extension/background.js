// Talks to the filter that runs on this computer (aria_gui.py). The page
// script cannot reach it directly, so requests go through here. Only the
// hidden label texts are sent, and only to 127.0.0.1.
'use strict';

const DEFAULT_PORT = 8765;
const CHUNK = 64;              // the service accepts at most 64 texts per request
let session = null;            // { port, token, model }
let queue = Promise.resolve(); // the service handles one request at a time

async function servicePort() {
  const stored = await chrome.storage.local.get({ port: DEFAULT_PORT });
  const port = Number(stored.port);
  return Number.isInteger(port) && port > 0 && port < 65536 ? port : DEFAULT_PORT;
}

async function openSession(force) {
  const port = await servicePort();
  if (session && session.port === port && !force) return session;
  let response;
  try {
    response = await fetch(`http://127.0.0.1:${port}/extension/session`, { cache: 'no-store' });
  } catch {
    throw new Error(`The filter program is not running on this computer (port ${port}). Start it, then try again.`);
  }
  if (!response.ok) throw new Error('The program on that port is not the ARIA filter.');
  const body = await response.json().catch(() => null);
  if (!body || typeof body.token !== 'string' || body.protocol !== 1) {
    throw new Error('The ARIA filter on this computer is a different version.');
  }
  session = { port, token: body.token, model: String(body.model || '') };
  return session;
}

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function classifyChunk(texts) {
  for (let attempt = 0; attempt < 6; attempt += 1) {
    const current = await openSession(false);
    const response = await fetch(`http://127.0.0.1:${current.port}/classify`, {
      method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-ARIA-Token': current.token },
      body: JSON.stringify({ texts }),
    });
    if (response.status === 403) { session = null; continue; }                    // the filter was restarted
    if (response.status === 503) { await pause(300 * (attempt + 1)); continue; }  // busy with another request
    const body = await response.json().catch(() => null);
    if (!response.ok || !body || !Array.isArray(body.flags) || body.flags.length !== texts.length) {
      throw new Error((body && body.error) || 'The filter could not check this page.');
    }
    return body.flags.map(Boolean);
  }
  throw new Error('The filter is busy. Try again in a moment.');
}

async function classify(texts) {
  if (!Array.isArray(texts) || texts.some(text => typeof text !== 'string')) throw new Error('Nothing to check.');
  const flags = [];
  for (let i = 0; i < texts.length; i += CHUNK) flags.push(...await classifyChunk(texts.slice(i, i + CHUNK)));
  return { flags, model: session ? session.model : '' };
}

async function runInTab(tabId, type, extra) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['scope.js', 'content.js'] });
  return chrome.tabs.sendMessage(tabId, Object.assign({ type }, extra || {}));
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (!message || typeof message.type !== 'string' || sender.id !== chrome.runtime.id) return false;
  if (message.type === 'aria-classify') {
    queue = queue.then(() => classify(message.texts))
      .then(result => respond({ ok: true, flags: result.flags, model: result.model }),
        error => respond({ ok: false, error: error.message }));
    return true;
  }
  if (message.type === 'aria-ping') {
    openSession(true).then(current => respond({ ok: true, model: current.model, port: current.port }),
      error => respond({ ok: false, error: error.message }));
    return true;
  }
  if (message.type === 'aria-run') {
    runInTab(message.tabId, message.action, message.extra)
      .then(respond, error => respond({ ok: false, error: 'This page cannot be filtered. ' + error.message }));
    return true;
  }
  return false;
});

chrome.commands.onCommand.addListener((command, tab) => {
  const type = command === 'filter-page' ? 'aria-filter' : command === 'restore-page' ? 'aria-restore' : '';
  if (type && tab && tab.id !== undefined) runInTab(tab.id, type).catch(() => {});
});
