/*
 * Project ARIA - practical accessible-name approximation.
 *
 * This is NOT a full implementation of the W3C "Accessible Name and
 * Description Computation" spec. It covers the cases that matter for
 * download controls, in this order:
 *
 *   1. aria-labelledby  (text of referenced elements)
 *   2. aria-label
 *   3. form-control value (input type=button/submit) / alt (input type=image)
 *   4. subtree text, including <img alt> and <svg><title>, skipping
 *      aria-hidden="true" and display:none descendants
 *   5. title
 *
 * Known gaps (documented in ARCHITECTURE.md): CSS ::before/::after content,
 * recursive aria-labelledby edge cases, <label for> on buttons, role-specific
 * name-from-content rules.
 */
(function (ARIA) {
  'use strict';

  const { normalizeSpace } = ARIA.utils;

  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);

  function isDisplayNone(el) {
    try {
      const style = el.ownerDocument.defaultView.getComputedStyle(el);
      return style.display === 'none';
    } catch (e) {
      return false;
    }
  }

  /** Text of a subtree as a screen reader would roughly hear it. */
  function subtreeText(node, depth) {
    if (!node || depth > 25) return '';
    if (node.nodeType === 3) return node.nodeValue || '';
    if (node.nodeType !== 1) return '';
    const el = node;
    if (SKIP_TAGS.has(el.tagName)) return '';
    if (el.getAttribute('aria-hidden') === 'true') return '';
    if (el.hasAttribute(ARIA.ATTR.UI_HOST)) return '';
    if (depth > 0 && isDisplayNone(el)) return '';

    // Embedded content contributes its own name.
    if (depth > 0) {
      const label = el.getAttribute('aria-label');
      if (label && label.trim()) return ' ' + label + ' ';
    }
    if (el.tagName === 'IMG' || (el.tagName === 'INPUT' && el.type === 'image')) {
      return ' ' + (el.getAttribute('alt') || '') + ' ';
    }
    if (el.tagName === 'svg' || el.tagName === 'SVG') {
      const t = el.querySelector('title');
      return t ? ' ' + t.textContent + ' ' : '';
    }

    let text = '';
    for (const child of el.childNodes) text += subtreeText(child, depth + 1);
    // Block-ish children should not glue words together.
    return /^(DIV|P|LI|BR|SPAN|STRONG|EM|B|I|SMALL)$/.test(el.tagName) ? ' ' + text + ' ' : text;
  }

  function textOfIds(el, attrValue) {
    const doc = el.ownerDocument;
    return attrValue
      .split(/\s+/)
      .filter(Boolean)
      .map((id) => {
        const ref = doc.getElementById(id);
        return ref ? (ref.getAttribute('aria-label') || subtreeText(ref, 1)) : '';
      })
      .join(' ');
  }

  /**
   * @returns {{ name: string, source: string }}
   */
  function getAccessibleName(el) {
    if (!el || el.nodeType !== 1) return { name: '', source: 'none' };

    const labelledby = el.getAttribute('aria-labelledby');
    if (labelledby && labelledby.trim()) {
      const name = normalizeSpace(textOfIds(el, labelledby));
      if (name) return { name, source: 'aria-labelledby' };
    }

    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel && ariaLabel.trim()) {
      return { name: normalizeSpace(ariaLabel), source: 'aria-label' };
    }

    if (el.tagName === 'INPUT') {
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (type === 'image') {
        const alt = normalizeSpace(el.getAttribute('alt'));
        if (alt) return { name: alt, source: 'alt' };
      } else if (type === 'button' || type === 'submit' || type === 'reset') {
        const value = normalizeSpace(el.value || el.getAttribute('value'));
        if (value) return { name: value, source: 'value' };
        if (type === 'submit') return { name: 'Submit', source: 'default' };
      }
    } else {
      const text = normalizeSpace(subtreeText(el, 0));
      if (text) {
        const hasOnlyImage = !normalizeSpace(el.textContent) && el.querySelector('img[alt]');
        return { name: text, source: hasOnlyImage ? 'alt' : 'content' };
      }
    }

    const title = normalizeSpace(el.getAttribute('title'));
    if (title) return { name: title, source: 'title' };

    return { name: '', source: 'none' };
  }

  /** Accessible description (aria-describedby / aria-description). */
  function getAccessibleDescription(el) {
    if (!el || el.nodeType !== 1) return '';
    const parts = [];
    const describedby = el.getAttribute('aria-describedby');
    if (describedby && describedby.trim()) parts.push(textOfIds(el, describedby));
    const description = el.getAttribute('aria-description');
    if (description) parts.push(description);
    return normalizeSpace(parts.join(' '));
  }

  /** What a sighted user sees on the control. */
  function getVisibleText(el) {
    if (!el || el.nodeType !== 1) return '';
    if (el.tagName === 'INPUT') {
      const type = (el.getAttribute('type') || '').toLowerCase();
      if (type === 'image') return '';
      return normalizeSpace(el.value || el.getAttribute('value'));
    }
    // innerText respects CSS (display:none, text-transform) - closest to "seen".
    const text = typeof el.innerText === 'string' ? el.innerText : el.textContent;
    return normalizeSpace(text);
  }

  ARIA.accessibleName = {
    getAccessibleName,
    getAccessibleDescription,
    getVisibleText,
    subtreeText
  };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
