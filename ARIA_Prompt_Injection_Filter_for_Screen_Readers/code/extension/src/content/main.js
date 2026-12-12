/*
 * Project ARIA - content-script entry point.
 *
 * Pipeline:  scanner -> feature extractor -> scorer -> decision engine
 *            -> suppressor -> (inspector observes)
 * The MutationObserver feeds newly inserted subtrees back into the same
 * pipeline.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH. Ground truth is evaluation-only and is
 * read exclusively by test code AFTER classification.
 */
(function (ARIA) {
  'use strict';

  if (ARIA.app) return; // already initialised in this frame

  const C = ARIA.CLASS;

  const state = {
    settings: Object.assign({}, ARIA.defaultSettings),
    candidates: new Map(),   // Element -> candidate
    running: false,
    paused: false,           // "Restore page" from popup: analysis only
    observer: null,
    lastScanMs: null,
    scans: 0
  };

  function now() {
    return (globalThis.performance || Date).now();
  }

  function hasExtensionApi() {
    try {
      return typeof chrome !== 'undefined' && !!(chrome.runtime && chrome.runtime.id && chrome.storage && chrome.storage.local);
    } catch (e) {
      return false;
    }
  }

  // -------------------------------------------------------------------
  // Candidate collection
  // -------------------------------------------------------------------
  function extractOptions() {
    return { pageUrl: document.baseURI, trustedOrigins: state.settings.trustedOrigins || [] };
  }

  /** Rebuild the DOM-derived fields of a known candidate, keeping identity. */
  function refreshCandidate(existing) {
    const fresh = ARIA.scanner.buildCandidate(existing.element, {
      dynamicallyInserted: existing.dynamicallyInserted,
      detectedAt: existing.detectedAt
    });
    fresh.classifiedAt = existing.classifiedAt;
    fresh.classificationLatencyMs = existing.classificationLatencyMs;
    return fresh;
  }

  /**
   * Scan `root` for candidates, add new ones, refresh known ones, and drop
   * known ones under `root` that no longer qualify.
   */
  function collect(root, dynamic, detectedAt) {
    const found = ARIA.scanner.findCandidateElements(root);
    const foundSet = new Set(found);
    for (const el of found) {
      const known = state.candidates.get(el);
      const candidate = known
        ? refreshCandidate(known)
        : ARIA.scanner.buildCandidate(el, { dynamicallyInserted: dynamic, detectedAt });
      ARIA.featureExtractor.extractFeatures(candidate, extractOptions());
      state.candidates.set(el, candidate);
    }
    // Known candidates inside this root that no longer look like downloads.
    for (const [el] of state.candidates) {
      const inside = root === document || (root.contains && root.contains(el));
      if (inside && !foundSet.has(el)) dropCandidate(el);
    }
  }

  function dropCandidate(el) {
    ARIA.suppressor.restore(el);
    ARIA.suppressor.clearDebug(el);
    state.candidates.delete(el);
  }

  // -------------------------------------------------------------------
  // Scoring, decisions, suppression
  // -------------------------------------------------------------------
  function evaluate(startedAt) {
    const t0 = startedAt != null ? startedAt : now();
    for (const [el] of state.candidates) {
      if (!el.isConnected) dropCandidate(el);
    }
    const list = Array.from(state.candidates.values());

    ARIA.featureExtractor.annotateSetFeatures(list);
    for (const c of list) {
      const result = ARIA.scorer.scoreFeatures(c.features);
      c.score = result.score;
      c.reasons = result.reasons;
    }
    ARIA.decisionEngine.classify(list);
    applyDecisions(list);

    const finished = now();
    for (const c of list) {
      if (c.classifiedAt == null) {
        c.classifiedAt = finished;
        if (c.dynamicallyInserted) c.classificationLatencyMs = finished - c.detectedAt;
      }
    }
    state.lastScanMs = finished - t0;
    state.scans++;
    renderInspector();
    return list;
  }

  function applyDecisions(list) {
    const settings = Object.assign({}, state.settings, {
      protectionEnabled: state.settings.protectionEnabled && !state.paused
    });
    for (const c of list) {
      const el = c.element;
      const suppress = ARIA.decisionEngine.shouldSuppress(c, settings, list);
      if (suppress) ARIA.suppressor.suppress(el, c.id);
      else ARIA.suppressor.restore(el);
      c.suppressed = ARIA.suppressor.isSuppressed(el);

      if (state.settings.inspectorEnabled) ARIA.suppressor.setDebug(el, c.classification);
      else ARIA.suppressor.clearDebug(el);
    }
  }

  // -------------------------------------------------------------------
  // Scans
  // -------------------------------------------------------------------
  function fullScan() {
    if (!state.settings.protectionEnabled) return [];
    const t0 = now();
    collect(document, state.scans > 0 && state.running, t0);
    const list = evaluate(t0);
    ARIA.log('Scan complete:', ARIA.decisionEngine.summarize(list));
    return list;
  }

  function onMutatedRoots(roots, firstMutationAt) {
    if (!state.running) return;
    const t0 = now();
    for (const root of roots) collect(root, true, firstMutationAt != null ? firstMutationAt : t0);
    evaluate(t0);
  }

  function start() {
    if (state.running) return;
    state.running = true;
    state.paused = false;
    state.candidates.clear();
    state.scans = 0;
    // Initial scan: candidates found here are NOT "dynamically inserted".
    const t0 = now();
    collect(document, false, t0);
    evaluate(t0);
    if (!state.observer) state.observer = ARIA.observer.createObserver(document, onMutatedRoots);
    state.observer.start();
  }

  /** Turn everything off and restore the page exactly. */
  function stop() {
    state.running = false;
    if (state.observer) state.observer.stop();
    ARIA.suppressor.shutdown();
    ARIA.inspector.remove();
    state.candidates.clear();
  }

  /** "Restore page": undo suppression but keep analysing (inspector shows PAUSED). */
  function pause() {
    state.paused = true;
    ARIA.suppressor.shutdown();
    evaluate();
  }

  function rescan() {
    if (!state.settings.protectionEnabled) return [];
    if (!state.running) { start(); return list(); }
    state.paused = false;
    return fullScan();
  }

  function list() {
    return Array.from(state.candidates.values());
  }

  // -------------------------------------------------------------------
  // Inspector
  // -------------------------------------------------------------------
  function statusLabel() {
    if (!state.settings.protectionEnabled) return 'OFF';
    return state.paused ? 'PAUSED' : 'ON';
  }

  function renderInspector() {
    if (!state.settings.inspectorEnabled || !state.running) {
      ARIA.inspector.remove();
      return;
    }
    const candidates = list();
    ARIA.inspector.render({
      settings: state.settings,
      candidates,
      summary: ARIA.decisionEngine.summarize(candidates),
      status: statusLabel(),
      lastScanMs: state.lastScanMs
    }, {
      onRescan: () => rescan(),
      onClose: () => updateSettings({ inspectorEnabled: false }, true),
      onSelect: (id) => {
        const c = candidates.find((x) => x.id === id);
        if (!c || !c.element.isConnected) return;
        c.element.scrollIntoView({ block: 'center', behavior: 'smooth' });
        ARIA.suppressor.flash(c.element);
      }
    });
  }

  // -------------------------------------------------------------------
  // Settings
  // -------------------------------------------------------------------
  function applySettings(prev, next) {
    if (!next.protectionEnabled) {
      stop();
      return;
    }
    if (!prev.protectionEnabled || !state.running) {
      start();
      return;
    }
    const trustedChanged = JSON.stringify(prev.trustedOrigins || []) !== JSON.stringify(next.trustedOrigins || []);
    if (trustedChanged) fullScan();
    else evaluate(); // safe mode / inspector toggles only need re-application
  }

  function updateSettings(patch, persist) {
    const prev = state.settings;
    state.settings = Object.assign({}, prev, patch);
    if (persist && hasExtensionApi()) {
      chrome.storage.local.set(patch); // onChanged will call applySettings again (idempotent)
    }
    applySettings(prev, state.settings);
  }

  function loadSettings() {
    return new Promise((resolve) => {
      if (!hasExtensionApi()) return resolve(Object.assign({}, ARIA.defaultSettings));
      chrome.storage.local.get(ARIA.defaultSettings, (stored) => {
        resolve(Object.assign({}, ARIA.defaultSettings, stored || {}));
      });
    });
  }

  // -------------------------------------------------------------------
  // Status for popup / tests
  // -------------------------------------------------------------------
  function serializeCandidate(c) {
    return {
      id: c.id,
      tagName: c.tagName,
      visibleText: c.visibleText,
      accessibleName: c.accessibleName,
      accessibleNameSource: c.accessibleNameSource,
      resolvedUrl: c.resolvedUrl,
      score: c.score,
      classification: c.classification,
      suppressed: !!c.suppressed,
      isTopRanked: !!c.isTopRanked,
      dynamicallyInserted: c.dynamicallyInserted,
      classificationLatencyMs: c.classificationLatencyMs == null ? null : c.classificationLatencyMs,
      reasons: c.reasons.map((r) => ({ weight: r.weight, text: r.text, key: r.key })),
      decisionNote: c.decisionNote
    };
  }

  function getStatus() {
    const candidates = list();
    return {
      ok: true,
      url: location.href,
      status: statusLabel(),
      settings: state.settings,
      summary: ARIA.decisionEngine.summarize(candidates),
      lastScanMs: state.lastScanMs,
      candidates: candidates.map(serializeCandidate)
    };
  }

  function listenForMessages() {
    if (!hasExtensionApi() || !chrome.runtime.onMessage) return;
    chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
      if (!message || typeof message.type !== 'string' || !message.type.startsWith('ARIA_')) return false;
      try {
        if (message.type === 'ARIA_RESCAN') rescan();
        else if (message.type === 'ARIA_RESTORE') {
          if (state.running) pause();
        }
        sendResponse(getStatus());
      } catch (e) {
        ARIA.warn('Message handling failed', e);
        sendResponse({ ok: false, error: String(e && e.message || e) });
      }
      return false;
    });

    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'local') return;
      const patch = {};
      let relevant = false;
      for (const key of Object.keys(ARIA.defaultSettings)) {
        if (changes[key]) { patch[key] = changes[key].newValue; relevant = true; }
      }
      if (!relevant) return;
      const prev = state.settings;
      state.settings = Object.assign({}, prev, patch);
      applySettings(prev, state.settings);
    });
  }

  // -------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------
  async function boot() {
    state.settings = await loadSettings();
    listenForMessages();
    if (state.settings.protectionEnabled) start();
  }

  ARIA.app = {
    start,
    stop,
    pause,
    rescan,
    getStatus,
    updateSettings: (patch) => updateSettings(patch, true),
    /** Live candidate objects (with element references) - test/debug only. */
    getCandidates: list,
    get settings() { return Object.assign({}, state.settings); }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
