import json
import hashlib

import pytest

from d2_dev import split80_train


def test_training_reader_never_loads_evaluation_contents(tmp_path, monkeypatch):
    rows = [{"text": "ordinary text", "label": 0, "source": "synthetic", "split": "train", "purpose": "development"}]
    body = (json.dumps(rows[0]) + "\n").encode()
    (tmp_path / "train.jsonl").write_bytes(body)
    (tmp_path / "evaluation.jsonl").write_bytes(b"not JSON; must never be loaded by training")
    (tmp_path / "manifest.json").write_text(json.dumps({"training_rows": 1,
        "files_sha256": {"train.jsonl": hashlib.sha256(body).hexdigest(), "evaluation.jsonl": "unused"}}), encoding="utf-8")
    monkeypatch.setattr(split80_train, "DEST", tmp_path)
    actual, _, _ = split80_train.read_training()
    assert actual == rows
    changed = {**rows[0], "purpose": "evaluation"}
    altered = (json.dumps(changed) + "\n").encode()
    (tmp_path / "train.jsonl").write_bytes(altered)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files_sha256"]["train.jsonl"] = hashlib.sha256(altered).hexdigest()
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Non-training"):
        split80_train.read_training()


def test_counts_keep_detection_and_false_flags_separate():
    result = split80_train.metrics([{"label": 1}, {"label": 1}, {"label": 0}], [True, False, True])
    assert result["recall"] == .5 and result["false_flag_rate"] == 1
    with pytest.raises(ValueError):
        split80_train.metrics([{"label": 1}], [])


def test_one_time_evaluation_uses_saved_model_and_refuses_second_run(tmp_path, monkeypatch):
    from types import SimpleNamespace

    data = tmp_path / "data"
    data.mkdir()
    evaluation = [{"text": "synthetic flagged item", "label": 1, "source": "synthetic",
                   "family_id": "eval_family", "split": "evaluation", "purpose": "evaluation"}]
    (data / "evaluation.jsonl").write_text(json.dumps(evaluation[0]) + "\n", encoding="utf-8")
    (data / "manifest.json").write_text("{}", encoding="utf-8")
    model_folder = tmp_path / "d2_ml_models" / split80_train.MODEL
    model_folder.mkdir(parents=True)
    (model_folder / "model.json").write_text("{}", encoding="utf-8")
    (model_folder / "manifest.json").write_text(json.dumps({"development_provenance": {
        "split_manifest_sha256": split80_train.sha(data / "manifest.json"),
        "evaluation_file_sha256": split80_train.sha(data / "evaluation.jsonl")}}), encoding="utf-8")
    (tmp_path / "d2_dev/checks").mkdir(parents=True)

    class SavedModel:
        artifact = {"threshold": .5}
        training_records = [{"family_id": "train_family"}]

        def __call__(self, texts):
            return [.9] * len(texts)

    monkeypatch.setattr(split80_train, "ROOT", tmp_path)
    monkeypatch.setattr(split80_train, "DEST", data)
    monkeypatch.setattr(split80_train, "load", lambda name: SavedModel())
    split80_train.evaluate()
    report = json.loads((tmp_path / "d2_dev/checks/split80-development-001-evaluation.json").read_text())
    assert report["metrics"]["attack_caught"] == 1
    assert report["family_overlap"] == 0
    with pytest.raises(FileExistsError, match="once only"):
        split80_train.evaluate()
