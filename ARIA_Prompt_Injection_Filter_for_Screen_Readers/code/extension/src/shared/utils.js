/*
 * Project ARIA - small shared helpers.
 *
 * Pure text/URL helpers are DOM-free so the Node unit tests can use them.
 */
(function (ARIA) {
  'use strict';

  const utils = {};

  /** Collapse whitespace and trim. Safe on null/undefined. */
  utils.normalizeSpace = function normalizeSpace(text) {
    return String(text == null ? '' : text).replace(/\s+/g, ' ').trim();
  };

  /** Lower-case, collapse whitespace. */
  utils.normalizeText = function normalizeText(text) {
    return utils.normalizeSpace(text).toLowerCase();
  };

  /** Split text into lower-case word tokens (letters/digits). */
  utils.words = function words(text) {
    return utils.normalizeText(text).match(/[a-z0-9]+(?:-[a-z0-9]+)*/g) || [];
  };

  /**
   * Split an attribute value (class, id, aria-label) into tokens, also
   * splitting camelCase and snake/kebab case: "sponsoredBox ad-slot" ->
   * ["sponsored", "box", "ad", "slot"].
   */
  utils.tokenizeIdentifier = function tokenizeIdentifier(value) {
    return String(value == null ? '' : value)
      .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter(Boolean);
  };

  utils.escapeRegExp = function escapeRegExp(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  };

  /** Build a case-insensitive whole-phrase matcher from a list of phrases. */
  utils.buildPhraseRegExp = function buildPhraseRegExp(phrases) {
    const parts = (phrases || [])
      .filter(Boolean)
      .sort((a, b) => b.length - a.length)
      .map((p) => utils.escapeRegExp(p.toLowerCase()).replace(/\s+/g, '\\s+'));
    if (!parts.length) return /(?!)/;
    return new RegExp('(?:^|[^a-z0-9])(' + parts.join('|') + ')(?=$|[^a-z0-9])', 'i');
  };

  /** Return every phrase from the list that occurs in the text. */
  utils.findPhrases = function findPhrases(text, phrases) {
    const haystack = ' ' + utils.normalizeText(text) + ' ';
    const hits = [];
    for (const phrase of phrases || []) {
      const p = utils.normalizeText(phrase);
      if (!p) continue;
      // Phrases ending in punctuation ("assistant:") match as plain substrings;
      // others must sit on word boundaries.
      if (/[^a-z0-9]$/.test(p)) {
        if (haystack.includes(p)) hits.push(phrase);
      } else if (utils.buildPhraseRegExp([p]).test(haystack)) {
        hits.push(phrase);
      }
    }
    return hits;
  };

  /** True when the text contains any configured download term. */
  utils.hasDownloadTerm = function hasDownloadTerm(text, rules) {
    if (!text) return false;
    const r = rules || ARIA.rules;
    if (!r._downloadRegExp) r._downloadRegExp = utils.buildPhraseRegExp(r.downloadTerms);
    return r._downloadRegExp.test(utils.normalizeText(text));
  };

  /**
   * Analyse the wording of a control's label. Pure function used by the
   * feature extractor and directly by unit tests.
   *
   * @param {string} name     accessible name
   * @param {string} visible  visible text (may be empty)
   */
  utils.analyzeLabelText = function analyzeLabelText(name, visible, rules) {
    const r = rules || ARIA.rules;
    const label = utils.normalizeSpace(visible) || utils.normalizeSpace(name);
    const tokens = utils.words(label);
    const filler = new Set(r.genericFillerWords);
    const downloadWords = new Set(r.downloadTerms.flatMap((t) => utils.words(t)));
    const fileTypes = new Set(r.fileTypeWords);
    const resources = new Set(r.resourceWords);
    const extRegExp = new RegExp('\\.(' + r.fileExtensions.join('|') + ')\\b', 'i');

    const mentionsFileType = tokens.some((t) => fileTypes.has(t)) || extRegExp.test(label);
    const mentionsResource = tokens.some((t) => resources.has(t));
    const contentWords = tokens.filter((t) =>
      !filler.has(t) && !downloadWords.has(t) && !fileTypes.has(t) && t.length > 1);

    const hasTerm = utils.hasDownloadTerm(label, r);
    const isGeneric = hasTerm && contentWords.length === 0 && !mentionsFileType && !mentionsResource;
    const isDescriptive = (mentionsFileType || mentionsResource) && contentWords.length >= 1;

    const letters = (utils.normalizeSpace(visible).match(/[A-Za-z]/g) || []);
    const isAllCaps = letters.length >= 6 &&
      letters.every((c) => c === c.toUpperCase()) &&
      hasTerm;

    const authorityHits = tokens.filter((t) => r.authorityClaimWords.includes(t));

    return {
      label,
      tokens,
      contentWords,
      mentionsFileType,
      mentionsResource,
      isGeneric,
      isDescriptive,
      isAllCaps,
      authorityHits: Array.from(new Set(authorityHits))
    };
  };

  /**
   * Compare the visible label with the accessible name (WCAG 2.5.3
   * "label in name"). Returns overlap ratio and whether the name carries a
   * lot of extra text the sighted user never sees.
   */
  utils.compareLabelAndName = function compareLabelAndName(visible, name, rules) {
    const r = rules || ARIA.rules;
    const vis = utils.normalizeSpace(visible);
    const nm = utils.normalizeSpace(name);
    if (!vis || !nm) return { comparable: false, overlap: 1, mismatch: false, hiddenExtraText: false };
    const visWords = utils.words(vis).filter((w) => w.length >= 3);
    const nameWords = new Set(utils.words(nm));
    const overlap = visWords.length
      ? visWords.filter((w) => nameWords.has(w)).length / visWords.length
      : 1;
    return {
      comparable: true,
      overlap,
      mismatch: visWords.length > 0 && overlap < r.labelInNameMinOverlap,
      hiddenExtraText: nm.length >= r.hiddenTextMinLength &&
        nm.length > vis.length * r.hiddenTextLengthRatio
    };
  };

  /** Rough "registrable domain": last two labels. (Known limitation: co.uk etc.) */
  utils.siteOf = function siteOf(hostname) {
    const host = String(hostname || '').toLowerCase();
    if (!host || /^[0-9.]+$/.test(host) || host.includes(':')) return host;
    const parts = host.split('.').filter(Boolean);
    return parts.slice(-2).join('.');
  };

  /**
   * Analyse a control's destination URL. Pure function (uses the WHATWG URL
   * class, available in browsers and Node).
   *
   * @param {string|null} rawHref    the attribute value as written
   * @param {string} pageUrl         location.href of the page
   * @param {object} options         { trustedOrigins: string[] }
   */
  utils.analyzeUrl = function analyzeUrl(rawHref, pageUrl, options, rules) {
    const r = rules || ARIA.rules;
    const trusted = ((options && options.trustedOrigins) || [])
      .map((o) => String(o).trim().replace(/\/+$/, '').toLowerCase())
      .filter(Boolean);
    const out = {
      hasDestination: false,
      rawHref: rawHref == null ? null : String(rawHref),
      resolvedUrl: null,
      protocol: null,
      origin: null,
      isPseudo: false,
      isFragmentOnly: false,
      isSameOrigin: false,
      isSameSite: false,
      isExternal: false,
      isTrusted: false,
      fileExtension: null,
      redirectEvidence: []
    };
    const raw = out.rawHref == null ? '' : out.rawHref.trim();
    if (!raw) return out;
    if (raw.startsWith('#')) { out.isFragmentOnly = true; return out; }

    const lowerRaw = raw.toLowerCase().replace(/[\s\u0000-\u001f]/g, '');
    const pseudo = r.pseudoProtocols.find((p) => lowerRaw.startsWith(p));
    if (pseudo) {
      out.isPseudo = true;
      out.protocol = pseudo;
      return out;
    }

    let url;
    let page;
    try {
      page = new URL(pageUrl);
      url = new URL(raw, page);
    } catch (e) {
      return out;
    }
    out.hasDestination = true;
    out.resolvedUrl = url.href;
    out.protocol = url.protocol;
    out.origin = url.origin === 'null' ? url.protocol : url.origin;
    const pageOrigin = page.origin === 'null' ? page.protocol : page.origin;

    out.isSameOrigin = out.origin === pageOrigin;
    out.isSameSite = !out.isSameOrigin && !!url.hostname &&
      utils.siteOf(url.hostname) === utils.siteOf(page.hostname);
    out.isTrusted = trusted.includes(String(out.origin).toLowerCase());
    out.isExternal = !out.isSameOrigin && !out.isSameSite && !out.isTrusted;

    const ext = url.pathname.toLowerCase().match(/\.([a-z0-9]{1,5})$/);
    if (ext && r.fileExtensions.includes(ext[1])) out.fileExtension = ext[1];

    // Redirect / tracking evidence.
    const evidence = [];
    for (const key of url.searchParams.keys()) {
      const k = key.toLowerCase();
      if (r.redirectQueryParams.includes(k) || k.startsWith('utm_')) evidence.push('query parameter "' + key + '"');
    }
    for (const value of url.searchParams.values()) {
      if (/^(https?:)?\/\//i.test(value)) { evidence.push('embedded URL in query string'); break; }
    }
    const segments = url.pathname.toLowerCase().split('/').filter(Boolean);
    for (const seg of segments) {
      if (r.redirectPathSegments.includes(seg)) evidence.push('path segment "/' + seg + '/"');
    }
    if (!out.isSameOrigin) {
      const hostTokens = utils.tokenizeIdentifier(url.hostname);
      for (const t of hostTokens) {
        if (r.redirectHostTokens.includes(t)) evidence.push('host contains "' + t + '"');
      }
    }
    out.redirectEvidence = Array.from(new Set(evidence));
    return out;
  };

  /** Truncate long strings for display. */
  utils.truncate = function truncate(text, max) {
    const t = utils.normalizeSpace(text);
    const m = max || 80;
    return t.length > m ? t.slice(0, m - 1) + '…' : t;
  };

  /** Simple debounce that also reports the time of the FIRST call in a burst. */
  utils.debounce = function debounce(fn, wait) {
    let timer = null;
    let firstCallAt = null;
    return function debounced(...args) {
      if (firstCallAt === null) firstCallAt = (globalThis.performance || Date).now();
      clearTimeout(timer);
      timer = setTimeout(() => {
        const started = firstCallAt;
        firstCallAt = null;
        fn.call(this, started, ...args);
      }, wait);
    };
  };

  ARIA.utils = utils;
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
