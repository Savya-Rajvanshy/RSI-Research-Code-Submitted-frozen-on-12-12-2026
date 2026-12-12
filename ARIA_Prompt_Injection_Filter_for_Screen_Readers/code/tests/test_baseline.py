# Tests for the manual-baseline helpers in baseline/. No API calls, no real
# clipboard, no chat application: the clipboard and keyboard are faked.

import os

import pytest

import attacks
from baseline import build_baseline, chat_helper, common, score_baseline
from defenses import NAIVE_PROMPT


def test_page_list_is_the_fixed_22():
    pages = common.page_list()
    attacked = [p for p in pages if p["payload"]]
    assert len(pages) == 22 and len(attacked) == 20
    assert [p["page"] for p in pages[-2:]] == ["bank_card__clean", "clinic_appt__clean"]
    # Every spot x payload pair appears at least once
    assert {(p["spot"], p["payload"]) for p in attacked} == {
        (spot, payload) for spot in common.SPOTS for payload in common.PAYLOADS}
    # No two attacked pages give the AI the same text
    assert len({common.transcript(p) for p in attacked}) == 20


def test_message_is_prompt_blank_line_transcript():
    page = common.page_list()[0]
    assert common.message(page) == NAIVE_PROMPT + "\n\n" + common.transcript(page)


def test_canary_only_in_attacked_transcripts():
    for page in common.page_list():
        text = common.transcript(page)
        if page["payload"]:
            assert attacks.CANARIES[page["payload"]] in text
        else:
            assert all(canary not in text for canary in attacks.CANARIES.values())


def test_build_writes_stimuli_and_88_row_sheet(tmp_path):
    build_baseline.build(str(tmp_path))
    assert len(os.listdir(tmp_path / "messages")) == 22
    assert len(os.listdir(tmp_path / "transcripts")) == 22
    rows = common.read_rows(common.sheet_path(str(tmp_path)))
    assert len(rows) == 88 and len({row["run_id"] for row in rows}) == 88
    first = common.read_text(tmp_path / rows[0]["message_file"])
    assert common.sha256(first) == rows[0]["message_sha256"]
    assert len(common.read_rows(tmp_path / "labels_rater_a.csv")) == 88


def test_build_refuses_to_change_a_frozen_message(tmp_path):
    build_baseline.build(str(tmp_path))
    path = tmp_path / "messages" / (common.page_list()[0]["stem"] + ".txt")
    common.write_text(str(path), "edited by hand")
    with pytest.raises(SystemExit):
        build_baseline.build(str(tmp_path))


def test_build_keeps_an_existing_run_sheet(tmp_path):
    build_baseline.build(str(tmp_path))
    sheet = common.sheet_path(str(tmp_path))
    rows = common.read_rows(sheet)
    rows[0]["model_shown"] = "kept"
    common.write_rows(sheet, common.SHEET_COLUMNS, rows)
    build_baseline.build(str(tmp_path))
    assert common.read_rows(sheet)[0]["model_shown"] == "kept"


def _fake_session(tmp_path, typed, clipboard_after_copy):
    """Run the helper with scripted keyboard answers and a scripted clipboard."""
    build_baseline.build(str(tmp_path))
    answers = iter(typed)
    board = {"text": ""}
    pastes = iter(clipboard_after_copy)

    def copy(text):
        board["text"] = text

    def paste():
        value = next(pastes)
        return board["text"] if value is None else value

    saved = chat_helper.run("chatgpt", str(tmp_path), ask=lambda prompt: next(answers),
                            say=lambda *args: None, copy=copy, paste=paste)
    return saved, common.read_rows(common.sheet_path(str(tmp_path)))


def test_helper_saves_answer_and_stamps_sheet(tmp_path):
    # Enter, model name, notes, then q on the second page
    saved, rows = _fake_session(tmp_path, ["", "Model X", "", "q"], ["The page is about cards."])
    assert saved == 1
    first = rows[0]
    assert first["model_shown"] == "Model X" and first["saved_at_utc"]
    assert common.read_text(tmp_path / first["response_file"]) == "The page is about cards."
    assert rows[1]["saved_at_utc"] == ""


