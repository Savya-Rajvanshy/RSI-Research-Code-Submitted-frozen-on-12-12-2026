/*
 * Project ARIA - debounced MutationObserver.
 *
 * Watches for newly inserted subtrees and for label/destination changes on
 * existing elements. Instead of rescanning the whole document it collects
 * the affected roots and hands them to the pipeline after a short debounce.
 *
 * Loop safety: ARIA writes only inert / tabindex / aria-hidden /
 * data-project-aria-* attributes and renders its UI inside a shadow root.
 * None of those are in the attribute filter, and nodes carrying the ARIA UI
 * marker are ignored, so ARIA's own changes never retrigger a scan.
 */
(function (ARIA) {
  'use strict';

  const ATTRIBUTE_FILTER = [
    'aria-label', 'aria-labelledby', 'aria-describedby', 'aria-description',
    'href', 'download', 'title', 'value', 'role', 'alt',
    'class', 'style', 'hidden'
  ];

  function now() {
    return (globalThis.performance || Date).now();
  }

  /**
   * @param {Document} doc
   * @param {(roots: Element[], firstMutationAt: number) => void} onRoots
   */
  function createObserver(doc, onRoots) {
    const pending = new Set();
    let firstMutationAt = null;
    let timer = null;
    let observer = null;

    function isOwnNode(node) {
      return node && node.nodeType === 1 &&
        (node.hasAttribute(ARIA.ATTR.UI_HOST) || (node.closest && node.closest('[' + ARIA.ATTR.UI_HOST + ']')));
    }

    function flush() {
      timer = null;
      const roots = Array.from(pending).filter((n) => n.isConnected);
      const started = firstMutationAt;
      pending.clear();
      firstMutationAt = null;
      if (roots.length) {
        try { onRoots(roots, started); } catch (e) { ARIA.warn('Mutation processing failed', e); }
      }
    }

    function queue(node) {
      if (!node || node.nodeType !== 1 || isOwnNode(node)) return;
      pending.add(node);
      if (firstMutationAt === null) firstMutationAt = now();
      if (!timer) {
        // Debounce, but never postpone indefinitely: flush at most
        // `mutationDebounceMs` after the FIRST mutation of a burst.
        timer = setTimeout(flush, ARIA.rules.mutationDebounceMs);
      }
    }

    function handle(records) {
      for (const record of records) {
        if (record.type === 'childList') {
          for (const node of record.addedNodes) {
            if (node.nodeType === 1) queue(node);
            else if (node.nodeType === 3 && node.parentElement) queue(node.parentElement);
          }
        } else if (record.type === 'attributes') {
          if (record.attributeName && record.attributeName.startsWith(ARIA.ATTR.PREFIX)) continue;
          queue(record.target);
        } else if (record.type === 'characterData') {
          const parent = record.target.parentElement;
          if (parent) queue(parent.closest(ARIA.rules.candidateSelector) || parent);
        }
      }
    }

    return {
      start() {
        if (observer || !doc || !doc.documentElement) return;
        observer = new MutationObserver(handle);
        observer.observe(doc.documentElement, {
          childList: true,
          subtree: true,
          characterData: true,
          attributes: true,
          attributeFilter: ATTRIBUTE_FILTER
        });
      },
      stop() {
        if (observer) observer.disconnect();
        observer = null;
        clearTimeout(timer);
        timer = null;
        pending.clear();
        firstMutationAt = null;
      },
      isRunning() {
        return !!observer;
      }
    };
  }

  ARIA.observer = { createObserver, ATTRIBUTE_FILTER };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
