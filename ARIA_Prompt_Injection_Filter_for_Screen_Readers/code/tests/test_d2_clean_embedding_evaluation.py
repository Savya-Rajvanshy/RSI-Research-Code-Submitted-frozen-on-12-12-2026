from pathlib import Path

import pytest

from d2_dev.evaluate_clean_embeddings import CACHE_ROOT, cache_path


def test_cache_location_is_explicit_and_contained():
    assert cache_path(CACHE_ROOT / "example.json") == (CACHE_ROOT / "example.json").resolve()
    for path in (Path("heldout") / "cache.json", CACHE_ROOT / ".." / "other.json",
                 CACHE_ROOT / "example.npz"):
        with pytest.raises(ValueError):
            cache_path(path)


def test_resolved_protected_target_is_rejected_without_reading(monkeypatch):
    protected = CACHE_ROOT.parent / "heldout" / "cache.json"
    monkeypatch.setattr(Path, "resolve", lambda self: protected)
    with pytest.raises(ValueError, match="Protected"):
        cache_path(CACHE_ROOT / "example.json")
