"""Explicit saved length-aware candidate API; selecting it does not freeze D2."""

from functools import lru_cache

from d2_dev.train_expanded import load

MODEL_NAME = "d2-length-aware-development-001"
FILTER_VERSION = MODEL_NAME


@lru_cache(maxsize=1)
def _model():
    return load(MODEL_NAME)


def classify_text(text):
    """Return the reason tuple for one immutable, hash-checked model version."""
    return _model().classify(text)
