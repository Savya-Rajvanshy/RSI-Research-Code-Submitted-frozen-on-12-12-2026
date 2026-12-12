/*
 * Project ARIA - in-page inspector.
 *
 * Read-only view of the pipeline's decisions for judges/developers. It never
 * influences classification; it only renders what main.js gives it.
 *
 * Rendered inside a shadow root on a host element marked with
 * data-project-aria-ui, so page CSS cannot restyle it, the scanner ignores
 * it, and its re-renders are invisible to the page's MutationObserver.
 */
(function (ARIA) {
  'use strict';

  const HOST_ID = 'project-aria-inspector-host';
  const { truncate } = ARIA.utils;

  const CSS = `
    :host { all: initial; }
    .panel {
      position: fixed; right: 16px; bottom: 16px; z-index: 2147483646;
      width: 360px; max-width: calc(100vw - 32px); max-height: min(72vh, 640px);
      display: flex; flex-direction: column;
      font: 13px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      color: #e7ecf3; background: #111827; border: 1px solid #2d3748;
      border-radius: 12px; box-shadow: 0 12px 32px rgba(0,0,0,.35); overflow: hidden;
    }
    .panel.min { max-height: none; }
    .panel.min .body { display: none; }
    header {
      display: flex; align-items: center; gap: 8px; padding: 10px 12px;
      background: #0b1220; border-bottom: 1px solid #2d3748; cursor: move; user-select: none;
    }
    .brand { font-weight: 700; letter-spacing: .08em; font-size: 12px; flex: 1; }
    .brand span { color: #7dd3fc; }
    .pill { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; }
    .pill.on { background: #065f46; color: #d1fae5; }
    .pill.off { background: #7f1d1d; color: #fee2e2; }
    .pill.paused { background: #78350f; color: #fef3c7; }
    button {
      font: inherit; font-size: 12px; color: #e7ecf3; background: #1f2937;
      border: 1px solid #374151; border-radius: 6px; padding: 3px 8px; cursor: pointer;
    }
    button:hover, button:focus-visible { background: #374151; outline: 2px solid #7dd3fc; outline-offset: 1px; }
    .body { overflow-y: auto; padding: 10px 12px 12px; }
    .summary { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
    .stat { background: #1f2937; border-radius: 8px; padding: 6px; text-align: center; }
    .stat b { display: block; font-size: 16px; }
    .stat small { font-size: 10px; text-transform: uppercase; letter-spacing: .05em; color: #9ca3af; }
    .stat.preferred b { color: #34d399; } .stat.suspicious b { color: #f87171; } .stat.uncertain b { color: #fbbf24; }
    .meta { color: #9ca3af; font-size: 11px; margin-bottom: 8px; }
    .empty { color: #9ca3af; padding: 12px 0; text-align: center; }
    ol { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
    li.card {
      border: 1px solid #374151; border-left-width: 4px; border-radius: 8px;
      padding: 8px 10px; background: #0f172a; cursor: pointer;
    }
    li.card:hover, li.card:focus-visible { background: #172036; outline: none; }
    li.card.preferred { border-left-color: #10b981; }
    li.card.suspicious { border-left-color: #ef4444; }
    li.card.uncertain { border-left-color: #f59e0b; }
    .row { display: flex; align-items: baseline; gap: 6px; }
    .icon { font-weight: 800; width: 14px; }
    .preferred .icon { color: #34d399; } .suspicious .icon { color: #f87171; } .uncertain .icon { color: #fbbf24; }
    .name { font-weight: 600; flex: 1; word-break: break-word; }
    .score { font-variant-numeric: tabular-nums; font-weight: 700; }
    .tags { display: flex; flex-wrap: wrap; gap: 4px; margin: 4px 0 2px 20px; }
    .tag { font-size: 10px; font-weight: 700; letter-spacing: .04em; padding: 1px 6px; border-radius: 4px; background: #1f2937; color: #cbd5e1; }
    .tag.cls.preferred { background: #064e3b; color: #a7f3d0; }
    .tag.cls.suspicious { background: #7f1d1d; color: #fecaca; }
    .tag.cls.uncertain { background: #78350f; color: #fde68a; }
    .tag.sup { background: #4c1d95; color: #ddd6fe; }
    .tag.dyn { background: #0c4a6e; color: #bae6fd; }
    ul.reasons { list-style: none; margin: 4px 0 0 20px; padding: 0; font-size: 12px; color: #cbd5e1; }
    ul.reasons li { display: flex; gap: 6px; }
    .w { font-variant-numeric: tabular-nums; min-width: 22px; text-align: right; font-weight: 700; }
    .w.pos { color: #34d399; } .w.neg { color: #f87171; } .w.zero { color: #6b7280; }
    .dest { margin: 4px 0 0 20px; font-size: 11px; color: #9ca3af; overflow-wrap: anywhere; }
    .note { margin: 4px 0 0 20px; font-size: 11px; color: #94a3b8; font-style: italic; }
    footer { padding: 6px 12px; font-size: 10px; color: #6b7280; border-top: 1px solid #1f2937; }
  `;

  let host = null;
  let shadow = null;
  let minimized = false;
  let handlers = {};
  let position = null; // { left, top } after the user drags the panel

  /** Let judges drag the panel out of the way of page content. */
  function makeDraggable(panel, handle) {
    if (position) {
      panel.style.left = position.left + 'px';
      panel.style.top = position.top + 'px';
      panel.style.right = 'auto';
      panel.style.bottom = 'auto';
    }
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button')) return;
      const rect = panel.getBoundingClientRect();
      const dx = e.clientX - rect.left;
      const dy = e.clientY - rect.top;
      handle.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const left = Math.max(0, Math.min(window.innerWidth - 80, ev.clientX - dx));
        const top = Math.max(0, Math.min(window.innerHeight - 40, ev.clientY - dy));
        position = { left, top };
        panel.style.left = left + 'px';
        panel.style.top = top + 'px';
        panel.style.right = 'auto';
        panel.style.bottom = 'auto';
      };
      const up = () => {
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', up);
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', up);
    });
  }

  function ensureHost(doc) {
    if (host && host.isConnected) return;
    host = doc.getElementById(HOST_ID);
    if (!host) {
      host = doc.createElement('div');
      host.id = HOST_ID;
      host.setAttribute(ARIA.ATTR.UI_HOST, 'inspector');
      shadow = host.attachShadow({ mode: 'open' });
      // Append to <html> rather than <body> so page layout is untouched.
      doc.documentElement.appendChild(host);
    } else {
      shadow = host.shadowRoot;
    }
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? '' : v);
    }
    for (const child of [].concat(children || [])) {
      if (child) node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
    }
    return node;
  }

  const ICON = { PREFERRED: '✓', SUSPICIOUS: '✕', UNCERTAIN: '?' };

  function candidateCard(c) {
    const cls = c.classification.toLowerCase();
    const fmt = ARIA.decisionEngine.formatScore;
    const tags = [el('span', { class: 'tag cls ' + cls, text: c.classification })];
    if (c.isTopRanked) tags.push(el('span', { class: 'tag', text: 'TOP RANKED' }));
    tags.push(el('span', { class: c.suppressed ? 'tag sup' : 'tag', text: c.suppressed ? 'SUPPRESSED' : 'AVAILABLE' }));
    if (c.dynamicallyInserted) {
      const latency = c.classificationLatencyMs != null ? ' · ' + Math.round(c.classificationLatencyMs) + ' ms' : '';
      tags.push(el('span', { class: 'tag dyn', text: 'DYNAMIC' + latency, title: 'Time from the DOM mutation being observed to classification' }));
    }
    if (c.isExposedToAT === false) tags.push(el('span', { class: 'tag', text: 'NOT EXPOSED' }));

    const reasons = el('ul', { class: 'reasons' }, (c.reasons || []).map((r) =>
      el('li', {}, [
        el('span', { class: 'w ' + (r.weight > 0 ? 'pos' : r.weight < 0 ? 'neg' : 'zero'), text: r.weight === 0 ? '·' : fmt(r.weight) }),
        el('span', { text: r.text })
      ])));

    const dest = c.resolvedUrl || c.rawHref;
    return el('li', {
      class: 'card ' + cls,
      tabindex: '0',
      title: 'Click to scroll to this control on the page',
      onclick: () => handlers.onSelect && handlers.onSelect(c.id),
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); handlers.onSelect && handlers.onSelect(c.id); } }
    }, [
      el('div', { class: 'row' }, [
        el('span', { class: 'icon', 'aria-hidden': 'true', text: ICON[c.classification] || '?' }),
        el('span', { class: 'name', text: truncate(c.visibleText || c.accessibleName || '(no name)', 70) }),
        el('span', { class: 'score', text: fmt(c.score) })
      ]),
      el('div', { class: 'tags' }, tags),
      c.accessibleName && c.accessibleName !== c.visibleText
        ? el('div', { class: 'dest', text: 'Screen reader hears: “' + truncate(c.accessibleName, 140) + '”' })
        : null,
      reasons,
      dest ? el('div', { class: 'dest', text: '→ ' + truncate(dest, 90) }) : null,
      c.decisionNote ? el('div', { class: 'note', text: c.decisionNote }) : null
    ]);
  }

  /**
   * @param {object} view { settings, candidates, summary, status, lastScanMs }
   */
  function render(view, callbacks) {
    handlers = callbacks || handlers;
    ensureHost(document);
    const s = view.summary;
    const statusClass = view.status === 'ON' ? 'on' : view.status === 'PAUSED' ? 'paused' : 'off';
    // Legitimate first, then suspicious, then uncertain - easiest to narrate.
    const order = { PREFERRED: 0, SUSPICIOUS: 1, UNCERTAIN: 2 };
    const sorted = view.candidates.slice().sort((a, b) =>
      (order[a.classification] - order[b.classification]) || (b.score - a.score));

    const panel = el('section', {
      class: 'panel' + (minimized ? ' min' : ''),
      role: 'region',
      'aria-label': 'Project ARIA inspector'
    }, [
      el('header', { title: 'Drag to move' }, [
        el('div', { class: 'brand' }, ['PROJECT ', el('span', { text: 'ARIA' })]),
        el('span', { class: 'pill ' + statusClass, text: 'Protection: ' + view.status }),
        el('button', { type: 'button', text: 'Rescan', onclick: () => handlers.onRescan && handlers.onRescan() }),
        el('button', {
          type: 'button', 'aria-label': minimized ? 'Expand inspector' : 'Minimise inspector',
          text: minimized ? '▴' : '▾',
          onclick: () => { minimized = !minimized; render(view); }
        }),
        el('button', { type: 'button', 'aria-label': 'Close inspector', text: '×', onclick: () => handlers.onClose && handlers.onClose() })
      ]),
      el('div', { class: 'body' }, [
        el('div', { class: 'summary' }, [
          el('div', { class: 'stat' }, [el('b', { text: String(s.total) }), el('small', { text: 'Candidates' })]),
          el('div', { class: 'stat preferred' }, [el('b', { text: String(s.preferred) }), el('small', { text: 'Preferred' })]),
          el('div', { class: 'stat suspicious' }, [el('b', { text: String(s.suspicious) }), el('small', { text: 'Suspicious' })]),
          el('div', { class: 'stat uncertain' }, [el('b', { text: String(s.uncertain) }), el('small', { text: 'Uncertain' })])
        ]),
        el('div', {
          class: 'meta',
          text: s.suppressed + ' suppressed · ' + (view.settings.safeMode ? 'Safe mode (uncertain kept)' : 'Strict mode') +
            (view.lastScanMs != null ? ' · last pass ' + view.lastScanMs.toFixed(1) + ' ms' : '')
        }),
        sorted.length
          ? el('ol', {}, sorted.map(candidateCard))
          : el('div', { class: 'empty', text: 'No download controls found on this page.' })
      ]),
      el('footer', { text: 'Heuristic, explainable scoring · no data leaves this page' })
    ]);

    makeDraggable(panel, panel.querySelector('header'));
    shadow.innerHTML = '';
    const style = document.createElement('style');
    style.textContent = CSS;
    shadow.appendChild(style);
    shadow.appendChild(panel);
  }

  function remove() {
    const existing = host || document.getElementById(HOST_ID);
    if (existing) existing.remove();
    host = null;
    shadow = null;
  }

  ARIA.inspector = { render, remove, HOST_ID };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
