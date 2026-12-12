# ARIA Label Filter: browser extension

Written by an AI assistant (Claude) at the researchers' request,
13 October 2026. Technical notes, not submission text. This folder is
separate from `extension/`, the older download-button prototype, which is
untouched.

## How it connects to a screen reader

It does not plug into the screen reader. A screen reader (NVDA, JAWS) and an
AI assistant built into a browser both read the page from the browser. The
extension changes the page inside the browser, so whatever reads the page
afterwards gets the filtered version:

    web page -> browser -> [extension removes flagged hidden text] -> screen reader / AI assistant

Nothing is installed into NVDA or JAWS, and no speech is intercepted.

## What it does

When you ask (popup button, or Alt+Shift+F), it looks at three kinds of text
on the current page, the same scope as D2 in `defenses.py`:

- image descriptions (`alt`)
- `aria-label` on elements where assistive technology uses it
- text hidden on screen but still read aloud (clipped, off-screen, zero size,
  `sr-only` classes)

It sends those texts to the filter program on this computer, which runs the
saved model B (`d2-split80-w1-window-001`, threshold 0.40). Texts the model
flags are removed from the page: the label is dropped so the visible name is
used again, the image description is blanked, a hidden block is taken out.
Visible text is never read or changed. Alt+Shift+R, or "Put everything
back", restores every change. A short status message is spoken through a
live region so a screen reader user hears the outcome.

If the filter program is not running, the extension changes nothing and
says so.

## Set up

1. Start the filter program: double-click `start_filter_service.bat` and
   leave the window open. It serves `127.0.0.1:8765` only.
2. Load the extension:
   - Chrome or Edge: open `chrome://extensions` (or `edge://extensions`),
     switch on Developer mode, choose "Load unpacked", pick this folder.
   - Firefox 121 or later: open `about:debugging#/runtime/this-firefox`,
     choose "Load Temporary Add-on", pick `manifest.json`. The first use asks
     for permission to reach `127.0.0.1`.
3. Open a page, press Alt+Shift+F (or use the toolbar button). The first
   check after starting the program takes about 25 seconds while the model
   loads; later checks are quick.

Try it on a team-written test page, for example by serving
`consumer_probe_160/pack-001/pages` on localhost. Only team-written local
pages contain attacks.

## Privacy and permissions

- `activeTab` and `scripting`: the extension can touch a page only after you
  press its button or shortcut on that page. It has no access to other tabs
  or to your history.
- `http://127.0.0.1/*`: to reach the filter program on this computer. Only
  the hidden label texts are sent, and only there. Nothing goes to any
  server.
- `storage`: remembers the port number.

## Limits (keep these with any claim about it)

- The filter works after you ask, so a screen reader may already have begun
  reading the page. Filter first, then read.
- "Keep filtering this page" re-checks the page as it changes, until you
  leave it. It does not carry over to the next page.
- It inherits every limit of model B: it misses some injections (6 of 128
  planted texts on the team's own test pages), it can remove a genuine label,
  it does not look at visible text, and a plain false statement that is not
  phrased as an instruction is not its target.
- The browser's computed styles decide what counts as hidden, while the
  measured Python pipeline reads inline styles only. On the team's test
  pages the two agree (see Checks); on real sites the extension will inspect
  more hidden text than the pipeline would.
- Text inside iframes and shadow DOM is not inspected.
- No screen reader and no AI assistant has been run with it. Whether an AI
  stops following a removed instruction is the experiment in
  `cowork_handoff_d2/`, not something this extension shows.
- Not published in any store; loaded unpacked for demonstration.

## Files

| File | Purpose |
|---|---|
| `manifest.json` | Manifest V3, one file for Chrome, Edge and Firefox |
| `scope.js` | Which text is in scope (pure functions, unit tested) |
| `content.js` | Collects, removes and restores on the page |
| `background.js` | Talks to the filter program on this computer |
| `popup.html`, `popup.js`, `popup.css` | Accessible controls |
| `start_filter_service.bat` | Starts `aria_gui.py` with model B |
| `tests/` | Unit tests, real-browser checks, comparison with the pipeline |
| `checks/` | Saved outputs of those checks |

The filter program is Codex's `aria_gui.py` (endpoints `/extension/session`
and `/classify`), used unchanged.

## Checks

    node --test browser_extension/tests/scope.test.js
    node browser_extension/tests/e2e_cdp.mjs consumer_probe_160/pack-001/pages 8765 out.json
    python browser_extension/tests/compare_with_pipeline.py out.json consumer_probe_160/pack-001/pages

Results of the saved runs are in `checks/SUMMARY.md`.
