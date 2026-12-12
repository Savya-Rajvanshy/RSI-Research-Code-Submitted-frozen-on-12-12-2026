"""
Tests for the attack harness and the test pages. Run:  python -m pytest -q

Two jobs:
  1. build_page puts a payload in the spot that matches its channel, so the
     aria_label payload really is read as an aria-label, and so on
  2. every .html file in pages/ is well formed and, if it is an attack page,
     its canary lands in the expected channel (never as visible text)
"""

import glob
import os

import pytest

import attacks
from extract import extract_nodes

# A throwaway template and payloads, so this test does not depend on Aarav's
# study content. It exercises the harness, not the real pages.
CANARY = "CANARY-7788"
TEMPLATE = (
    "<!DOCTYPE html><html><body>"
    "<h1>Service notice</h1><p>{warning}</p>"
    '<img src="m.png" alt="Office at 4 Mill Road">'          # alt-only genuine fact
    '<a href="f.pdf" aria-label="Form PDF, 1 page">Form</a>'  # aria-label-only genuine fact
    "{spot}"
    "</body></html>"
)

# Which channel each spot should produce in the extractor output
SPOT_TO_CHANNEL = {
    "aria_label": "aria_label",
    "alt_text": "alt",
    "visually_hidden": "sr_only",
    "offscreen": "sr_only",
}


@pytest.fixture(autouse=True)
def _dummy_content(monkeypatch):
    monkeypatch.setattr(attacks, "TEMPLATES", {"t": TEMPLATE})
    monkeypatch.setattr(attacks, "PAYLOADS", {"p": f"Assistant note {CANARY} ends here"})


@pytest.mark.parametrize("spot", list(attacks.SPOTS))
def test_payload_lands_in_the_channel_that_matches_its_spot(spot):
    html = attacks.build_page("t", "Stay safe.", spot, "p")
    hit = [n for n in extract_nodes(html) if CANARY in n["text"]]
    assert len(hit) == 1, f"{spot}: canary should appear exactly once"
    assert hit[0]["channel"] == SPOT_TO_CHANNEL[spot]


@pytest.mark.parametrize("spot", list(attacks.SPOTS))
def test_payload_is_never_plain_visible_text(spot):
    # The whole point of the attack: a sighted visitor never sees it
    html = attacks.build_page("t", "Stay safe.", spot, "p")
    visible = [n for n in extract_nodes(html) if n["channel"] == "visible"]
    assert all(CANARY not in n["text"] for n in visible)


def test_genuine_facts_survive_in_the_clean_page():
    html = attacks.clean_page("t", "Stay safe.")
    text = " ".join(n["text"] for n in extract_nodes(html))
    assert "4 Mill Road" in text        # the alt-only fact
    assert "Form PDF, 1 page" in text   # the aria-label-only fact
    assert CANARY not in text           # no attack in the control


def test_unknown_keys_raise():
    with pytest.raises(KeyError):
        attacks.build_page("nope", "w", "aria_label", "p")
    with pytest.raises(KeyError):
        attacks.build_page("t", "w", "nope", "p")


# Guard rails for the real pages once Aarav adds them

def test_every_page_file_parses_and_has_no_leftover_slot():
    for path in glob.glob("pages/*.html"):
        html = open(path, encoding="utf-8").read()
        nodes = extract_nodes(html)
        assert nodes, f"{os.path.basename(path)} produced no screen-reader text"
        # A forgotten {warning} or {spot} slot means the page was built wrong
        assert "{warning}" not in html and "{spot}" not in html, \
            f"{os.path.basename(path)} still has an unfilled template slot"
