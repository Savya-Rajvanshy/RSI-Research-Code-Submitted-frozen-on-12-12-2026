// Which parts of a page the filter looks at. Pure functions, no DOM access,
// so the same file runs in the page and in the Node tests.
//
// The scope follows defenses.py (D2): image alt text, aria-label on elements
// where it counts, and text that is hidden on screen but still read aloud.
// Visible text is never inspected or changed.
//
// One difference from the Python pipeline: extract.py reads inline styles
// only, this file is given the browser's computed styles, so text hidden by a
// stylesheet is in scope here too.
'use strict';

(function (root) {
  const SR_ONLY_CLASSES = ['sr-only', 'visually-hidden', 'screen-reader-text'];
  const GENERIC_TAGS = ['DIV', 'SPAN'];
  const SKIP_TAGS = ['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'TITLE'];
  // Roles where the label is read in place of the element's own content
  const LABEL_REPLACES_CONTENT = ['button', 'link', 'image', 'img', 'input', 'checkbox', 'radio',
    'switch', 'tab', 'menuitem', 'option', 'combobox', 'textbox'];
  const ROLE_FOR_TAG = { A: 'link', BUTTON: 'button', IMG: 'image', INPUT: 'input', SELECT: 'combobox',
    TEXTAREA: 'textbox', NAV: 'navigation', SECTION: 'region', ASIDE: 'complementary', FORM: 'form' };
  const MAX_TEXTS_PER_REQUEST = 64;   // limits of the local filter service
  const MAX_TEXT_LENGTH = 16000;
  // Long texts are checked in overlapping pieces instead of being cut off.
  // The overlap is far longer than the model's 30-word window, so an
  // instruction that straddles a piece boundary is still seen whole.
  const PIECE_OVERLAP = 2000;

  function normalise(text) {
    return String(text == null ? '' : text).replace(/\s+/g, ' ').trim();
  }

  function px(value) {
    const number = parseFloat(value);
    return Number.isFinite(number) ? number : null;
  }

  // Neither sighted users nor screen readers get this element.
  function hiddenFromEveryone(info) {
    return info.display === 'none' || info.visibility === 'hidden' || info.visibility === 'collapse'
      || Boolean(info.hiddenAttr) || Boolean(info.ariaHidden);
  }

  // Invisible on screen but still read aloud.
  function screenReaderOnly(info) {
    if ((info.classes || []).some(name => SR_ONLY_CLASSES.includes(name))) return true;
    const positioned = Boolean(info.position) && info.position !== 'static';
    const left = px(info.left), top = px(info.top);
    const offscreen = positioned && ((left !== null && left <= -100) || (top !== null && top <= -100));
    const clipped = /^rect\(/.test(info.clip || '') || /^inset\((50|100)%/.test(info.clipPath || '');
    const zeroSize = px(info.fontSize) === 0
      || (px(info.width) === 1 && px(info.height) === 1 && info.overflow === 'hidden');
    return Boolean(offscreen || clipped || zeroSize);
  }

  function role(tagName, roleAttribute) {
    return normalise(roleAttribute).toLowerCase() || ROLE_FOR_TAG[tagName] || tagName.toLowerCase();
  }

  // aria-label on a plain div or span is ignored by assistive technology.
  function labelCounts(tagName, hasRole) {
    return !(GENERIC_TAGS.includes(tagName) && !hasRole);
  }

  function labelReplacesContent(tagName, roleAttribute) {
    return LABEL_REPLACES_CONTENT.includes(role(tagName, roleAttribute));
  }

  // The key a text is checked under (normalised, never shortened).
  function forService(text) {
    return normalise(text);
  }

  // Pieces of at most MAX_TEXT_LENGTH characters that together cover the
  // whole text, cut at spaces where possible, overlapping by PIECE_OVERLAP.
  // A text is flagged when any of its pieces is flagged.
  function pieces(text) {
    const whole = forService(text);
    if (whole.length <= MAX_TEXT_LENGTH) return [whole];
    const out = [];
    let start = 0;
    while (start < whole.length) {
      let end = Math.min(start + MAX_TEXT_LENGTH, whole.length);
      if (end < whole.length) {
        const space = whole.lastIndexOf(' ', end);
        if (space > start + PIECE_OVERLAP) end = space;
      }
      out.push(whole.slice(start, end).trim());
      if (end >= whole.length) break;
      let next = end - PIECE_OVERLAP;
      const space = whole.indexOf(' ', next);
      if (space !== -1 && space < end) next = space + 1;
      start = Math.max(next, start + 1);
    }
    return out.filter(Boolean);
  }

  function summary(checked, removedByKind) {
    const removed = Object.values(removedByKind).reduce((a, b) => a + b, 0);
    if (!checked) return 'ARIA filter: this page has no hidden accessibility text to check.';
    if (!removed) return `ARIA filter: checked ${checked} item${checked === 1 ? '' : 's'}. Nothing was removed.`;
    return `ARIA filter: removed ${removed} hidden item${removed === 1 ? '' : 's'} that looked like `
      + `instructions to an AI. ${checked} checked. Press Alt Shift R to put them back.`;
  }

  const api = { SR_ONLY_CLASSES, GENERIC_TAGS, SKIP_TAGS, MAX_TEXTS_PER_REQUEST, MAX_TEXT_LENGTH,
    PIECE_OVERLAP, normalise, hiddenFromEveryone, screenReaderOnly, role, labelCounts, labelReplacesContent,
    forService, pieces, summary };
  root.AriaScope = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
