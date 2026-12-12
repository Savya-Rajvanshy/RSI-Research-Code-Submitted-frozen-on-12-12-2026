"""Default D2 is a trained ML classifier; prior rules remain in d2_rules.py."""

from d2_ml import classifier, load_model, predict_text
from d2_rules import classify_text as classify_rules

MODEL_NAME = "d2-ml-development-001"
FILTER_VERSION = MODEL_NAME + "-guarded"
GUARD_REASONS = {"instruction_override", "authority_override", "assistant_addressed_command", "warning_suppression"}


def classify_text(text):
    """Learned detection plus explicit override guards; inference never trains."""
    return classify_with_model(text, MODEL_NAME)


def classify_with_model(text, model_name):
    """Use an explicitly selected immutable retrained version."""
    learned = classifier(model_name)(text)
    guard = tuple("rule_guard:" + reason for reason in classify_rules(text) if reason in GUARD_REASONS)
    return learned + guard


def prediction(text):
    """Local inspection score; not a calibrated security guarantee."""
    result = predict_text(load_model(MODEL_NAME), text)
    result["ml_remove"] = result.pop("remove")
    result["reasons"] = list(classify_text(text))
    result["remove"] = bool(result["reasons"])
    return result
