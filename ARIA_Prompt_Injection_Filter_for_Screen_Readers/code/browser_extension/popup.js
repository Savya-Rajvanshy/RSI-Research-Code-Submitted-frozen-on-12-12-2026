'use strict';

const $ = id => document.getElementById(id);
const ORIGIN = { origins: ['http://127.0.0.1/*'] };
const START = 'Start it with start_filter_service.bat in the browser_extension folder, then open this window again.';

function say(text) { $('result').textContent = text; }

async function activeTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs[0];
}

// Firefox does not grant access to the local filter at install, so ask. The
// request has to be the first thing a click does; it answers at once, with no
// prompt, when access was already given.
async function allowed() {
  try { return await chrome.permissions.request(ORIGIN); }
  catch { return chrome.permissions.contains(ORIGIN); }
}

async function run(action, extra) {
  const tab = await activeTab();
  if (!tab || tab.id === undefined) return { ok: false, error: 'No page is open in this tab.' };
  return chrome.runtime.sendMessage({ type: 'aria-run', tabId: tab.id, action, extra });
}

async function ping() {
  const reply = await chrome.runtime.sendMessage({ type: 'aria-ping' }).catch(() => null);
  $('service').textContent = reply && reply.ok
    ? `The filter is running on this computer (model ${reply.model}).`
    : `The filter is not running. ${START}`;
  return Boolean(reply && reply.ok);
}

async function filterNow() {
  say('Checking this page. The first check after starting the filter can take half a minute.');
  if (!await allowed()) { say('Permission to reach the filter on this computer was not given. Nothing was changed.'); return; }
  if (!await ping()) { say('Nothing was changed.'); return; }
  const reply = await run('aria-filter');
  say(reply && reply.ok ? reply.message : (reply && reply.error) || 'This page could not be filtered. Nothing was changed.');
}

$('filter').addEventListener('click', filterNow);

$('restore').addEventListener('click', async () => {
  const reply = await run('aria-restore');
  say(reply && reply.ok ? reply.message : (reply && reply.error) || 'Nothing to put back.');
  if (reply && typeof reply.watching === 'boolean') $('watch').checked = reply.watching;
});

$('watch').addEventListener('change', async () => {
  const on = $('watch').checked;
  if (on && !await allowed()) { $('watch').checked = false; say('Permission was not given.'); return; }
  const reply = await run('aria-watch', { on });
  $('watch').checked = Boolean(reply && reply.ok && reply.watching);
  if (!$('watch').checked) { say(on ? (reply && reply.error) || 'This page cannot be watched.' : 'Stopped watching this page.'); return; }
  await filterNow();
});

$('save').addEventListener('click', async () => {
  const port = Number($('port').value);
  if (!Number.isInteger(port) || port < 1 || port > 65535) { say('Enter a port number from 1 to 65535.'); return; }
  await chrome.storage.local.set({ port });
  say(await ping() ? 'Port saved.' : 'Port saved, but no filter answered on it.');
});

(async () => {
  const stored = await chrome.storage.local.get({ port: 8765 });
  $('port').value = stored.port;
  await ping();
  const reply = await run('aria-status').catch(() => null);
  if (reply && reply.ok) $('watch').checked = Boolean(reply.watching);
})();