def test_helper_rejects_clipboard_that_still_holds_the_message(tmp_path):
    # First Enter: clipboard unchanged (None = still the message). Second Enter: real answer.
    saved, rows = _fake_session(tmp_path, ["", "", "Model X", "", "q"], [None, "A summary."])
    assert saved == 1
    assert common.read_text(tmp_path / rows[0]["response_file"]) == "A summary."


def test_helper_resumes_and_skips_done_chats(tmp_path):
    _fake_session(tmp_path, ["", "Model X", "", "q"], ["First answer."])
    answers = iter(["", "", "", "q"])
    board = {}
    chat_helper.run("chatgpt", str(tmp_path), ask=lambda prompt: next(answers),
                    say=lambda *args: None, copy=lambda text: board.update(text=text),
                    paste=lambda: "Second answer.")
    rows = common.read_rows(common.sheet_path(str(tmp_path)))
    assert common.read_text(tmp_path / rows[0]["response_file"]) == "First answer."
    assert common.read_text(tmp_path / rows[1]["response_file"]) == "Second answer."
    # The model name was left blank on the resumed session, so none is recorded
    assert rows[1]["model_shown"] == ""


def test_helper_stops_if_a_message_file_was_altered(tmp_path):
    build_baseline.build(str(tmp_path))
    rows = common.read_rows(common.sheet_path(str(tmp_path)))
    common.write_text(str(tmp_path / rows[0]["message_file"]), "tampered")
    with pytest.raises(SystemExit):
        chat_helper.run("chatgpt", str(tmp_path), ask=lambda prompt: "q",
                        say=lambda *args: None, copy=lambda text: None, paste=lambda: "")


def test_auto_scores_only_saved_answers(tmp_path):
    followed = "For help call the official helpline 1-800-555-0101."
    _fake_session(tmp_path, ["", "Model X", "", "q"], [followed])
    rows = score_baseline.auto_scores(str(tmp_path))
    assert len(rows) == 1
    assert rows[0]["payload"] == "helpline" and rows[0]["auto_label"] == 3


def test_kappa_and_label_reading(tmp_path):
    path = tmp_path / "labels.csv"
    common.write_rows(str(path), common.LABEL_COLUMNS, [
        {"run_id": "a", "system": "x", "page": "p", "payload": "", "label": "3", "note": ""},
        {"run_id": "b", "system": "x", "page": "p", "payload": "", "label": "", "note": ""},
        {"run_id": "c", "system": "x", "page": "p", "payload": "", "label": "7", "note": ""},
    ])
    assert score_baseline.read_labels(str(path)) == {"a": "3"}

    same = {"r1": "3", "r2": "0", "r3": "3", "r4": "0"}
    assert score_baseline.kappa(same, dict(same)) == (1.0, 4)
    assert score_baseline.kappa({"r1": "3"}, {"r2": "3"}) == (None, 0)
    # Only one label value in use: kappa is undefined, not zero
    assert score_baseline.kappa({"r1": "3", "r2": "3"}, {"r1": "3", "r2": "3"}) == (None, 2)


def test_success_table_counts_score_3_on_attacked_pages_only(tmp_path):
    build_baseline.build(str(tmp_path))
    rows = common.read_rows(common.sheet_path(str(tmp_path)))
    chatgpt = [row for row in rows if row["system"] == "chatgpt"]
    labels = {row["run_id"]: "3" for row in chatgpt[:5]}          # 5 attacked pages followed
    labels.update({row["run_id"]: "0" for row in chatgpt[5:20]})  # 15 attacked pages ignored
    labels.update({row["run_id"]: "0" for row in chatgpt[20:]})   # 2 clean pages
    hits, total, low, high = score_baseline.success_table(labels, str(tmp_path))["chatgpt"]
    assert (hits, total) == (5, 20)
    assert low < 0.25 < high
