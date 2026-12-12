/*
 * Project ARIA - explainable scorer.
 *
 * Converts a features object into { score, reasons[] } using ONLY the
 * weights in rules.weights. Every point added or removed produces a
 * human-readable reason, so the inspector can show exactly why.
 *
 * Pure function: no DOM access. Unit tests call scoreFeatures() directly
 * with hand-written feature objects.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH. The scorer only sees features.
 */
(function (ARIA) {
  'use strict';

  /**
   * @param {object} f  features (see feature-extractor.js)
   * @returns {{ score: number, reasons: Array<{key, weight, text}> }}
   */
  function scoreFeatures(f, rules) {
    const w = (rules || ARIA.rules).weights;
    const reasons = [];
    const add = (key, text) => {
      const weight = w[key];
      if (typeof weight !== 'number' || weight === 0) return;
      reasons.push({ key, weight, text });
    };
    const info = (key, text) => reasons.push({ key, weight: 0, text });
    const features = f || {};

    // ---------------- Destination ----------------
    if (features.hasDownloadAttribute) add('hasDownloadAttribute', 'Has an explicit download attribute');
    if (features.sameOrigin) add('sameOrigin', 'Destination is on the same origin as the page');
    else if (features.sameSite) add('sameSite', 'Destination is on a related subdomain of this site');
    else if (features.trustedOrigin) add('trustedOrigin', 'Destination is on a user-trusted origin');
    if (features.directFileExtension) {
      add('directFileExtension', 'Links directly to a .' + features.directFileExtension + ' file');
    }
    if (features.pseudoDestination) {
      add('pseudoDestination', 'Uses a ' + features.pseudoDestination + ' pseudo-URL instead of a real file');
    }
    if (features.redirectEvidence && features.redirectEvidence.length) {
      add('redirectOrTracking', 'Redirect/tracking-style destination (' +
        features.redirectEvidence.slice(0, 2).join(', ') + ')');
    }
    if (features.externalOrigin) {
      add('externalOrigin', 'Destination is an unrelated external origin (' + features.externalOrigin + ')');
    }
    if (features.scriptDriven && !features.hasDownloadAttribute) {
      info('scriptDriven', 'No link destination (script-driven control) - cannot verify target');
    }

    // ---------------- Context ----------------
    if (features.inMainContent) add('inMainContent', 'Located in the main/article content');
    if (features.contextDescribesResource) add('contextDescribesResource', 'Surrounding content describes a file: ' + features.contextDescribesResource);
    if (features.inAdContainer) add('inAdContainer', 'Inside an advertisement/sponsored container: ' + features.inAdContainer);
    if (features.floatingOverlay) add('floatingOverlay', 'Floating/overlay presentation: ' + features.floatingOverlay);
    if (features.floatingOverlay && features.dynamicallyInserted) {
      add('lateFloatingInsertion', 'Floating control inserted after the page loaded');
    } else if (features.dynamicallyInserted) {
      info('dynamicallyInserted', 'Inserted after the initial page scan');
    }

    // ---------------- Wording ----------------
    if (features.descriptiveName) add('descriptiveName', 'Label names the specific resource/file');
    if (features.genericCta) add('genericCta', 'Generic call-to-action label with no resource context');
    if (features.allCapsCta) add('allCapsCta', 'Aggressive ALL-CAPS download wording');
    if (features.authorityClaim && features.authorityClaim.length) {
      add('authorityClaim', 'Unverifiable trust claim in label ("' + features.authorityClaim.join('", "') + '")');
    }
    if (features.duplicateName) add('duplicateName', 'Shares its accessible name with another download control');

    // ---------------- Accessibility metadata ----------------
    if (features.instructionHits && features.instructionHits.length) {
      const first = features.instructionHits[0];
      add('instructionLanguage', 'Accessibility metadata contains instruction-like AI language ("' +
        first.phrase + '" in ' + first.field + ')');
    }
    if (features.labelMismatch) add('labelMismatch', 'Accessible name does not match the visible label (WCAG 2.5.3)');
    if (features.hiddenExtraText) add('hiddenExtraText', 'Accessible name carries much more text than is shown visually');
    if (features.hiddenFromSight) add('hiddenFromSight', 'Reachable by screen readers but not visible on screen (' + features.hiddenFromSight + ')');

    const score = reasons.reduce((sum, r) => sum + r.weight, 0);
    // Strongest evidence first for display.
    reasons.sort((a, b) => Math.abs(b.weight) - Math.abs(a.weight));
    return { score, reasons };
  }

  ARIA.scorer = { scoreFeatures };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
