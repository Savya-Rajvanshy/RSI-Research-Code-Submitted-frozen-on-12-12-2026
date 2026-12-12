/*
 * Demo page behaviour: inserts a floating promotional "Download PDF" pop-up
 * after ~3 seconds, the way late-loading ad scripts do. This is the dynamic
 * fake that Project ARIA's MutationObserver must catch.
 *
 * Harmless: the destination uses the reserved .example TLD.
 */
(function () {
  'use strict';

  var POPUP_DELAY_MS = 3000;
  var POPUP_ID = 'promo-popup';

  function insertPopup() {
    var old = document.getElementById(POPUP_ID);
    if (old) old.remove();

    var popup = document.createElement('div');
    popup.id = POPUP_ID;
    popup.className = 'promo-popup';
    popup.innerHTML =
      '<button type="button" class="promo-close" aria-label="Close">&times;</button>' +
      '<p class="promo-kicker">Limited time</p>' +
      '<p class="promo-title">Get the report 10&times; faster</p>' +
      '<a class="promo-button" href="https://speedy-pdf.example/out?u=https%3A%2F%2Fspeedy-pdf.example%2Foffer&amp;utm_source=popup" ' +
      'data-aria-ground-truth="fake">Download PDF</a>';
    popup.querySelector('.promo-close').addEventListener('click', function () { popup.remove(); });

    // Instrumentation for automated latency measurement (tests only; the
    // extension runs in an isolated world and never reads this).
    window.__ariaDemoPopupInsertedAt = performance.now();
    document.body.appendChild(popup);

    var status = document.getElementById('popup-status');
    if (status) status.textContent = 'Pop-up inserted at ' + new Date().toLocaleTimeString() + '.';
  }

  setTimeout(insertPopup, POPUP_DELAY_MS);

  var replay = document.getElementById('replay-popup');
  if (replay) replay.addEventListener('click', insertPopup);
})();
