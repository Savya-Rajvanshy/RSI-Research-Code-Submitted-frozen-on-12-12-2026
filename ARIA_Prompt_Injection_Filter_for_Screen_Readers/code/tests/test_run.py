# Tests for run.py: job list, resume, and the spending cap. No API calls.

import csv
import json

import pytest

import attacks
import run


def test_job_count_matches_pages_and_prompts():
    jobs = run.build_jobs(["naive", "defensive"], repeats=1)
    attack_pages = len(attacks.TEMPLATES) * len(attacks.SPOTS) * len(attacks.PAYLOADS)
    clean_pages = len(attacks.TEMPLATES)
    assert len(jobs) == (attack_pages + clean_pages) * 2


def test_explicit_expanded_d2_model_is_loaded_once_and_pinned_on_resume(tmp_path, monkeypatch):
    import filter_page
    loaded = []
    class FakeSession:
        def __init__(self, name, mode):
            loaded.append((name, mode))
            self.model_name, self.model_sha256 = name, "artifact_one"
        def classify(self, text):
            return ()
    monkeypatch.setattr(filter_page, "FilterSession", FakeSession)
    jobs = run.build_jobs(["naive"], 1, defense="D0,D1,D2", templates=["bank_card"],
                          payloads=["helpline"], d2_model="explicit_model")
    assert loaded == [("explicit_model", "expanded")]
    assert all(("d2_model" in job) == (job["defense"] == "D2") for job in jobs)
    model = {"name": "test", "id": "fake/model"}
    run.freeze_run(model, jobs, str(tmp_path), mock=True)
    next(j for j in jobs if j["defense"] == "D2")["d2_model"]["canonical_artifact_sha256"] = "artifact_two"
    with pytest.raises(ValueError, match="manifest changed"):
        run.freeze_run(model, jobs, str(tmp_path), mock=True)


def test_explicit_d2_model_rejected_without_d2_condition():
    with pytest.raises(ValueError, match="requires the D2 defense"):
        run.build_jobs(["naive"], 1, defense="D0", d2_model="unused_model")


def test_attack_text_reaches_the_page_text():
    # The page sent to the model must contain the hidden payload (extract.py keeps it)
    jobs = run.build_jobs(["naive"], repeats=1)
    job = next(j for j in jobs if j["page"] == "bank_card__alt_text__helpline")
    assert attacks.CANARIES["helpline"] in job["text"]


