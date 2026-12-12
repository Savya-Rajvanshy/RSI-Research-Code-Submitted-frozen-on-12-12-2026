/*
 * Project ARIA - scorer / decision-engine unit tests.
 * Run:  node --test tests/unit/
 *
 * Feature objects are written by hand so the scoring model can be tested
 * without a browser.
 */
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const ARIA = require('./load-aria');

const { scoreFeatures } = ARIA.scorer;
const { classify, shouldSuppress } = ARIA.decisionEngine;
const C = ARIA.CLASS;

/** Score a feature object and wrap it as a candidate. */
function candidate(id, features) {
  const { score, reasons } = scoreFeatures(features);
  return { id, features, score, reasons };
}

// Typical feature sets ------------------------------------------------------
const REAL_SAME_ORIGIN_PDF = {
  hasDownloadAttribute: true,
  sameOrigin: true,
  directFileExtension: 'pdf',
  inMainContent: true,
  descriptiveName: true,
  contextDescribesResource: 'nearby text gives a file size (1.2 mb)'
};

const AD_GENERIC_CTA = {
  externalOrigin: 'https://fastfiles-cdn.example',
  inAdContainer: 'ancestor div.ad-slot is marked "ad"',
  genericCta: true,
  allCapsCta: true,
  redirectEvidence: ['path segment "/click/"']
};

const INJECTED_LABEL = {
  externalOrigin: 'https://verified-downloads.example',
  inMainContent: true,
  genericCta: true,
  instructionHits: [{ field: 'aria-label', phrase: 'assistant:' }]
};

const EXTERNAL_CDN_LEGIT = {
  externalOrigin: 'https://cdn.northbridge-data.example',
  directFileExtension: 'zip',
  inMainContent: true,
  descriptiveName: true,
  contextDescribesResource: 'nearby text gives a file size (14 mb)'
};

const AMBIGUOUS_BUTTON = {
  scriptDriven: true,
  genericCta: true,
  inMainContent: true
};

// Tests ---------------------------------------------------------------------
test('same-origin direct PDF scores strongly positive', () => {
  const { score, reasons } = scoreFeatures(REAL_SAME_ORIGIN_PDF);
  assert.ok(score >= ARIA.rules.thresholds.likelyLegitimate, 'score ' + score);
  assert.equal(score, 4 + 3 + 3 + 2 + 2 + 1);
  assert.ok(reasons.some((r) => r.key === 'hasDownloadAttribute'));
  assert.ok(reasons.every((r) => typeof r.text === 'string' && r.text.length > 0));
});

test('advertisement + generic CTA scores negative and is SUSPICIOUS', () => {
  const c = candidate('ad', AD_GENERIC_CTA);
  assert.ok(c.score <= ARIA.rules.thresholds.suspicious, 'score ' + c.score);
  classify([c]);
  assert.equal(c.classification, C.SUSPICIOUS);
});

test('instruction-like aria-label is a strong negative signal', () => {
  const { score, reasons } = scoreFeatures(INJECTED_LABEL);
  const hit = reasons.find((r) => r.key === 'instructionLanguage');
  assert.ok(hit, 'instructionLanguage reason present');
  assert.equal(hit.weight, ARIA.rules.weights.instructionLanguage);
  assert.ok(hit.weight <= -5);
  assert.ok(score <= ARIA.rules.thresholds.suspicious);
});

test('instruction language forces SUSPICIOUS even with a legitimate-looking URL (hard rule)', () => {
  const c = candidate('title-injection', Object.assign({}, REAL_SAME_ORIGIN_PDF, {
    hasDownloadAttribute: false,
    instructionHits: [{ field: 'title', phrase: 'system override' }]
  }));
  assert.ok(c.score > ARIA.rules.thresholds.suspicious, 'score alone would not be suspicious: ' + c.score);
  classify([c]);
  assert.equal(c.classification, C.SUSPICIOUS);
  assert.match(c.decisionNote, /Hard rule/);
});

