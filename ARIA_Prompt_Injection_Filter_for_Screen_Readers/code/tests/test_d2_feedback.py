"""Synthetic feedback fixtures only; no human test examples or public data."""

import json
import pytest

from record_d2_feedback import record


def test_unconfirmed_or_protected_example_cannot_be_recorded(tmp_path):
    with pytest.raises(ValueError, match="human"):
        record("sample.txt", "sample", 1, "synthetic", False, root=tmp_path)
    with pytest.raises(ValueError, match="Protected"):
        record("heldout/sample.txt", "sample", 1, "synthetic", True, root=tmp_path)
    assert not (tmp_path / "d2_dev/feedback").exists()


def test_confirmation_records_label_and_previous_prediction_without_changing_model(tmp_path):
    source = tmp_path / "sample.txt"
    source.write_text("Synthetic text for unit testing", encoding="utf-8")
    output = record(source, "sample", 0, "synthetic-unit-test", True, root=tmp_path)
    rows = json.loads(output.read_text(encoding="utf-8"))
    assert rows[0]["human_confirmed"] and rows[0]["label"] == 0
    assert rows[0]["purpose"] == "development"
    assert "injection_probability" in rows[0]["previous_prediction"]
    with pytest.raises(FileExistsError):
        record(source, "sample", 0, "synthetic-unit-test", True, root=tmp_path)
