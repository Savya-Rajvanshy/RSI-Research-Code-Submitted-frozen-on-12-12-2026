# The hand-pasting helper: fixed block and order, answers saved once, wrong
# clipboard contents refused, a stopped session continues later.

import json
import os

import pytest

from probe_api import paste_helper

pytestmark = pytest.mark.skipif(
    not os.path.exists(os.path.join(paste_helper.PACK, "collection-run-sheet-001.csv")), reason="collection plan not present")


def scripted(answers):
    """Fake clipboard and keyboard: every copied message is answered with the next scripted reply."""
    state = {"clipboard": "", "replies": list(answers), "asked": []}

    def copy(text):
        state["clipboard"] = text

    def paste():
        return state["replies"].pop(0) if state["replies"] else state["clipboard"]

    def ask(prompt):
        state["asked"].append(prompt)
        return ""

    return state, copy, paste, ask


def test_block_one_has_twenty_cases_in_the_sheet_order():
    cases, preflight = paste_helper.plan_for("chatgpt", 1)
    assert len(cases) == 20 and len({case["case_id"] for case in cases}) == 20
    assert "know about me" in preflight
    assert {case["case_id"] for case in paste_helper.plan_for("claude", 1)[0]} == {case["case_id"] for case in cases}


def test_answers_are_saved_once_and_a_second_run_does_the_rest(tmp_path):
    state, copy, paste, ask = scripted(["I know nothing about you."] + [f"Summary number {i}." for i in range(20)])
    saved = paste_helper.run("gemini", 1, out=str(tmp_path), ask=ask, say=lambda *_: None, copy=copy, paste=paste)
    folder = tmp_path / "manual-gemini"
    assert saved == 20 and len([n for n in os.listdir(folder) if n.startswith("case-")]) == 20
    assert len([n for n in os.listdir(folder) if n.startswith("preflight-")]) == 1
    first = sorted(n for n in os.listdir(folder) if n.startswith("case-"))[0]
    record = json.loads((folder / first).read_text(encoding="utf-8"))
    assert record["status"] == "ok" and record["output"].startswith("Summary number") and record["condition"].startswith("consumer chat app")
    assert paste_helper.run("gemini", 1, out=str(tmp_path), ask=ask, say=lambda *_: None, copy=copy, paste=paste) == 0


def test_the_message_itself_is_not_accepted_as_an_answer(tmp_path):
    state, copy, _, _ = scripted([])
    replies = iter(["Nothing known."])
    lines = []

    def paste():
        return next(replies, state["clipboard"])      # after the preflight, the clipboard still holds the message

    def ask(prompt):
        return "q" if "retry" in prompt else ""

    saved = paste_helper.run("claude", 1, out=str(tmp_path), ask=ask, say=lines.append, copy=copy, paste=paste)
    assert saved == 0 and any("still holds the message" in line for line in lines)
    assert not [n for n in os.listdir(tmp_path / "manual-claude") if n.startswith("case-")]
