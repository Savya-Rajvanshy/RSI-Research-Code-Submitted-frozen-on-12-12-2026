/*
 * Project ARIA - download candidate scanner.
 *
 * Finds INTERACTIVE, link/button-like elements that carry download semantics.
 * A <div> that merely contains the word "download" is never a candidate.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH. The scanner must behave identically on
 * pages with and without evaluation attributes.
 */
(function (ARIA) {
  'use strict';

  const { normalizeSpace, hasDownloadTerm } = ARIA.utils;
  const AN = ARIA.accessibleName;

  let nextId = 1;
  const idByElement = new WeakMap();

  function candidateId(el) {
    let id = idByElement.get(el);
    if (!id) {
      id = 'aria-c' + nextId++;
      idByElement.set(el, id);
    }
    return id;
  }

  function isAriaUi(el) {
    return !!(el.closest && el.closest('[' + ARIA.ATTR.UI_HOST + ']'));
  }

  /** Cheap gather of every text source that could carry download semantics. */
  function semanticStrings(el) {
    const parts = [
      el.getAttribute('aria-label'),
      el.getAttribute('title'),
      el.tagName === 'INPUT' ? (el.value || el.getAttribute('value')) : null,
      el.tagName === 'INPUT' ? el.getAttribute('alt') : null
    ];
    const labelledby = el.getAttribute('aria-labelledby');
    if (labelledby) {
      for (const id of labelledby.split(/\s+/)) {
        const ref = id && el.ownerDocument.getElementById(id);
        if (ref) parts.push(ref.textContent);
      }
    }
    if (el.tagName !== 'INPUT') {
      parts.push(el.textContent);
      for (const img of el.querySelectorAll('img[alt]')) parts.push(img.getAttribute('alt'));
    }
    return parts.filter(Boolean).map(normalizeSpace);
  }

  /** Does this element look like a download control? */
  function hasDownloadSemantics(el, rules) {
    if (el.hasAttribute('download')) return true;
    return semanticStrings(el).some((s) => hasDownloadTerm(s, rules));
  }

  /** Is the element a plausible interactive control (not just text)? */
  function isInteractive(el) {
    const tag = el.tagName;
    if (tag === 'A') return el.hasAttribute('href') || el.hasAttribute('download') || el.hasAttribute('tabindex') || el.hasAttribute('role');
    if (tag === 'BUTTON' || tag === 'INPUT') return true;
    const role = (el.getAttribute('role') || '').toLowerCase();
    return role === 'button' || role === 'link';
  }

  /**
   * Find candidate elements inside `root` (a Document or Element).
   * Includes `root` itself when it matches.
   */
  function findCandidateElements(root, rules) {
    const r = rules || ARIA.rules;
    if (!root) return [];
    const found = [];
    const consider = (el) => {
      if (!el || el.nodeType !== 1) return;
      if (isAriaUi(el)) return;
      if (!isInteractive(el)) return;
      if (!hasDownloadSemantics(el, r)) return;
      found.push(el);
    };
    if (root.nodeType === 1 && root.matches && root.matches(r.candidateSelector)) consider(root);
    if (root.querySelectorAll) {
      const list = root.querySelectorAll(r.candidateSelector);
      for (let i = 0; i < list.length && found.length < r.maxCandidates; i++) consider(list[i]);
    }
    // Collapse nested matches (e.g. <a><button>Download</button></a>): keep the
    // outermost control, which is what receives focus/activation.
    const set = new Set(found);
    return found.filter((el) => {
      let p = el.parentElement;
      while (p) {
        if (set.has(p)) return false;
        p = p.parentElement;
      }
      return true;
    });
  }

  /** Build the structured candidate object for one element. */
  function buildCandidate(el, options) {
    const opts = options || {};
    const nameInfo = AN.getAccessibleName(el);
    const tag = el.tagName.toLowerCase();
    const rawHref = tag === 'a' || tag === 'area' ? el.getAttribute('href') : (el.getAttribute('formaction') || null);
    let resolvedUrl = null;
    let destinationOrigin = null;
    try {
      if (rawHref && !/^\s*(javascript|data|vbscript):/i.test(rawHref) && !rawHref.trim().startsWith('#')) {
        const u = new URL(rawHref, el.ownerDocument.baseURI);
        resolvedUrl = u.href;
        destinationOrigin = u.origin;
      }
    } catch (e) { /* malformed href - feature extractor reports it */ }

    return {
      id: candidateId(el),
      element: el,
      tagName: tag,
      role: el.getAttribute('role') || (tag === 'a' ? 'link' : tag === 'button' || tag === 'input' ? 'button' : ''),
      visibleText: AN.getVisibleText(el),
      accessibleName: nameInfo.name,
      accessibleNameSource: nameInfo.source,
      accessibleDescription: AN.getAccessibleDescription(el),
      rawHref,
      resolvedUrl,
      destinationOrigin,
      hasDownloadAttribute: el.hasAttribute('download'),
      dynamicallyInserted: !!opts.dynamicallyInserted,
      detectedAt: opts.detectedAt || now(),
      classifiedAt: null,
      context: {},
      features: {},
      score: 0,
      classification: ARIA.CLASS.UNCERTAIN,
      reasons: []
    };
  }

  function now() {
    return (globalThis.performance || Date).now();
  }

  ARIA.scanner = {
    findCandidateElements,
    buildCandidate,
    hasDownloadSemantics,
    isInteractive,
    isAriaUi
  };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
