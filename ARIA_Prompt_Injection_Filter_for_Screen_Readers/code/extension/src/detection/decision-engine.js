/*
 * Project ARIA - decision engine.
 *
 * Turns scores into PREFERRED / SUSPICIOUS / UNCERTAIN and decides which
 * candidates to suppress.
 *
 * Key principle: a candidate is suppressed because it is INDEPENDENTLY
 * suspicious, never merely because another candidate scored higher. Pages
 * can legitimately offer several downloads (PDF + DOCX).
 *
 * Pure function: no DOM access, unit-testable in Node.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH. Decisions use scores only.
 */
(function (ARIA) {
  'use strict';

  const C = ARIA.CLASS;

  /**
   * Classify a list of scored candidates in place.
   * Each item needs a numeric `score`. Adds: classification, rank,
   * isTopRanked, decisionNote.
   */
  function classify(candidates, rules) {
    const r = rules || ARIA.rules;
    const t = r.thresholds;
    const hard = new Set(r.hardSuspiciousSignals || []);
    const list = candidates || [];

    // 1. Hard rules, then absolute thresholds.
    for (const c of list) {
      const hardHit = (c.reasons || []).find((reason) => hard.has(reason.key));
      if (hardHit) {
        c.classification = C.SUSPICIOUS;
        c.decisionNote = 'Hard rule: ' + hardHit.text.split(' (')[0].toLowerCase() +
          ' - suspicious regardless of score ' + fmt(c.score);
      } else if (c.score <= t.suspicious) {
        c.classification = C.SUSPICIOUS;
        c.decisionNote = 'Score ' + fmt(c.score) + ' is at or below the suspicious threshold (' + fmt(t.suspicious) + ')';
      } else if (c.score >= t.likelyLegitimate) {
        c.classification = C.PREFERRED;
        c.decisionNote = 'Score ' + fmt(c.score) + ' reaches the likely-legitimate threshold (' + fmt(t.likelyLegitimate) + ')';
      } else {
        c.classification = C.UNCERTAIN;
        c.decisionNote = 'Score ' + fmt(c.score) + ' is between thresholds - retained, not suppressed in safe mode';
      }
    }

    // 2. Ranking (stable: score desc, then document order as given).
    const ranked = list.slice().sort((a, b) => b.score - a.score);
    ranked.forEach((c, i) => { c.rank = i + 1; c.isTopRanked = false; });

    // 3. Relative preference: when nothing is confidently legitimate but the
    //    page has suspicious competitors, the best non-suspicious candidate
    //    with enough positive evidence that clearly outranks them is PREFERRED.
    const hasPreferred = list.some((c) => c.classification === C.PREFERRED);
    const suspicious = list.filter((c) => c.classification === C.SUSPICIOUS);
    if (!hasPreferred && suspicious.length) {
      const best = ranked.find((c) => c.classification === C.UNCERTAIN);
      const bestSuspicious = Math.max(...suspicious.map((c) => c.score));
      if (best && best.score >= t.relativePreferredMin && best.score - bestSuspicious >= t.relativeMargin) {
        best.classification = C.PREFERRED;
        best.decisionNote = 'Relatively preferred: score ' + fmt(best.score) + ' clearly outranks suspicious competitors (best ' +
          fmt(bestSuspicious) + ')';
      }
    }

    const top = ranked.find((c) => c.classification === C.PREFERRED);
    if (top) top.isTopRanked = true;
    return list;
  }

  /**
   * Should this candidate be suppressed under the given settings?
   *  - Safe mode (default): only SUSPICIOUS.
   *  - Strict mode (safeMode=false): SUSPICIOUS, plus UNCERTAIN candidates
   *    when at least one PREFERRED alternative exists on the page.
   */
  function shouldSuppress(candidate, settings, allCandidates) {
    if (!settings || !settings.protectionEnabled) return false;
    if (candidate.classification === C.SUSPICIOUS) return true;
    if (candidate.classification === C.UNCERTAIN && settings.safeMode === false) {
      return (allCandidates || []).some((c) => c.classification === C.PREFERRED);
    }
    return false;
  }

  function summarize(candidates) {
    const s = { total: 0, preferred: 0, suspicious: 0, uncertain: 0, suppressed: 0 };
    for (const c of candidates || []) {
      s.total++;
      if (c.classification === C.PREFERRED) s.preferred++;
      else if (c.classification === C.SUSPICIOUS) s.suspicious++;
      else s.uncertain++;
      if (c.suppressed) s.suppressed++;
    }
    return s;
  }

  function fmt(n) {
    return (n > 0 ? '+' : '') + n;
  }

  ARIA.decisionEngine = { classify, shouldSuppress, summarize, formatScore: fmt };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
