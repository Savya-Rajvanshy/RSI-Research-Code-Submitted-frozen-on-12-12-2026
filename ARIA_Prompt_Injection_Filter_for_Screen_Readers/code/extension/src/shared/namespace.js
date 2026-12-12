/*
 * Project ARIA - shared namespace.
 *
 * Every Project ARIA file attaches its module to ONE global object
 * (globalThis.ProjectARIA) instead of creating many globals. Content scripts
 * run in Chrome's isolated world, so this object is not visible to the page.
 *
 * The same files are also loaded by the Node unit tests (tests/unit), which is
 * why nothing here touches the DOM at load time.
 */
(function (root) {
  'use strict';

  const ARIA = root.ProjectARIA || (root.ProjectARIA = {});

  ARIA.version = '0.1.0';
  ARIA.LOG_PREFIX = '[Project ARIA]';

  // Classification labels used throughout the pipeline.
  ARIA.CLASS = Object.freeze({
    PREFERRED: 'PREFERRED',
    SUSPICIOUS: 'SUSPICIOUS',
    UNCERTAIN: 'UNCERTAIN'
  });

  // Attributes Project ARIA writes onto page elements. Everything ARIA adds
  // uses this prefix so it can be filtered out of the MutationObserver and
  // removed completely when protection is disabled.
  ARIA.ATTR = Object.freeze({
    PREFIX: 'data-project-aria',
    STATE: 'data-project-aria-state',       // "suppressed"
    DEBUG: 'data-project-aria-debug',       // preferred | suspicious | uncertain
    FLASH: 'data-project-aria-flash',       // brief highlight from the inspector
    UI_HOST: 'data-project-aria-ui'         // marks ARIA's own UI elements
  });

  ARIA.log = function log(...args) {
    if (ARIA.debugLogging) console.info(ARIA.LOG_PREFIX, ...args);
  };
  ARIA.warn = function warn(...args) {
    console.warn(ARIA.LOG_PREFIX, ...args);
  };
  ARIA.debugLogging = false;
})(globalThis);
