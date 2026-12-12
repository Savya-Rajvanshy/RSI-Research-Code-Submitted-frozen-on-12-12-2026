/*
 * Project ARIA - reversible accessibility suppression.
 *
 * A SUSPICIOUS candidate is removed from the accessibility / interaction
 * path WITHOUT being removed from the page:
 *
 *   inert            - removes it from the accessibility tree, tab order and
 *                      pointer interaction (modern Chromium)
 *   tabindex="-1"    - belt and braces for the tab order
 *   aria-hidden      - only set together with inert, so we never create the
 *                      invalid "focusable but aria-hidden" state
 *
 * The exact original attribute values are stored in a WeakMap and restored
 * when protection is turned off. Every element ARIA touches is also tracked
 * in a Set so restoreAll() can find them.
 */
(function (ARIA) {
  'use strict';

  const MANAGED_ATTRS = ['inert', 'tabindex', 'aria-hidden'];
  const original = new WeakMap();   // element -> { attrName: value|null }
  const managed = new Set();        // elements currently suppressed
  const debugged = new Set();       // elements currently outlined
  let clickGuardInstalled = false;

  function supportsInert() {
    return typeof HTMLElement !== 'undefined' && 'inert' in HTMLElement.prototype;
  }

  /** Attribute value as authored by the page (ignores ARIA's own edits). */
  function getAuthoredAttribute(el, name) {
    const saved = original.get(el);
    if (saved && Object.prototype.hasOwnProperty.call(saved, name)) return saved[name];
    return el.getAttribute(name);
  }

  function setAttr(el, name, value) {
    if (value === null || value === undefined) el.removeAttribute(name);
    else el.setAttribute(name, value);
  }

  function suppress(el, candidateId) {
    if (!el || managed.has(el)) return false;
    const saved = {};
    for (const name of MANAGED_ATTRS) saved[name] = el.getAttribute(name);
    original.set(el, saved);
    managed.add(el);

    if (supportsInert()) {
      el.setAttribute('inert', '');
      el.setAttribute('aria-hidden', 'true');
    }
    // Without inert support we deliberately do NOT add aria-hidden, because
    // the element could still be focusable (invalid ARIA state). The click
    // guard and tabindex below still keep it out of keyboard/pointer use.
    el.setAttribute('tabindex', '-1');
    el.setAttribute(ARIA.ATTR.STATE, 'suppressed');
    if (candidateId) el.setAttribute(ARIA.ATTR.PREFIX + '-id', candidateId);

    // If focus was sitting on the control, move it away safely.
    try {
      if (el.ownerDocument.activeElement === el || el.contains(el.ownerDocument.activeElement)) {
        el.ownerDocument.activeElement.blur();
      }
    } catch (e) { /* ignore */ }
    installClickGuard(el.ownerDocument);
    return true;
  }

  function restore(el) {
    if (!el || !managed.has(el)) return false;
    const saved = original.get(el) || {};
    for (const name of MANAGED_ATTRS) setAttr(el, name, saved[name] === undefined ? null : saved[name]);
    el.removeAttribute(ARIA.ATTR.STATE);
    el.removeAttribute(ARIA.ATTR.PREFIX + '-id');
    original.delete(el);
    managed.delete(el);
    return true;
  }

  function restoreAll() {
    for (const el of Array.from(managed)) restore(el);
    clearAllDebug();
  }

  function isSuppressed(el) {
    return managed.has(el);
  }

  // ---------------------------------------------------------------------
  // Click protection: blocks activation of suppressed controls (a fallback
  // for browsers without inert, and for synthetic events).
  // ---------------------------------------------------------------------
  function clickGuard(event) {
    const target = event.target;
    if (!target || !target.closest) return;
    const blocked = target.closest('[' + ARIA.ATTR.STATE + '="suppressed"]');
    if (blocked && managed.has(blocked)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      ARIA.log('Blocked activation of suppressed control', blocked);
    }
  }

  function installClickGuard(doc) {
    if (clickGuardInstalled || !doc) return;
    doc.addEventListener('click', clickGuard, true);
    doc.addEventListener('auxclick', clickGuard, true);
    clickGuardInstalled = doc;
  }

  function removeClickGuard() {
    if (!clickGuardInstalled) return;
    clickGuardInstalled.removeEventListener('click', clickGuard, true);
    clickGuardInstalled.removeEventListener('auxclick', clickGuard, true);
    clickGuardInstalled = false;
  }

  // ---------------------------------------------------------------------
  // Debug outlines (inspector mode only). Purely visual data attributes.
  // ---------------------------------------------------------------------
  function setDebug(el, classification) {
    if (!el) return;
    el.setAttribute(ARIA.ATTR.DEBUG, String(classification).toLowerCase());
    debugged.add(el);
  }

  function clearDebug(el) {
    if (!el) return;
    el.removeAttribute(ARIA.ATTR.DEBUG);
    el.removeAttribute(ARIA.ATTR.FLASH);
    debugged.delete(el);
  }

  function clearAllDebug() {
    for (const el of Array.from(debugged)) clearDebug(el);
  }

  function flash(el) {
    if (!el) return;
    el.setAttribute(ARIA.ATTR.FLASH, '');
    debugged.add(el);
    setTimeout(() => el.removeAttribute(ARIA.ATTR.FLASH), 1600);
  }

  function shutdown() {
    restoreAll();
    removeClickGuard();
  }

  ARIA.suppressor = {
    suppress,
    restore,
    restoreAll,
    isSuppressed,
    getAuthoredAttribute,
    setDebug,
    clearDebug,
    clearAllDebug,
    flash,
    shutdown,
    supportsInert,
    managedCount: () => managed.size
  };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
