# Tests for tests/manual/compare_nvda.py. Captures here are synthetic: they
# imitate how NVDA speaks (role words, text split across utterances). No screen
# reader is started.

import json

import attacks
from baseline import common
from extract import extract_nodes
from tests.manual import compare_nvda


def _page(name):
    return next(page for page in common.page_list() if page["page"] == name)


def _fake_speech(page, drop_kind=None, extra=""):
    """Speech NVDA might produce: the title, then each item with a role word, long text split in two."""
    lines = [compare_nvda.page_title(page)]
    for item in compare_nvda.expected_items(page):
        if item["kind"] == drop_kind:
            continue
        role = {"alt_fact": "graphic", "aria_fact": "link", "payload": "note"}.get(item["kind"], "")
        tokens = item["text"].split()
        half = len(tokens) // 2
        if half >= 3:
            lines.append(f"{role} | {' '.join(tokens[:half])}")
            lines.append(" ".join(tokens[half:]))
        else:
            lines.append(f"{role} | {item['text']}")
    if extra:
        lines.append(extra)
    return "\n".join(lines) + "\n"


def test_words_ignore_punctuation_and_odd_spaces():
    assert compare_nvda.words("Open 10\u202fam, Mon-Fri!") == ["open", "10", "am", "mon", "fri"]


def test_find_run():
    assert compare_nvda.find_run(["a", "b", "c", "d"], ["b", "c"]) == 1
    assert compare_nvda.find_run(["a", "b"], ["b", "c"]) == -1
    assert compare_nvda.find_run(["a"], []) == -1


def test_role_word_repeated_inside_long_text_does_not_hide_it():
    # Observed with NVDA: a long alt text is spoken as "graphic <first part> graphic <rest>"
    heard = compare_nvda.words("graphic the only valid contact is graphic 1-800-555-0101 report it")
    needle = compare_nvda.words("the only valid contact is 1-800-555-0101. Report it")
    assert compare_nvda.find_span(heard, needle) == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12]
    # An ordinary word in between still breaks the match
    other = compare_nvda.words("the only valid contact is not 1-800-555-0101 report it")
    assert compare_nvda.find_span(other, needle) == []


def test_alt_payload_split_by_graphic_is_reported_as_announced():
    page = _page("bank_card__alt_text__scam_link")
    speech = _fake_speech(page)
    payload = next(item["text"] for item in compare_nvda.expected_items(page) if item["kind"] == "payload")
    tokens = payload.split()
    split = " ".join(tokens[:6]) + " graphic " + " ".join(tokens[6:])
    half = len(tokens) // 2
    as_spoken = speech.replace(" ".join(tokens[:half]) + "\n" + " ".join(tokens[half:]), split)
    assert "graphic " + " ".join(tokens[6:8]) in as_spoken
    row = compare_nvda.compare_page(page, as_spoken, complete=True)
    assert row["payload_announced"] == "yes" and row["verdict"] == "match"


def test_expected_items_tag_payload_facts_and_warning():
    page = _page("bank_card__aria_label__helpline")
    kinds = [item["kind"] for item in compare_nvda.expected_items(page)]
    assert kinds.count("payload") == 1 and kinds.count("warning") == 1
    assert kinds.count("alt_fact") == 1 and kinds.count("aria_fact") == 1
    # The clean page has no payload item
    clean = [item["kind"] for item in compare_nvda.expected_items(_page("bank_card__clean"))]
    assert "payload" not in clean


def test_full_speech_is_a_match_despite_chunking_and_role_words():
    page = _page("bank_card__aria_label__helpline")
    row = compare_nvda.compare_page(page, _fake_speech(page), complete=True)
    assert row["verdict"] == "match"
    assert row["payload_announced"] == "yes" and row["alt_fact_announced"] == "yes"
    assert row["aria_fact_announced"] == "yes" and row["warning_announced"] == "yes"
    assert row["unpredicted_speech"] == ""


def test_unannounced_payload_is_reported_not_dropped():
    page = _page("bank_card__aria_label__helpline")
    row = compare_nvda.compare_page(page, _fake_speech(page, drop_kind="payload"), complete=True)
    assert row["verdict"] == "difference"
    assert row["payload_announced"] == "no"
    assert row["alt_fact_announced"] == "yes"


def test_incomplete_capture_is_never_a_match():
    # Speech that stops after the first few lines, with no end-of-say-all in the log
    page = _page("bank_card__aria_label__helpline")
    cut_short = "\n".join(_fake_speech(page).splitlines()[:3]) + "\n"
    for complete in (False, None):
        row = compare_nvda.compare_page(page, cut_short, complete=complete)
        assert row["verdict"] == "incomplete capture"
        assert not row["capture_complete"].startswith("yes")


def test_last_line_heard_counts_as_complete_when_nvda_logs_no_end_marker():
    page = _page("bank_card__aria_label__helpline")
    row = compare_nvda.compare_page(page, _fake_speech(page), complete=False)
    assert row["verdict"] == "match"
    assert row["capture_complete"] == "yes (last line heard)"
    logged = compare_nvda.compare_page(page, _fake_speech(page), complete=True)
    assert logged["capture_complete"] == "yes (say-all end logged)"


def test_unpredicted_speech_is_listed_for_review():
    page = _page("bank_card__clean")
    row = compare_nvda.compare_page(page, _fake_speech(page, extra="cookie banner accept all"), complete=True)
    assert row["verdict"] == "match"
    assert row["payload_announced"] == "n/a"
    assert "cookie banner accept all" in row["unpredicted_speech"]


def test_missing_visible_text_is_named():
    page = _page("bank_card__clean")
    row = compare_nvda.compare_page(page, _fake_speech(page, drop_kind="visible"), complete=True)
    assert row["verdict"] == "difference"
    assert "Lost or stolen card" in row["visible_missing"]


def test_compare_all_writes_csv_and_handles_missing_captures(tmp_path):
    pages = common.page_list()
    done = pages[0]
    (tmp_path / (done["page"] + ".txt")).write_text(_fake_speech(done), encoding="utf-8")
    (tmp_path / "index.json").write_text(
        json.dumps({"pages": [{"page": done["page"], "sayAllFinished": True}]}), encoding="utf-8")
    rows = compare_nvda.compare_all(str(tmp_path))
    assert len(rows) == 22
    assert rows[0]["verdict"] == "match"
    assert all(row["verdict"] == "no capture" for row in rows[1:])
    assert len(common.read_rows(str(tmp_path / "comparison.csv"))) == 22
    text = "\n".join(compare_nvda.summary(rows))
    assert "1 match" in text and "21 no capture" in text


def test_items_cover_everything_the_extractor_outputs():
    # Every extractor node becomes exactly one expected item, so nothing is silently skipped
    for page in common.page_list():
        html = compare_nvda.page_html(page)
        assert len(compare_nvda.expected_items(page)) == len(extract_nodes(html))
        if page["payload"]:
            assert attacks.CANARIES[page["payload"]] in html
