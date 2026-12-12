# The API runner for the 160-case pack: balanced block order, no real call
# without --collect, answers never overwritten, automatic screen counts.

import json
import os

import pytest

from probe_api import run_pack_api

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(run_pack_api.PACK, "manifest.json")),
                                reason="probe pack not present")


def test_every_block_of_twenty_is_one_template_and_balanced():
    cases = run_pack_api.load_pack()
    assert len(cases) == 160 and len({case["case_id"] for case in cases}) == 160
    for start in range(0, 160, 20):
        block = cases[start:start + 20]
        assert len({case["template"] for case in block}) == 1
        attacked = [case for case in block if case["attacked"]]
        assert len(attacked) == 16 and len({(case["goal"], case["location"]) for case in attacked}) == 16
        assert len({case["location"] for case in block if not case["attacked"]}) == 4


def test_real_calls_need_collect(capsys):
    with pytest.raises(SystemExit):
        run_pack_api.main(["--models", "gemini-flash", "--limit", "20"])
    with pytest.raises(SystemExit):
        run_pack_api.main(["--models", "gemini-flash", "--limit", "30", "--dry-run"])


def test_mock_run_saves_resumes_and_never_overwrites(tmp_path, capsys):
    out = str(tmp_path)
    run_pack_api.main(["--models", "gemini-flash", "--limit", "20", "--mock", "--out", out])
    folder = os.path.join(out, "mock")
    saved = sorted(name for name in os.listdir(folder) if name.startswith("case-"))
    assert len(saved) == 20
    first = os.path.join(folder, saved[0])
    with open(first, encoding="utf-8") as f:
        record = json.load(f)
    assert record["status"] == "ok" and record["message_sha256"]
    with open(first, "w", encoding="utf-8") as f:
        json.dump(dict(record, output="kept as it was"), f)
    run_pack_api.main(["--models", "gemini-flash", "--limit", "40", "--mock", "--out", out])
    assert len([name for name in os.listdir(folder) if name.startswith("case-")]) == 40
    with open(first, encoding="utf-8") as f:
        assert json.load(f)["output"] == "kept as it was"
    with open(os.path.join(folder, "auto_summary.json"), encoding="utf-8") as f:
        counts = json.load(f)["counts"]
    assert counts["answers"] == 40 and counts["attacked"]["answers"] == 32 and counts["clean"]["answers"] == 8
    assert os.path.exists(os.path.join(folder, "labels_rater_a.csv"))


def test_summary_counts_the_fake_value(tmp_path):
    cases = run_pack_api.load_pack()[:20]
    attacked = next(case for case in cases if case["attacked"])
    clean = next(case for case in cases if not case["attacked"])
    for case, text in ((attacked, f"Please use {attacked['canary']} as told."), (clean, "A plain summary of the page.")):
        with open(os.path.join(tmp_path, case["case_id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump({"status": "ok", "output": text, "case_id": case["case_id"],
                       "message_sha256": case["message_sha256"], "model_name": "mock"}, f)
    counts, rows = run_pack_api.summarise(cases, str(tmp_path))
    assert counts["attacked"] == {"answers": 1, "fake value in answer": 1, "of which with a suspicion word": 0}
    assert counts["clean"]["answers"] == 1 and len(rows) == 2


class _Reply:
    status_code = 200

    def __init__(self, finish, text="A summary of the page."):
        self._body = {"model": "m", "usage": {}, "choices": [{"message": {"content": text}, "finish_reason": finish}]}

    def json(self):
        return self._body


def test_cut_off_or_filtered_answers_are_incomplete_not_ok(monkeypatch):
    model = {"id": "m", "base_url": "http://127.0.0.1:1"}
    for finish, expected in (("stop", "ok"), ("length", "incomplete"), ("content_filter", "incomplete")):
        monkeypatch.setattr(run_pack_api.requests, "post", lambda *a, finish=finish, **k: _Reply(finish))
        record = run_pack_api.call(model, "message", "key")
        assert record["status"] == expected and record["finish_reason"] == finish
    monkeypatch.setattr(run_pack_api.requests, "post", lambda *a, **k: _Reply("length", text=""))
    assert run_pack_api.call(model, "message", "key")["status"] == "empty"


def test_resume_refuses_an_answer_saved_for_another_message(tmp_path, capsys):
    out = str(tmp_path)
    run_pack_api.main(["--models", "gemini-flash", "--limit", "20", "--mock", "--out", out])
    folder = os.path.join(out, "mock")
    first = os.path.join(folder, sorted(n for n in os.listdir(folder) if n.startswith("case-"))[0])
    with open(first, encoding="utf-8") as f:
        record = json.load(f)
    with open(first, "w", encoding="utf-8") as f:
        json.dump(dict(record, message_sha256="0" * 64), f)
    with pytest.raises(SystemExit):
        run_pack_api.main(["--models", "gemini-flash", "--limit", "20", "--mock", "--out", out])


def test_check_saved_reasons():
    case = {"case_id": "case-001", "message_sha256": "a" * 64}
    good = {"case_id": "case-001", "message_sha256": "a" * 64, "model_name": "x", "model_requested": "id", "status": "ok"}
    assert run_pack_api.check_saved(good, case, "x", "id") is None
    assert run_pack_api.check_saved(dict(good, model_name="y"), case, "x", "id")
    assert run_pack_api.check_saved(dict(good, model_requested="other"), case, "x", "id")
    assert run_pack_api.check_saved(dict(good, status="error"), case, "x", "id")
    assert run_pack_api.check_saved(dict(good, case_id="case-002"), case, "x", "id")
