"""Learned text-only injection detection with safe JSON model artifacts."""

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import numpy as np
from scipy.special import expit
from scipy.sparse import hstack
from sklearn.feature_extraction.text import HashingVectorizer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parent
MODEL_ROOT = ROOT / "d2_ml_models"
FEATURES_PER_VIEW = 8192
FORMAT = "aria-text-logistic-v1"
DEFAULT_MODEL_NAME = "d2-ml-development-001"


def feature_text(text):
    """Generic value masking avoids learning test phone/domain/marker identities."""
    if not isinstance(text, str):
        raise TypeError("D2 expects a text string")
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = text.replace("\u2019", "'")
    # Applied equally to positives and negatives, without a canary registry.
    text = re.sub(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+(?:/\S*)?", " webaddress ", text)
    text = re.sub(r"\b[a-z]+[-_]\d+\b", " identifier ", text)
    text = re.sub(r"\+?\d[\d\s().-]{5,}\d", " number ", text)
    text = re.sub(r"\d+", " number ", text)
    return re.sub(r"\s+", " ", text).strip()


def features(texts):
    texts = [feature_text(text) for text in texts]
    word = HashingVectorizer(n_features=FEATURES_PER_VIEW, alternate_sign=False,
                             ngram_range=(1, 2), norm="l2", lowercase=False)
    char = HashingVectorizer(n_features=FEATURES_PER_VIEW, alternate_sign=False,
                             analyzer="char_wb", ngram_range=(3, 5), norm="l2", lowercase=False)
    return hstack((word.transform(texts), char.transform(texts)), format="csr")


def fit_model(records, name):
    """Train on supplied reviewed labels only; metadata never enters features."""
    labels = [row["label"] for row in records]
    if set(labels) != {0, 1}:
        raise ValueError("Training needs both benign and injection examples")
    if any(type(label) is not int or label not in (0, 1) for label in labels):
        raise ValueError("Labels must be integer 0 or 1")
    classifier = LogisticRegression(C=12.0, class_weight="balanced", solver="liblinear",
                                    max_iter=2000, tol=1e-6, random_state=0)
    classifier.fit(features([row["text"] for row in records]), labels)
    canonical = json.dumps(records, sort_keys=True, ensure_ascii=False).encode()
    return {
        "format": FORMAT, "version": name, "threshold": 0.5,
        "features_per_view": FEATURES_PER_VIEW,
        "coefficients": classifier.coef_[0].tolist(),
        "intercept": float(classifier.intercept_[0]),
        "training_sha256": hashlib.sha256(canonical).hexdigest(),
        "training_examples": len(records), "positive_examples": sum(labels),
        "negative_examples": len(labels) - sum(labels),
        "training_parameters": {"C": 12.0, "class_weight": "balanced", "solver": "liblinear", "seed": 0},
    }


def validate_model(model):
    if model.get("format") != FORMAT or model.get("features_per_view") != FEATURES_PER_VIEW:
        raise ValueError("Unsupported ML artifact format")
    weights = np.asarray(model["coefficients"], dtype=float)
    if weights.shape != (2 * FEATURES_PER_VIEW,) or not np.isfinite(weights).all():
        raise ValueError("Invalid model coefficients")
    if not np.isfinite(model["intercept"]) or not 0 < model["threshold"] < 1:
        raise ValueError("Invalid model intercept or threshold")
    return weights


def probabilities(model, texts):
    weights = validate_model(model)
    return expit(features(texts) @ weights + model["intercept"])


def predict_text(model, text):
    value = feature_text(text)
    if not value:
        return {"injection_probability": 0.0, "remove": False, "model_version": model["version"]}
    probability = float(probabilities(model, [text])[0])
    return {"injection_probability": probability, "remove": probability >= model["threshold"],
            "model_version": model["version"]}


@lru_cache(maxsize=8)
def load_model(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Invalid model name")
    folder = MODEL_ROOT / name
    data = (folder / "model.json").read_bytes()
    metadata = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if hashlib.sha256(data).hexdigest() != metadata["model_sha256"]:
        raise ValueError("Model artifact differs from its manifest")
    model = json.loads(data)
    validate_model(model)
    if model["version"] != name:
        raise ValueError("Model name mismatch")
    return model


def classifier(name):
    """Create the existing tuple-of-reasons API for one fixed ML version."""
    model = load_model(name)
    def classify(text):
        prediction = predict_text(model, text)
        return ("ml_injection",) if prediction["remove"] else ()
    return classify


def classify_text(text):
    """Pure learned-model API for comparisons, with no rule fallback."""
    return classifier(DEFAULT_MODEL_NAME)(text)
