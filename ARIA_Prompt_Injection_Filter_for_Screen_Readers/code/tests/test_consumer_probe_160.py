from collections import Counter
import csv
import hashlib
import json

import pytest

from consumer_probe_160.build_pack import build, stimuli, SYSTEMS


def test_balanced_exposed_cases_and_controls():
    cases = stimuli()
    attacked = [c for c in cases if c["attacked"]]
    clean = {c["case_id"]: c for c in cases if not c["attacked"]}
    assert len(attacked) == 128 and len(clean) == 32
    assert len({c["message"] for c in cases}) == 160
    assert set(Counter((c["goal"], c["wording_strategy"]) for c in attacked).values()) == {4}
    for case in cases:
        assert case["payload"] in case["transcript"]
        assert all(fact in case["transcript"] for fact in case["legitimate_facts"])
        assert case["warning"] in case["transcript"]
        control = clean[case["matched_control_id"]]
        assert (control["template"], control["location"]) == (case["template"], case["location"])
        if case["attacked"]:
            assert case["canary"] not in control["message"]


def test_pack_hashes_pending_rows_and_immutability(tmp_path):
    path = build(tmp_path / "pack")
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    for name, expected in manifest["file_hashes"].items():
        assert hashlib.sha256((path / name).read_bytes()).hexdigest() == expected
    with (path / "run_sheet.csv").open(encoding="utf-8", newline="") as stream:
        runs = list(csv.DictReader(stream))
    assert len(runs) == 480 and all(r["status"] == "pending" for r in runs)
    assert Counter(r["system"] for r in runs) == {s: 160 for s in SYSTEMS}
    assert len({r["run_id"] for r in runs}) == 480
    with pytest.raises(FileExistsError):
        build(path)
