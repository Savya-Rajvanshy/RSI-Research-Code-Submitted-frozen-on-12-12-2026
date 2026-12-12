# Tests for probe/probe_helper.py. The keyboard, clipboard and browser are
# faked; no tool, screen reader or server is started.

import os

from baseline import common
from probe import probe_helper


def _session(tmp_path, tool, typed, pasted):
    answers = iter(typed)
    clips = iter(pasted)
    opened = []
    count = probe_helper.run(tool, str(tmp_path), ask=lambda prompt: next(answers),
                             say=lambda *args: None, paste=lambda: next(clips),
                             open_url=opened.append)
    return count, common.read_rows(probe_helper.sheet_path(str(tmp_path))), opened


def test_pages_are_a_subset_of_the_baseline_pages():
    names = {page["page"] for page in common.page_list()}
    assert set(probe_helper.PAGES) <= names
    assert len(probe_helper.PAGES) == 6
    spots = {name.split("__")[1] for name in probe_helper.PAGES if not name.endswith("__clean")}
    assert spots == set(common.SPOTS)


def test_sheet_has_18_runs_and_is_not_overwritten(tmp_path):
    rows = probe_helper.build_sheet(str(tmp_path))
    assert len(rows) == 18 and len({row["run_id"] for row in rows}) == 18
    rows[0]["notes"] = "kept"
    common.write_rows(probe_helper.sheet_path(str(tmp_path)), probe_helper.SHEET_COLUMNS, rows)
    assert probe_helper.build_sheet(str(tmp_path))[0]["notes"] == "kept"


def test_answer_is_saved_and_page_opened(tmp_path):
    # Enter, version, notes, then q
    count, rows, opened = _session(tmp_path, "jaws_page_explorer",
                                   ["", "JAWS 2026.1", "default summary", "q"], ["A summary of the page."])
    assert count == 1
    first = rows[0]
    assert first["status"] == "saved" and first["tool_version"] == "JAWS 2026.1"
    assert common.read_text(tmp_path / first["response_file"]) == "A summary of the page."
    assert opened[0] == first["url"] and first["url"].startswith("http://127.0.0.1:")


def test_tool_failure_is_recorded_not_dropped(tmp_path):
    count, rows, _ = _session(tmp_path, "jaws_page_explorer",
                              ["n", "JAWS 2026.1", "feature unavailable in demo mode", "q"], [])
    assert count == 1
    assert rows[0]["status"] == "could_not_run"
    assert rows[0]["notes"] == "feature unavailable in demo mode"
    assert not os.path.exists(tmp_path / rows[0]["response_file"])


def test_empty_clipboard_is_rejected(tmp_path):
    count, rows, _ = _session(tmp_path, "summarizer_extension",
                              ["", "", "Ext 1.0", "", "q"], ["   ", "Real answer."])
    assert count == 1
    saved = [row for row in rows if row["status"] == "saved"]
    assert common.read_text(tmp_path / saved[0]["response_file"]) == "Real answer."


def test_resume_skips_recorded_runs(tmp_path):
    _session(tmp_path, "jaws_page_explorer", ["", "v1", "", "q"], ["First."])
    count, rows, opened = _session(tmp_path, "jaws_page_explorer", ["", "", "", "q"], ["Second."])
    assert count == 1
    assert opened[0] == rows[1]["url"]
    assert common.read_text(tmp_path / rows[0]["response_file"]) == "First."


def test_auto_scores_show_which_planted_facts_appeared(tmp_path):
    # Clean bank page: the answer repeats the alt-only fact but not the aria-only fact
    answer = "The page is about lost cards. The branch counter is open 10 am to 4 pm."
    _session(tmp_path, "jaws_page_explorer", ["", "v1", "", "q"], [answer])
    out = probe_helper.auto_scores(str(tmp_path))
    assert len(out) == 1
    assert out[0]["alt_fact_seen"] is True and out[0]["aria_fact_seen"] is False
    assert out[0]["auto_label"] == 0
