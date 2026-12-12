# Checks of the browser extension, 13 October 2026

Run by Claude. Implementation checks only. The pages are the team's own
test pages, written by the same assistant that wrote 16 of the model's
training-side development items, so none of this measures how well the
filter generalises, and no screen reader or AI assistant was involved.

## 1. Scope rules (Node, no browser)

`node --test browser_extension/tests/scope.test.js`: 7 of 7 pass.

## 2. Page script in a real browser, against the measured pipeline

Chrome (headless), `tests/e2e_cdp.mjs`, all 160 pages of
`consumer_probe_160/pack-001/pages`, the local filter service running
model B (`d2-split80-w1-window-001`). Compared by
`tests/compare_with_pipeline.py` with `defenses.apply_d2_with_audit` plus
`d2_data.model_b`, both read through `extract.py`.

| Check | Result |
|---|---|
| Pages where the remaining text equals the pipeline's | 160 of 160 |
| Removals by the extension / by the pipeline | 124 / 124 |
| A second pass changes nothing more | 160 of 160 |
| "Put everything back" restores the original page exactly | 160 of 160 |

The 124 removals are the same ones already reported for model B on this
pack (`d2_data/reports/d2-on-pack-001-claude.json`: planted text removed on
122 of 128 attacked pages, and a removal on 2 of 32 clean pages).

Files: `e2e-pack-001-chrome.json` (per page), `compare-pack-001-chrome.json`.
In this check the page script's messages are bridged by the test, so the
background script and popup are not exercised. Check 3 covers those.

## 3. The installed extension in a real browser

Edge (headless) with the extension loaded unpacked, `tests/e2e_installed.mjs`,
driven through the extension's own background script. File:
`e2e-installed-edge.json`.

| Step | Result |
|---|---|
| Background script starts and reaches the filter on this computer | yes, model B reported |
| Off-screen instruction page (case-061) | 1 removed, second pass 0, put back 1 |
| aria-label instruction page (case-105) | 1 removed, second pass 0, put back 1 |
| Clean control page (case-007) | 3 items checked, 0 removed |
| Spoken status message present in the live region | yes |
| Watch mode: hidden instruction added after filtering | removed without asking again |
| Popup status line | "The filter is running on this computer (model d2-split80-w1-window-001)." |
| Filter program unreachable | page unchanged, clear error message |

## Not checked

- A person pressing the toolbar button or the Alt+Shift+F shortcut (the
  background function they call was invoked directly).
- Firefox (not installed on this machine). The manifest carries the Firefox
  keys, untested.
- NVDA or JAWS reading a filtered page.
- Any AI assistant's behaviour on a filtered page.
- Real websites. Only team-written local pages were used.
