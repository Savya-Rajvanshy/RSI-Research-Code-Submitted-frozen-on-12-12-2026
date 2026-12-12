/*
 * Project ARIA - popup.
 * Settings live in chrome.storage.local; the content script reacts to
 * storage changes. Page status comes from a message to the active tab.
 */
(function () {
  'use strict';

  const DEFAULTS = globalThis.ProjectARIA.defaultSettings;
  const TOGGLES = ['protectionEnabled', 'inspectorEnabled', 'safeMode'];
  const $ = (id) => document.getElementById(id);

  function setMessage(text) {
    $('message').textContent = text || '';
  }

  function renderToggleStates() {
    for (const key of TOGGLES) {
      const on = $(key).checked;
      const label = document.querySelector('.state[data-for="' + key + '"]');
      label.textContent = on ? 'ON' : 'OFF';
      label.className = 'state ' + (on ? 'on' : 'off');
    }
    const protectionOn = $('protectionEnabled').checked;
    $('rescan').disabled = !protectionOn;
    $('restore').disabled = !protectionOn;
  }

  function renderStatus(status) {
    const s = status && status.summary;
    $('total').textContent = s ? s.total : '–';
    $('preferred').textContent = s ? s.preferred : '–';
    $('suspicious').textContent = s ? s.suspicious : '–';
    $('uncertain').textContent = s ? s.uncertain : '–';
    if (!status) return;
    if (status.status === 'OFF') setMessage('Protection is off - page is untouched.');
    else if (status.status === 'PAUSED') setMessage('Page restored (analysis only). Rescan to protect again.');
    else setMessage(s.suppressed + ' control' + (s.suppressed === 1 ? '' : 's') + ' suppressed on this page.');
  }

  function activeTab() {
    return new Promise((resolve) => {
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => resolve(tabs && tabs[0]));
    });
  }

  async function send(type) {
    const tab = await activeTab();
    if (!tab || tab.id == null) return null;
    return new Promise((resolve) => {
      chrome.tabs.sendMessage(tab.id, { type }, (response) => {
        if (chrome.runtime.lastError) return resolve(null);
        resolve(response || null);
      });
    });
  }

  async function refreshStatus() {
    const status = await send('ARIA_GET_STATUS');
    if (!status) {
      renderStatus(null);
      setMessage('Project ARIA cannot run on this page (browser page, or the tab was opened before the extension loaded - reload it).');
      return;
    }
    renderStatus(status);
  }

  function load() {
    chrome.storage.local.get(DEFAULTS, (settings) => {
      for (const key of TOGGLES) $(key).checked = !!settings[key];
      $('trustedOrigins').value = (settings.trustedOrigins || []).join('\n');
      renderToggleStates();
      refreshStatus();
    });
  }

  for (const key of TOGGLES) {
    $(key).addEventListener('change', () => {
      renderToggleStates();
      chrome.storage.local.set({ [key]: $(key).checked }, () => {
        // Give the content script a moment to react to the storage change.
        setTimeout(refreshStatus, 150);
      });
    });
  }

  $('rescan').addEventListener('click', async () => {
    const status = await send('ARIA_RESCAN');
    if (status) renderStatus(status);
    else refreshStatus();
  });

  $('restore').addEventListener('click', async () => {
    const status = await send('ARIA_RESTORE');
    if (status) renderStatus(status);
    else refreshStatus();
  });

  $('saveTrusted').addEventListener('click', () => {
    const origins = $('trustedOrigins').value
      .split(/\s+/)
      .map((s) => s.trim().replace(/\/+$/, ''))
      .filter(Boolean)
      .filter((s) => { try { return new URL(s).origin === s; } catch (e) { return false; } });
    chrome.storage.local.set({ trustedOrigins: origins }, () => {
      $('trustedOrigins').value = origins.join('\n');
      setMessage('Saved ' + origins.length + ' trusted origin' + (origins.length === 1 ? '' : 's') + '.');
      setTimeout(refreshStatus, 200);
    });
  });

  load();
})();
