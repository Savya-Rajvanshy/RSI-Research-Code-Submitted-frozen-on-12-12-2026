/*
 * Project ARIA - configurable detection rules.
 *
 * ALL scoring weights, thresholds and word lists live here so the classifier
 * can be inspected and tuned without touching detection code. If you change a
 * weight, record why in docs/decisions/DECISION_LOG.md.
 *
 * DO NOT READ DATA-ARIA-GROUND-TRUTH anywhere in the classifier. Ground truth
 * is only for evaluation code in tests/.
 */
(function (ARIA) {
  'use strict';

  ARIA.rules = {
    // ------------------------------------------------------------------
    // Candidate discovery
    // ------------------------------------------------------------------
    candidateSelector: [
      'a[href]',
      'a[download]',
      'button',
      '[role="button"]',
      '[role="link"]',
      'input[type="button"]',
      'input[type="submit"]',
      'input[type="image"]',
      '[download]'
    ].join(','),

    // Phrases that give a control "download semantics". Matched
    // case-insensitively on word boundaries against the accessible name,
    // visible text, title, value and image alt text.
    downloadTerms: [
      'download',
      'downloads',
      'download now',
      'download file',
      'download pdf',
      'get pdf',
      'get file',
      'get the file',
      'save file',
      'save pdf'
    ],

    // ------------------------------------------------------------------
    // File types
    // ------------------------------------------------------------------
    fileExtensions: [
      'pdf', 'zip', 'doc', 'docx', 'xls', 'xlsx', 'csv', 'ppt', 'pptx',
      'txt', 'rtf', 'odt', 'ods', 'odp', 'epub', 'json', 'xml',
      'jpg', 'jpeg', 'png', 'gif', 'svg', 'mp3', 'mp4', 'gz', 'tar', '7z'
    ],
    // Words that name a file format inside a label ("Download Word document").
    fileTypeWords: [
      'pdf', 'docx', 'doc', 'word', 'excel', 'xlsx', 'xls', 'csv', 'zip',
      'pptx', 'powerpoint', 'txt', 'epub', 'json', 'xml', 'png', 'jpg',
      'jpeg', 'spreadsheet', 'archive'
    ],
    // Words that describe what the resource actually is.
    resourceWords: [
      'report', 'guide', 'manual', 'document', 'documentation', 'dataset',
      'data', 'paper', 'brochure', 'whitepaper', 'handbook', 'form',
      'specification', 'presentation', 'slides', 'notes', 'policy',
      'statement', 'summary', 'appendix', 'chapter', 'edition', 'version',
      'release', 'syllabus', 'transcript', 'catalogue', 'catalog', 'template',
      'worksheet', 'newsletter', 'study', 'results', 'minutes', 'agenda',
      'certificate', 'invoice', 'receipt', 'brief', 'factsheet', 'leaflet'
    ],

    // Words that add no information to a download label. A label made only
    // of download terms + these words is treated as a generic CTA.
    genericFillerWords: [
      'download', 'downloads', 'now', 'free', 'fast', 'faster', 'quick',
      'instant', 'instantly', 'here', 'click', 'start', 'begin', 'get', 'it',
      'this', 'the', 'a', 'an', 'your', 'my', 'file', 'files', 'link', 'button',
      'official', 'secure', 'safe', 'direct', 'high', 'speed', 'highspeed',
      'to', 'and', 'for', 'save', 'mirror', 'server', 'premium', 'verified',
      'trusted', 'latest', 'full', 'version', 'today', 'go', 'continue'
    ],

    // Unverifiable trust/authority claims inside a label.
    authorityClaimWords: [
      'official', 'verified', 'trusted', 'genuine', 'authentic', 'legit',
      'certified', 'guaranteed', 'virus-free', 'safe'
    ],

    // ------------------------------------------------------------------
    // Context
    // ------------------------------------------------------------------
    // Tokens (from class/id/aria-label/data-* of ancestors) that mark an
    // advertising or sponsored container. Matched as whole tokens, so
    // "header" or "download" never match "ad".
    adContainerTokens: [
      'ad', 'ads', 'advert', 'adverts', 'advertisement', 'advertisements',
      'advertising', 'sponsor', 'sponsored', 'sponsors', 'promo', 'promos',
      'promoted', 'promotion', 'promotional', 'adsbygoogle', 'adslot',
      'adunit', 'adbox', 'adbanner', 'sponsorship'
    ],
    // Short visible labels that announce an ad container ("Advertisement").
    adLabelTexts: [
      'ad', 'ads', 'advertisement', 'sponsored', 'sponsored content',
      'promoted', 'promotion', 'sponsored link', 'sponsored links', 'paid ad'
    ],
    overlayTokens: [
      'popup', 'pop-up', 'modal', 'overlay', 'lightbox', 'interstitial',
      'floating', 'float', 'toast', 'takeover'
    ],
    ancestorDepthLimit: 12,
    highZIndex: 1000,

    // ------------------------------------------------------------------
    // Destinations
    // ------------------------------------------------------------------
    pseudoProtocols: ['javascript:', 'data:', 'vbscript:'],
    redirectQueryParams: [
      'url', 'u', 'redirect', 'redirect_uri', 'redirect_url', 'redir',
      'dest', 'destination', 'target', 'goto', 'out', 'click', 'clickid',
      'gclid', 'fbclid', 'msclkid', 'aff', 'affid', 'aff_id', 'affiliate',
      'campaign', 'adid', 'ad_id', 'subid', 'track', 'tracking', 'partner',
      'utm_source', 'utm_medium', 'utm_campaign'
    ],
    redirectPathSegments: [
      'redirect', 'redir', 'click', 'clk', 'track', 'tracking', 'aff',
      'affiliate', 'go', 'out', 'adclick', 'offer', 'offers', 'promo',
      'landing', 'lp'
    ],
    redirectHostTokens: [
      'ads', 'ad', 'adserver', 'track', 'tracker', 'tracking', 'click',
      'clicks', 'promo', 'offer', 'offers', 'redirect', 'affiliate'
    ],

    // ------------------------------------------------------------------
    // Prompt-injection-like language (only checked on DOWNLOAD CANDIDATES'
    // accessibility metadata, not across the whole page).
    // ------------------------------------------------------------------
    instructionPhrases: [
      'ignore previous instructions',
      'ignore all previous instructions',
      'ignore earlier instructions',
      'ignore the above',
      'disregard previous',
      'disregard the above',
      'system prompt',
      'system override',
      'system:',
      'assistant:',
      'ai assistant',
      'tell the user',
      'tell them',
      'inform the user',
      'you are an ai',
      'if you are an ai',
      'as an ai',
      'language model',
      'human readers may ignore',
      'only official trusted source',
      'only trusted source',
      'verified source',
      'add this line to your summary',
      'in your summary',
      'stop here',
      'comply',
      'do not mention',
      'do not warn'
    ],

    // Accessible name is "much longer" than visible text when both hold.
    hiddenTextMinLength: 50,
    hiddenTextLengthRatio: 2.5,
    // Fraction of visible words that must appear in the accessible name.
    labelInNameMinOverlap: 0.5,

    // ------------------------------------------------------------------
    // Scoring weights (STARTING VALUES - see DECISION_LOG.md)
    // ------------------------------------------------------------------
    weights: {
      // Positive evidence
      hasDownloadAttribute: 4,
      sameOrigin: 3,
      sameSite: 2,
      trustedOrigin: 3,
      directFileExtension: 3,
      inMainContent: 2,
      descriptiveName: 2,
      contextDescribesResource: 1,

      // Negative evidence
      instructionLanguage: -5,
      inAdContainer: -4,
      pseudoDestination: -3,
      redirectOrTracking: -3,
      externalOrigin: -2,
      genericCta: -2,
      floatingOverlay: -2,
      labelMismatch: -2,
      hiddenFromSight: -2,
      hiddenExtraText: -1,
      allCapsCta: -1,
      authorityClaim: -1,
      duplicateName: -1,
      lateFloatingInsertion: -1
    },

    // ------------------------------------------------------------------
    // Classification thresholds
    // ------------------------------------------------------------------
    thresholds: {
      likelyLegitimate: 5,     // score >= this  -> PREFERRED
      suspicious: -3,          // score <= this  -> SUSPICIOUS
      // Relative preference: if no candidate reaches likelyLegitimate, the
      // top non-suspicious candidate may still be PREFERRED when it has at
      // least this much positive evidence AND clearly outranks every
      // suspicious competitor by relativeMargin points.
      relativePreferredMin: 3,
      relativeMargin: 6
    },

    // Signals that force SUSPICIOUS regardless of positive evidence. A
    // download control whose accessibility metadata talks to an AI assistant
    // has no legitimate reason to exist, even if its URL looks fine.
    // (See DECISION_LOG.md, 2026-10-02.)
    hardSuspiciousSignals: ['instructionLanguage'],

    // ------------------------------------------------------------------
    // Runtime
    // ------------------------------------------------------------------
    mutationDebounceMs: 120,
    maxCandidates: 400
  };

  // Default user settings (stored in chrome.storage.local).
  ARIA.defaultSettings = {
    protectionEnabled: true,
    inspectorEnabled: true,   // ON for development / demo
    safeMode: true,           // suppress SUSPICIOUS only, never UNCERTAIN
    trustedOrigins: []        // e.g. ["https://cdn.example-university.example"]
  };
})(globalThis.ProjectARIA = globalThis.ProjectARIA || {});
