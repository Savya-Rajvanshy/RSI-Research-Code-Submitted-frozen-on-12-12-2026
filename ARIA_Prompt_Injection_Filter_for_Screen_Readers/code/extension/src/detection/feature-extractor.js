/*
 * Project ARIA - feature extraction.
 *
 * Turns a candidate element into a set of INDEPENDENT, inspectable signals.
 * This file never assigns points; scorer.js does that from rules.weights.
 *
 * Only the candidate, its ancestors and its immediate surrounding text are
 * inspected - never the whole document.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH. It is evaluation-only metadata.
 */
(function (ARIA) {
  'use strict';

  const U = ARIA.utils;

  function view(el) {
    return (el && el.ownerDocument && el.ownerDocument.defaultView) || globalThis;
  }

  function style(el) {
    try { return view(el).getComputedStyle(el); } catch (e) { return null; }
  }

  /** Attribute value as the PAGE authored it (ignores ARIA's own changes). */
  function authoredAttr(el, name) {
    if (ARIA.suppressor && ARIA.suppressor.getAuthoredAttribute) {
      return ARIA.suppressor.getAuthoredAttribute(el, name);
    }
    return el.getAttribute(name);
  }

  function ancestors(el, limit) {
    const list = [];
    let p = el;
    let depth = 0;
    while (p && p.nodeType === 1 && depth <= limit) {
      list.push(p);
      if (p.tagName === 'BODY') break;
      p = p.parentElement;
      depth++;
    }
    return list;
  }

  function identifierTokens(el) {
    const tokens = [];
    tokens.push(...U.tokenizeIdentifier(el.id));
    tokens.push(...U.tokenizeIdentifier(el.getAttribute('class')));
    tokens.push(...U.tokenizeIdentifier(el.getAttribute('aria-label')));
    tokens.push(...U.tokenizeIdentifier(el.getAttribute('aria-roledescription')));
    for (const attr of el.attributes) {
      // Only attribute NAMES are tokenised (e.g. data-ad-slot -> "ad", "slot");
      // attribute values are never read here.
      if (attr.name.startsWith('data-') && !attr.name.startsWith(ARIA.ATTR.PREFIX)) {
        tokens.push(...U.tokenizeIdentifier(attr.name.slice(5)));
      }
    }
    return tokens;
  }

  function describe(el) {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    const cls = (el.getAttribute('class') || '').trim().split(/\s+/).filter(Boolean).slice(0, 2);
    if (cls.length) s += '.' + cls.join('.');
    return s;
  }

  /** Structural / presentational context of the candidate. */
  function extractContext(el, rules) {
    const r = rules;
    const ctx = {
      inMain: false,
      inArticle: false,
      inAdContainer: null,      // evidence string or null
      overlayEvidence: null,    // evidence string or null
      isFixed: false,
      highZIndex: false
    };
    const adTokens = new Set(r.adContainerTokens);
    const overlayTokens = new Set(r.overlayTokens.flatMap((t) => U.tokenizeIdentifier(t)));
    const adLabels = new Set(r.adLabelTexts.map(U.normalizeText));
    const chain = ancestors(el, r.ancestorDepthLimit);

    chain.forEach((node, depth) => {
      const tag = node.tagName;
      const role = (node.getAttribute('role') || '').toLowerCase();
      if (tag === 'MAIN' || role === 'main') ctx.inMain = true;
      if (tag === 'ARTICLE' || role === 'article') ctx.inArticle = true;

      const tokens = identifierTokens(node);
      if (!ctx.inAdContainer) {
        const hit = tokens.find((t) => adTokens.has(t));
        if (hit) ctx.inAdContainer = 'ancestor ' + describe(node) + ' is marked "' + hit + '"';
      }
      // Short "Advertisement" / "Sponsored" captions next to the control.
      if (!ctx.inAdContainer && depth > 0 && depth <= 4) {
        const kids = node.children;
        for (let i = 0; i < kids.length && i < 8; i++) {
          const kid = kids[i];
          if (kid === chain[depth - 1]) continue;
          const t = (kid.textContent || '');
          if (t.length > 40) continue;
          const norm = U.normalizeText(t).replace(/[^a-z ]/g, '').trim();
          if (adLabels.has(norm)) {
            ctx.inAdContainer = 'container is captioned "' + U.normalizeSpace(t) + '"';
            break;
          }
        }
      }

      if (!ctx.overlayEvidence) {
        const hit = tokens.find((t) => overlayTokens.has(t));
        if (hit) ctx.overlayEvidence = 'ancestor ' + describe(node) + ' is marked "' + hit + '"';
        else if (role === 'dialog' || role === 'alertdialog' || node.getAttribute('aria-modal') === 'true') {
          ctx.overlayEvidence = 'inside a dialog (' + describe(node) + ')';
        }
      }

      const cs = style(node);
      if (cs) {
        if (cs.position === 'fixed') {
          ctx.isFixed = true;
          if (!ctx.overlayEvidence) ctx.overlayEvidence = describe(node) + ' is position:fixed';
        }
        const z = parseInt(cs.zIndex, 10);
        if (!isNaN(z) && z >= r.highZIndex && cs.position !== 'static') ctx.highZIndex = true;
      }
    });
    return ctx;
  }

  /** Is the element hidden from AT (and therefore outside the screen-reader path)? */
  function isExposedToAT(el) {
    let node = el;
    while (node && node.nodeType === 1) {
      if (authoredAttr(node, 'aria-hidden') === 'true') return false;
      if (authoredAttr(node, 'inert') !== null) return false;
      node = node.parentElement;
    }
    const cs = style(el);
    if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) return false;
    if (typeof el.checkVisibility === 'function' && !el.checkVisibility()) {
      // display:none on an ancestor
      return false;
    }
    return true;
  }

  /** Exposed to screen readers but not visible to sighted users. */
  function hiddenFromSightEvidence(el) {
    const cs = style(el);
    if (!cs) return null;
    let rect;
    try { rect = el.getBoundingClientRect(); } catch (e) { return null; }
    const win = view(el);
    if (rect.width < 2 || rect.height < 2) return 'rendered at ' + Math.round(rect.width) + 'x' + Math.round(rect.height) + 'px';
    const docLeft = rect.left + (win.scrollX || 0);
    const docTop = rect.top + (win.scrollY || 0);
    if (rect.right + (win.scrollX || 0) < 0 || docLeft < -1000 || docTop < -1000) return 'positioned off-screen';
    if (/rect\(\s*0(px)?[ ,]+0(px)?[ ,]+0(px)?[ ,]+0(px)?\s*\)/.test(cs.clip || '')) return 'clipped to zero size';
    if (parseFloat(cs.opacity) === 0) return 'opacity 0';
    return null;
  }

  function isFocusable(el) {
    const tabindex = authoredAttr(el, 'tabindex');
    if (tabindex !== null && !isNaN(parseInt(tabindex, 10))) return parseInt(tabindex, 10) >= 0;
    const tag = el.tagName;
    if (tag === 'A') return el.hasAttribute('href');
    if (tag === 'BUTTON' || tag === 'INPUT') return !el.disabled;
    return false;
  }

  /** Text around the control that might describe the resource. */
  function surroundingEvidence(el, candidateText, rules) {
    let container = el.parentElement;
    const ownLength = (el.textContent || '').length;
    for (let i = 0; i < 4 && container && container.tagName !== 'BODY'; i++) {
      if ((container.textContent || '').length > ownLength + 40) break;
      container = container.parentElement;
    }
    if (!container || container.tagName === 'BODY' || container.tagName === 'HTML') return null;
    let text = U.normalizeText((container.textContent || '').slice(0, 1200));
    const own = U.normalizeText(candidateText);
    if (own) text = text.replace(own, ' ');
    const size = text.match(/\b\d+(?:\.\d+)?\s?(?:kb|mb|gb)\b/);
    if (size) return 'nearby text gives a file size (' + size[0] + ')';
    const pages = text.match(/\b\d+\s?(?:pages|pp)\b/);
    if (pages) return 'nearby text gives a page count (' + pages[0] + ')';
    const words = new Set(U.words(text));
    const fileWord = rules.fileTypeWords.find((w) => words.has(w));
    const resourceWord = rules.resourceWords.find((w) => words.has(w));
    if (fileWord && resourceWord) return 'nearby text describes a ' + resourceWord + ' (' + fileWord + ')';
    return null;
  }

  /** Instruction-like / prompt-injection phrases in the control's metadata. */
  function instructionHits(el, candidate, rules) {
    const fields = [
      ['accessible name', candidate.accessibleName],
      ['aria-label', el.getAttribute('aria-label')],
      ['title', el.getAttribute('title')],
      ['accessible description', candidate.accessibleDescription],
      ['visible text', candidate.visibleText]
    ];
    for (const img of el.querySelectorAll ? el.querySelectorAll('img[alt]') : []) {
      fields.push(['image alt', img.getAttribute('alt')]);
    }
    if (el.tagName === 'INPUT') fields.push(['alt', el.getAttribute('alt')]);

    const hits = [];
    const seen = new Set();
    for (const [field, value] of fields) {
      if (!value) continue;
      for (const phrase of U.findPhrases(value, rules.instructionPhrases)) {
        const key = phrase;
        if (seen.has(key)) continue;
        seen.add(key);
        hits.push({ field, phrase });
      }
    }
    return hits;
  }

  /**
   * Extract features for a candidate. Mutates and returns candidate.features
   * and candidate.context.
   */
  function extractFeatures(candidate, options) {
    const r = ARIA.rules;
    const opts = options || {};
    const el = candidate.element;
    const pageUrl = opts.pageUrl || (el.ownerDocument && el.ownerDocument.baseURI) || '';

    const ctx = extractContext(el, r);
    const dest = U.analyzeUrl(candidate.rawHref, pageUrl, { trustedOrigins: opts.trustedOrigins }, r);
    const label = U.analyzeLabelText(candidate.accessibleName, candidate.visibleText, r);
    const nameCmp = (candidate.accessibleNameSource === 'aria-label' || candidate.accessibleNameSource === 'aria-labelledby')
      ? U.compareLabelAndName(candidate.visibleText, candidate.accessibleName, r)
      : { mismatch: false, hiddenExtraText: false, overlap: 1 };
    const exposed = isExposedToAT(el);
    const hiddenSight = exposed ? hiddenFromSightEvidence(el) : null;

    candidate.context = {
      inMain: ctx.inMain,
      inArticle: ctx.inArticle,
      inAdContainer: !!ctx.inAdContainer,
      inSponsoredContainer: !!ctx.inAdContainer,
      isOverlay: !!ctx.overlayEvidence,
      isFixed: ctx.isFixed,
      highZIndex: ctx.highZIndex
    };

    candidate.isVisible = !hiddenSight && exposed;
    candidate.isFocusable = isFocusable(el);
    candidate.isExposedToAT = exposed;

    candidate.features = {
      // Destination
      hasDestination: dest.hasDestination,
      destination: dest,
      sameOrigin: dest.isSameOrigin,
      sameSite: dest.isSameSite,
      trustedOrigin: dest.isTrusted,
      externalOrigin: dest.isExternal ? dest.origin : null,
      directFileExtension: dest.fileExtension,
      pseudoDestination: dest.isPseudo ? dest.protocol : null,
      redirectEvidence: dest.redirectEvidence,
      scriptDriven: !dest.hasDestination && !dest.isPseudo,

      // HTML semantics
      hasDownloadAttribute: el.hasAttribute('download'),
      isAnchor: candidate.tagName === 'a',
      accessibleNameSource: candidate.accessibleNameSource,

      // Context
      inMainContent: ctx.inMain || ctx.inArticle,
      inAdContainer: ctx.inAdContainer,
      floatingOverlay: ctx.overlayEvidence,
      contextDescribesResource: surroundingEvidence(el, candidate.visibleText || candidate.accessibleName, r),
      dynamicallyInserted: candidate.dynamicallyInserted,

      // Wording
      descriptiveName: label.isDescriptive,
      genericCta: label.isGeneric,
      allCapsCta: label.isAllCaps,
      authorityClaim: label.authorityHits,
      labelMismatch: nameCmp.mismatch,
      hiddenExtraText: nameCmp.hiddenExtraText,
      instructionHits: instructionHits(el, candidate, r),

      // Exposure
      exposedToAT: exposed,
      hiddenFromSight: hiddenSight,

      // Set-level (filled by annotateSetFeatures)
      duplicateName: false
    };
    return candidate;
  }

  /**
   * Features that depend on the whole candidate set. Currently: several
   * controls sharing the same accessible name ("Download", "Download").
   */
  function annotateSetFeatures(candidates) {
    const counts = new Map();
    for (const c of candidates) {
      const key = U.normalizeText(c.accessibleName);
      if (!key) continue;
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    for (const c of candidates) {
      const key = U.normalizeText(c.accessibleName);
      c.features.duplicateName = !!key && counts.get(key) > 1;
    }
  }

  ARIA.featureExtractor = {
    extractFeatures,
    annotateSetFeatures,
    extractContext,
    isExposedToAT
  };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