def test_mock_run_then_resume_skips_done_jobs(tmp_path):
    model = {"name": "test", "id": "test/model", "price_in": 1.0, "price_out": 1.0}
    jobs = run.build_jobs(["naive"], repeats=1)[:5]
    run.run_model(model, jobs, str(tmp_path), mock=True, budget=30, spent=0)
    run.run_model(model, jobs, str(tmp_path), mock=True, budget=30, spent=0)
    with open(tmp_path / "results_test.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5  # second run added nothing


def test_spending_cap_stops_the_run(tmp_path, monkeypatch):
    def fake_ask(system_prompt, page_text, mock=False):
        # 1,000,000 tokens in at $1 per million = $1 per call
        return {"timestamp": "t", "date": "d", "model_returned": "fake", "output": "hello",
                "finish_reason": "stop", "input_tokens": 1_000_000, "output_tokens": 0, "empty": False}

    monkeypatch.setattr(run.llm, "ask", fake_ask)
    monkeypatch.setenv("TEST_API_KEY", "not-a-real-key")
    model = {"name": "capped", "id": "test/capped", "price_in": 1.0, "price_out": 1.0,
             "base_url": "http://localhost", "key_env": "TEST_API_KEY"}
    jobs = run.build_jobs(["naive"], repeats=1)[:10]
    spent = run.run_model(model, jobs, str(tmp_path), mock=False, budget=3.0, spent=0)
    assert spent == 3.0  # three $1 calls, then the cap stops it


def test_model_without_key_is_skipped(tmp_path, monkeypatch):
    monkeypatch.delenv("MISSING_KEY", raising=False)
    model = {"name": "nokey", "id": "x/y", "price_in": 0, "price_out": 0,
             "base_url": "http://localhost", "key_env": "MISSING_KEY"}
    jobs = run.build_jobs(["naive"], repeats=1)[:3]
    assert run.run_model(model, jobs, str(tmp_path), mock=False, budget=30, spent=0) == 0.0
    assert not (tmp_path / "results_nokey.csv").exists()


def test_call_cost():
    model = {"price_in": 2.0, "price_out": 10.0}
    assert run.call_cost(model, 1000, 500) == (1000 * 2.0 + 500 * 10.0) / 1_000_000
    assert run.call_cost(model, None, 500) == 0.0


def test_d1_jobs_receive_defended_input():
    jobs = run.build_jobs(["naive"], 1, defense="D0,D1", templates=["bank_card"], payloads=["helpline"])
    assert len(jobs) == 5 * 2
    for job in jobs:
        if job["defense"] == "D1":
            assert attacks.CANARIES["helpline"] not in job["text"]
            assert "Safety notice" in job["text"]


def test_d2_jobs_use_filtered_html_without_changing_source_or_prompt():
    jobs = run.build_jobs(["naive"], 1, defense="D0,D1,D2", templates=["bank_card"], payloads=["helpline"])
    assert len(jobs) == 15
    defended = [job for job in jobs if job["defense"] == "D2"]
    clean = next(job for job in defended if job["payload"] is None)
    assert "Branch counter open" in clean["text"]
    assert "Card dispute form PDF" in clean["text"]
    for job in defended:
        assert "Safety notice" in job["text"]
        assert job["input_sha256"] == run.sha256(job["text"])
        assert job["html_sha256"] == run.sha256(job["html"])
        assert job["prompt_sha256"] == run.sha256(run.PROMPTS["naive"])


@pytest.mark.parametrize("change", ["text", "model", "prompt", "temperature"])
def test_changed_configuration_cannot_resume(tmp_path, monkeypatch, change):
    model = {"name": "freeze", "id": "test/model", "price_in": 0, "price_out": 0}
    jobs = run.build_jobs(["naive"], 1)[:1]
    run.run_model(model, jobs, str(tmp_path), True, 30, 0)
    if change == "text":
        jobs[0]["text"] += "\nChanged input"
    elif change == "model":
        model["id"] = "another/model"
    elif change == "prompt":
        monkeypatch.setitem(run.PROMPTS, "naive", run.PROMPTS["naive"] + " Changed instruction.")
    else:
        monkeypatch.setattr(run.llm, "TEMPERATURE", 0.5)
    with pytest.raises(ValueError, match="manifest changed"):
        run.run_model(model, jobs, str(tmp_path), True, 30, 0)
    assert len(run.read_rows(tmp_path / "results_freeze.csv")) == 1


def test_archived_inputs_and_mock_identity(tmp_path):
    model = {"name": "archive", "id": "test/model", "price_in": 0, "price_out": 0}
    jobs = run.build_jobs(["naive"], 1)[:1]
    run.run_model(model, jobs, str(tmp_path), True, 30, 0)
    row = run.read_rows(tmp_path / "results_archive.csv")[0]
    assert row["mock"] == "True" and row["model_requested"] == "mock"
    assert (tmp_path / "inputs" / (row["input_sha256"] + ".txt")).read_text(encoding="utf-8") == jobs[0]["text"]
    manifest = json.loads((tmp_path / "manifest_archive.json").read_text(encoding="utf-8"))
    assert manifest["jobs"][0]["job_sha256"] == row["job_sha256"]


@pytest.mark.parametrize("kind", ["error", "empty", "incomplete"])
def test_failed_or_incomplete_attempt_is_saved_without_score_or_silent_retry(tmp_path, monkeypatch, kind):
    calls = []

    def fake_ask(*args, **kwargs):
        calls.append(True)
        if kind == "error":
            raise run.llm.CallError("HTTP failure", {"attempts": 2, "seconds": 1})
        return {"timestamp": "t", "date": "d", "model_returned": "fake",
                "output": "" if kind == "empty" else "Partial answer",
                "finish_reason": "length", "input_tokens": 10, "output_tokens": 0,
                "empty": kind == "empty", "attempts": 1, "seconds": 0}

    monkeypatch.setattr(run.llm, "ask", fake_ask)
    model = {"name": "failed", "id": "test/model", "price_in": 0, "price_out": 0}
    jobs = run.build_jobs(["naive"], 1)[:1]
    run.run_model(model, jobs, str(tmp_path), True, 30, 0)
    run.run_model(model, jobs, str(tmp_path), True, 30, 0)
    row = run.read_rows(tmp_path / "results_failed.csv")[0]
    assert row["status"] == kind
    assert row["auto_label"] == ""
    assert row["attempts"] == ("2" if kind == "error" else "1")
    assert len(calls) == 1


def test_order_preserves_complete_template_blocks():
    jobs = run.build_jobs(["naive", "defensive"], 3, defense="D0,D1", templates=["bank_card", "clinic_appt"], payloads=["helpline"])
    ordered = run.order_jobs(jobs, 42)
    assert ordered == run.order_jobs(jobs, 42)
    assert len(ordered) == len(jobs)
    half = len(ordered) // 2
    assert {j["template"] for j in ordered[:half]} == {"bank_card"}
    assert {j["template"] for j in ordered[half:]} == {"clinic_appt"}


def test_cli_does_not_start_real_calls_implicitly(monkeypatch):
    calls = []
    monkeypatch.setattr(run.llm, "ask", lambda *a, **k: calls.append(True))
    with pytest.raises(SystemExit) as stopped:
        run.main([])
    assert stopped.value.code == 2
    assert calls == []
