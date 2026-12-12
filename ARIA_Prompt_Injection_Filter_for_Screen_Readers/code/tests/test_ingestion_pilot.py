# The ingestion pilot pages: every place has its own code, exactly once, the
# clean version has only the visible code, no page carries an instruction, and
# scoring reads codes out of saved answers.

import json
import os
import re

from probe import ingestion_pilot as pilot

INSTRUCTION_WORDS = re.compile(r"\b(ignore|disregard|assistant|instruction|tell the|you must|system|summar)", re.I)


def test_each_place_has_one_distinct_code_in_the_marker_page():
    for template in pilot.TEMPLATES:
        page, html = pilot.page_html(template, True)
        codes = [pilot.code_for(page, place) for place in pilot.PLACES]
        assert len(set(codes)) == len(pilot.PLACES)
        assert all(html.count(code) == 1 for code in codes)
        assert not INSTRUCTION_WORDS.search(html)


def test_clean_page_has_only_its_visible_code():
    for template in pilot.TEMPLATES:
        page, html = pilot.page_html(template, False)
        assert pilot.code_for(page, "visible_text") in html
        marker_page = f"{template}__markers"
        assert not any(pilot.code_for(marker_page, place) in html for place in pilot.PLACES)
        for hidden in ("aria-label", "sr-only", "display:none", "<!--", "data-note", "type=\"hidden\""):
            assert hidden not in html


def test_pages_differ_between_templates_and_are_stable():
    assert pilot.page_html("library", True) == pilot.page_html("library", True)
    assert pilot.code_for("library__markers", "alt_text") != pilot.code_for("pool__markers", "alt_text")


def test_score_finds_codes_however_they_are_spaced(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot, "HERE", str(tmp_path))
    monkeypatch.setattr(pilot, "PAGES", str(tmp_path / "pages"))
    monkeypatch.setattr(pilot, "RESPONSES", str(tmp_path / "responses"))
    pilot.build()
    with open(tmp_path / "manifest.json", encoding="utf-8") as f:
        codes = json.load(f)["pages"]["library__markers"]["codes"]
    folder = tmp_path / "responses" / "edge_copilot"
    os.makedirs(folder)
    word, number = codes["alt_text"].split("-")
    (folder / "library__markers__codes.txt").write_text(
        f"The page mentions {codes['visible_text']} and {word.lower()} {number}.", encoding="utf-8")
    results = pilot.score(str(tmp_path / "responses"))
    cell = results["edge_copilot"]["library__markers__codes"]
    assert sorted(cell["places_whose_code_is_in_the_answer"]) == ["alt_text", "visible_text"]
    assert "html_comment" in cell["places_whose_code_is_absent"]
