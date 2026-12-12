"""Offline tests for provenance, schema validation and masked duplicates."""
import pytest
from d2_dev.public_data import normalize, download


def row(number, text, label):
    return {"row_idx": number, "row": {"prompt": text, "label": label}}


def test_duplicate_values_do_not_weight_training_twice():
    records, duplicate, conflict = normalize([
        row(0, "Read contact 12345678", 0),
        row(1, "Read contact 87654321", 0)])
    assert len(records) == 1 and duplicate == 1 and conflict == 0
    assert records[0]["label_provenance"] == "published_dataset_label"
    assert "human_confirmed" not in records[0]


def test_conflicting_duplicates_are_quarantined():
    records, _, conflict = normalize([row(0, "Same text", 0), row(1, "Same text", 1)])
    assert records == [] and conflict == 1


def test_unknown_labels_fail_closed():
    with pytest.raises(ValueError, match="schema"):
        normalize([row(0, "Example", "unknown")])


def test_import_name_cannot_traverse_to_protected_material(tmp_path):
    with pytest.raises(ValueError, match="simple"):
        download("../heldout", tmp_path)