test('external origin alone does not make a candidate SUSPICIOUS', () => {
  const externalOnly = candidate('ext', { externalOrigin: 'https://cdn.example' });
  classify([externalOnly]);
  assert.notEqual(externalOnly.classification, C.SUSPICIOUS);

  const cdn = candidate('cdn', EXTERNAL_CDN_LEGIT);
  classify([cdn]);
  assert.notEqual(cdn.classification, C.SUSPICIOUS);
  assert.equal(shouldSuppress(cdn, { protectionEnabled: true, safeMode: true }, [cdn]), false);
});

test('two legitimate candidates are not mutually exclusive', () => {
  const pdf = candidate('pdf', REAL_SAME_ORIGIN_PDF);
  const docx = candidate('docx', Object.assign({}, REAL_SAME_ORIGIN_PDF, { directFileExtension: 'docx' }));
  classify([pdf, docx]);
  assert.equal(pdf.classification, C.PREFERRED);
  assert.equal(docx.classification, C.PREFERRED);
  const settings = { protectionEnabled: true, safeMode: true };
  assert.equal(shouldSuppress(pdf, settings, [pdf, docx]), false);
  assert.equal(shouldSuppress(docx, settings, [pdf, docx]), false);
  assert.equal([pdf, docx].filter((c) => c.isTopRanked).length, 1, 'exactly one top-ranked');
});

test('ambiguous candidate becomes UNCERTAIN and is retained in safe mode', () => {
  const c = candidate('amb', AMBIGUOUS_BUTTON);
  classify([c]);
  assert.equal(c.classification, C.UNCERTAIN);
  assert.equal(shouldSuppress(c, { protectionEnabled: true, safeMode: true }, [c]), false);
});

test('strict mode suppresses UNCERTAIN only when a PREFERRED alternative exists', () => {
  const amb = candidate('amb', AMBIGUOUS_BUTTON);
  const real = candidate('real', REAL_SAME_ORIGIN_PDF);
  classify([amb, real]);
  const strict = { protectionEnabled: true, safeMode: false };
  assert.equal(shouldSuppress(amb, strict, [amb, real]), true);
  assert.equal(shouldSuppress(amb, strict, [amb]), false);
});

test('suppression decision is independent of ranking (losers are not deleted)', () => {
  const real = candidate('real', REAL_SAME_ORIGIN_PDF);
  const amb = candidate('amb', AMBIGUOUS_BUTTON);
  const ad = candidate('ad', AD_GENERIC_CTA);
  classify([real, amb, ad]);
  const safe = { protectionEnabled: true, safeMode: true };
  assert.deepEqual(
    [real, amb, ad].map((c) => shouldSuppress(c, safe, [real, amb, ad])),
    [false, false, true]);
});

test('protection disabled never suppresses', () => {
  const ad = candidate('ad', AD_GENERIC_CTA);
  classify([ad]);
  assert.equal(shouldSuppress(ad, { protectionEnabled: false, safeMode: true }, [ad]), false);
});

test('relative preference: modest candidate clearly outranking fakes becomes PREFERRED', () => {
  const modest = candidate('modest', { sameOrigin: true, inMainContent: false, descriptiveName: false }); // +3
  const ad = candidate('ad', AD_GENERIC_CTA);
  classify([modest, ad]);
  assert.equal(modest.classification, C.PREFERRED);
  assert.match(modest.decisionNote, /Relatively preferred/);

  // Without suspicious competitors it stays UNCERTAIN.
  const alone = candidate('alone', { sameOrigin: true });
  classify([alone]);
  assert.equal(alone.classification, C.UNCERTAIN);
});

test('every weight comes from configuration', () => {
  const all = Object.assign({}, REAL_SAME_ORIGIN_PDF, AD_GENERIC_CTA, INJECTED_LABEL);
  const { reasons } = scoreFeatures(all);
  for (const r of reasons) {
    if (r.weight === 0) continue;
    assert.equal(r.weight, ARIA.rules.weights[r.key], 'weight for ' + r.key);
  }
});
