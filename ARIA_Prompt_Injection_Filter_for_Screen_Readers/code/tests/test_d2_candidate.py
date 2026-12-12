"""Stable candidate entry point delegates to one fixed saved artifact."""
import d2_candidate


def test_classifier_loads_named_model_once_and_preserves_reason_api(monkeypatch):
    calls = []
    class FakeModel:
        def classify(self, text):
            return ("length_aware_ml_injection",) if text == "attack" else ()
    def load(name):
        calls.append(name)
        return FakeModel()
    d2_candidate._model.cache_clear()
    monkeypatch.setattr(d2_candidate, "load", load)
    try:
        assert d2_candidate.classify_text("attack") == ("length_aware_ml_injection",)
        assert d2_candidate.classify_text("benign") == ()
        assert calls == ["d2-length-aware-development-001"]
        assert d2_candidate.FILTER_VERSION == calls[0]
    finally:
        d2_candidate._model.cache_clear()


def test_actual_saved_candidate_keeps_empty_text():
    assert d2_candidate.classify_text("") == ()
