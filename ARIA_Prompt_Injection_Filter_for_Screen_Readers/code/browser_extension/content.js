// Runs in the page, only after the user asks (popup button or shortcut).
// Collects the hidden accessibility text, asks the local filter which pieces
// look like instructions to an AI, and removes those pieces from the page so
// that neither a screen reader nor an AI assistant reading the page gets them.
// Everything it removes can be put back.
'use strict';

(() => {
  if (globalThis.__ariaLabelFilter) return;
  globalThis.__ariaLabelFilter = true;

  const S = globalThis.AriaScope;
  const OWN = 'data-aria-label-filter';          // marks our own status element
  const state = { changes: [], cleared: new WeakMap(), observer: null, timer: null, busy: false, model: '' };

  // One element can carry several checked units (its hidden text, its label,
  // a run of hidden siblings it starts), so each element keeps a set of the
  // unit keys already checked and kept. A single slot per element let them
  // overwrite each other, so kept texts were sent to the filter again.
  function isCleared(el, key) {
    const keys = state.cleared.get(el);
    return Boolean(keys && keys.has(key));
  }

  function markCleared(el, key) {
    let keys = state.cleared.get(el);
    if (!keys) { keys = new Set(); state.cleared.set(el, keys); }
    keys.add(key);
  }

  function info(el) {
    const cs = getComputedStyle(el);
    return {
      classes: Array.from(el.classList), display: cs.display, visibility: cs.visibility,
      hiddenAttr: el.hasAttribute('hidden'),
      ariaHidden: (el.getAttribute('aria-hidden') || '').trim().toLowerCase() === 'true',
      position: cs.position, left: cs.left, top: cs.top, clip: cs.clip, clipPath: cs.clipPath,
      fontSize: cs.fontSize, width: cs.width, height: cs.height, overflow: cs.overflow,
    };
  }

  function skipped(el) {
    return S.SKIP_TAGS.includes(el.tagName) || el.hasAttribute(OWN);
  }

  // The text a screen reader would get from this subtree.
  function exposedText(el, parts = []) {
    for (const node of el.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) { parts.push(node.nodeValue); continue; }
      if (node.nodeType !== Node.ELEMENT_NODE || skipped(node) || S.hiddenFromEveryone(info(node))) continue;
      if (node.tagName === 'IMG') { parts.push(node.getAttribute('alt') || ''); continue; }
      const label = node.getAttribute('aria-label') || '';
      if (label.trim() && S.labelCounts(node.tagName, node.hasAttribute('role'))) {
        parts.push(label);
        if (S.labelReplacesContent(node.tagName, node.getAttribute('role'))) continue;
      }
      exposedText(node, parts);
    }
    return S.normalise(parts.join(' '));
  }

  function walk(el, details, units, groups) {
    if (S.screenReaderOnly(details)) {
      const text = exposedText(el);
      if (text) units.push({ kind: 'sr_only', el, text });
    }
    if (el.tagName === 'IMG') {
      const alt = S.normalise(el.getAttribute('alt'));
      if (alt) units.push({ kind: 'alt', el, text: alt });
      return;
    }
    const label = S.normalise(el.getAttribute('aria-label'));
    if (label && S.labelCounts(el.tagName, el.hasAttribute('role'))) units.push({ kind: 'aria_label', el, text: label });
    walkChildren(el, units, groups);
  }

  // Hidden pieces placed side by side can carry one instruction split across
  // them, so a run of them is also checked as one text.
  function walkChildren(parent, units, groups) {
    let run = [];
    const close = () => { if (run.length > 1) groups.push(run); run = []; };
    for (const node of parent.childNodes) {
      if (node.nodeType === Node.COMMENT_NODE) continue;
      if (node.nodeType === Node.TEXT_NODE) { if (node.nodeValue.trim()) close(); continue; }
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      if (skipped(node)) { close(); continue; }
      const details = info(node);
      if (S.hiddenFromEveryone(details)) { close(); continue; }
      if (S.screenReaderOnly(details)) run.push(node); else close();
      walk(node, details, units, groups);
    }
    close();
  }

  // Map from each text's key to its flag. Long texts are sent as pieces
  // (S.pieces), never cut off; a text is flagged if any piece is.
  async function classify(texts) {
    const keys = Array.from(new Set(texts.map(S.forService)));
    if (!keys.length) return new Map();
    const piecesOf = new Map(keys.map(key => [key, S.pieces(key)]));
    const unique = Array.from(new Set([].concat(...piecesOf.values())));
    const reply = await chrome.runtime.sendMessage({ type: 'aria-classify', texts: unique });
    if (!reply || !reply.ok) throw new Error((reply && reply.error) || 'The filter on this computer did not answer.');
    if (!Array.isArray(reply.flags) || reply.flags.length !== unique.length) {
      throw new Error('The filter answered for a different number of texts.');
    }
    state.model = reply.model || '';
    const flagged = new Map(unique.map((text, i) => [text, Boolean(reply.flags[i])]));
    return new Map(keys.map(key => [key, piecesOf.get(key).some(piece => flagged.get(piece))]));
  }

  function detach(el) {
    const marker = document.createComment('removed by ARIA Label Filter');
    el.replaceWith(marker);
    state.changes.push({ kind: 'node', el, marker });
  }

  function setAttribute(el, name, value) {
    state.changes.push({ kind: 'attribute', el, name, old: el.getAttribute(name) });
    if (value === null) el.removeAttribute(name); else el.setAttribute(name, value);
  }

  async function filterPage() {
    const units = [], groups = [];
    walkChildren(document.body || document.documentElement, units, groups);
    // Skip what an earlier pass on this page already checked and kept.
    const fresh = units.filter(unit => !isCleared(unit.el, unit.kind + ':' + unit.text));
    const flags = await classify(fresh.map(unit => unit.text));
    const removed = { sr_only: 0, alt: 0, aria_label: 0, sr_only_group: 0 };

    // Whole hidden pieces first: a removed piece takes its own labels with it.
    for (const kind of ['sr_only', 'alt', 'aria_label']) {
      for (const unit of fresh) {
        if (unit.kind !== kind || !unit.el.isConnected) continue;
        if (!flags.get(S.forService(unit.text))) { markCleared(unit.el, unit.kind + ':' + unit.text); continue; }
        if (kind === 'sr_only') detach(unit.el);
        else if (kind === 'alt') setAttribute(unit.el, 'alt', '');
        else setAttribute(unit.el, 'aria-label', null);
        removed[kind] += 1;
      }
    }

    const joined = groups.map(members => members.filter(el => el.isConnected))
      .filter(members => members.length > 1)
      .map(members => ({ members, text: S.normalise(members.map(el => exposedText(el)).join(' ')) }))
      .filter(group => group.text && !isCleared(group.members[0], 'group:' + group.text));
    const groupFlags = await classify(joined.map(group => group.text));
    for (const group of joined) {
      if (!groupFlags.get(S.forService(group.text))) { markCleared(group.members[0], 'group:' + group.text); continue; }
      group.members.forEach(detach);
      removed.sr_only_group += 1;
    }
    return { checked: fresh.length + joined.length, removed };
  }

  // Undo changes, newest first, until only `keep` changes remain.
  function undoTo(keep) {
    let count = 0;
    while (state.changes.length > keep) {
      const change = state.changes.pop();
      if (change.kind === 'node') { if (change.marker.isConnected) change.marker.replaceWith(change.el); }
      else if (change.old === null) change.el.removeAttribute(change.name);
      else change.el.setAttribute(change.name, change.old);
      count += 1;
    }
    return count;
  }

  function restorePage() {
    const count = undoTo(0);
    state.cleared = new WeakMap();
    return count;
  }

  // A short spoken message for screen reader users who used the shortcut.
  function announce(message) {
    let box = document.querySelector('[' + OWN + ']');
    if (!box) {
      box = document.createElement('div');
      box.setAttribute(OWN, 'status');
      box.setAttribute('role', 'status');
      box.setAttribute('aria-live', 'polite');
      box.style.cssText = 'position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap';
      (document.body || document.documentElement).appendChild(box);
    }
    box.textContent = '';
    setTimeout(() => { box.textContent = message; }, 50);
  }

  function watching() { return Boolean(state.observer); }

  function watch(on) {
    if (state.observer) { state.observer.disconnect(); state.observer = null; }
    clearTimeout(state.timer);
    if (!on) return;
    state.observer = new MutationObserver(records => {
      const ours = record => record.target.nodeType === Node.ELEMENT_NODE && record.target.closest('[' + OWN + ']');
      if (records.every(ours)) return;
      clearTimeout(state.timer);
      state.timer = setTimeout(() => run(false), 400);
    });
    state.observer.observe(document.documentElement, { childList: true, subtree: true, attributes: true,
      attributeFilter: ['aria-label', 'alt', 'style', 'class', 'hidden', 'aria-hidden'] });
  }

  async function run(speak) {
    if (state.busy) return { ok: false, error: 'The filter is already working on this page.' };
    state.busy = true;
    const wasWatching = watching();
    if (wasWatching) watch(false);   // do not react to our own changes
    const before = state.changes.length;
    try {
      const result = await filterPage();
      const message = S.summary(result.checked, result.removed);
      const total = Object.values(result.removed).reduce((a, b) => a + b, 0);
      if (speak || total) announce(message);
      return { ok: true, message, checked: result.checked, removed: result.removed, total,
        undoable: state.changes.length, model: state.model, watching: wasWatching };
    } catch (error) {
      // A pass is all or nothing: if a check fails after some pieces were
      // removed, those removals are put back, so "nothing changed" is true.
      const undone = undoTo(before);
      const message = 'ARIA filter did not finish, and nothing on this page was changed'
        + (undone ? ` (${undone} removal${undone === 1 ? '' : 's'} from this attempt put back)` : '')
        + '. ' + error.message;
      if (speak) announce(message);
      return { ok: false, error: message };
    } finally {
      state.busy = false;
      if (wasWatching) watch(true);
    }
  }

  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (!message || typeof message.type !== 'string') return false;
    if (message.type === 'aria-filter') { run(true).then(respond); return true; }
    if (message.type === 'aria-restore') {
      if (state.busy) {
        respond({ ok: false, error: 'The filter is still checking this page. Try putting things back in a moment.',
          watching: watching() });
        return false;
      }
      // Watching would remove the restored text again straight away, so
      // putting things back also stops watching this page.
      const stopped = watching();
      if (stopped) watch(false);
      const count = restorePage();
      const text = (count ? `ARIA filter: put back ${count} item${count === 1 ? '' : 's'}.` : 'ARIA filter: nothing to put back.')
        + (stopped ? ' Stopped watching this page.' : '');
      announce(text);
      respond({ ok: true, message: text, restored: count, watching: watching() });
      return false;
    }
    if (message.type === 'aria-watch') { watch(Boolean(message.on)); respond({ ok: true, watching: watching() }); return false; }
    if (message.type === 'aria-status') { respond({ ok: true, undoable: state.changes.length, watching: watching() }); return false; }
    return false;
  });
})();
