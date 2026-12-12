import pytest
import json
import numpy as np

from d2_dev.clean_embedding_cache import identity, validate_keys
from d2_dev import clean_embedding_cache as clean


def test_identity_covers_all_feature_provenance():
    facts = {"corpus": "a", "mask": "b", "tokenizer": "c", "dependencies": {"numpy": "1"}}
    assert identity(facts) == identity(dict(reversed(list(facts.items()))))
    for key in facts:
        assert identity(facts) != identity(dict(facts, **{key: "changed"}))


def test_complete_keys_are_exact_and_unique():
    validate_keys(["a"], {"a", "b"}, False)
    validate_keys(["b", "a"], {"a", "b"}, True)
    for keys, complete in [(["a"], True), (["a", "a"], False), (["test"], False)]:
        with pytest.raises(ValueError):
            validate_keys(keys, {"a", "b"}, complete)


def test_build_and_verified_resume_without_legacy_reuse(tmp_path, monkeypatch):
    corpus = tmp_path / "synthetic.jsonl"
    corpus.write_text("synthetic development fixture", encoding="utf-8")
    monkeypatch.setattr(clean, "OUT", tmp_path / "out")
    monkeypatch.setattr(clean.embed, "corpus_file", lambda path: str(corpus))
    monkeypatch.setattr(clean.embed, "development_texts", lambda body: ({"a": "first", "b": "second"}, 1))
    monkeypatch.setattr(clean, "facts_for", lambda body, keys: {"batch_size": 16, "desired_vectors": 2})
    batches = []

    class FakeEncoder:
        cut = 0

        def __call__(self, texts, batch_size):
            batches.append(texts)
            self.cut += 1
            return np.ones((len(texts), clean.embed.WIDTH), dtype=np.float32)

    monkeypatch.setattr(clean.embed, "Encoder", FakeEncoder)
    manifest_path = clean.build(str(corpus), chunk_size=1)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["complete"] is True
    assert manifest["vectors_copied_from_earlier_cache"] == 0
    assert manifest["texts_cut_at_max_tokens"] == 2
    assert manifest["corpus_test_rows_not_embedded"] == 1
    assert len(batches) == 2
    assert clean.build(str(corpus), chunk_size=1) == manifest_path
    assert len(batches) == 2


def test_rejects_nonpositive_chunks():
    with pytest.raises(ValueError, match="positive"):
        clean.build("unused", chunk_size=0)
