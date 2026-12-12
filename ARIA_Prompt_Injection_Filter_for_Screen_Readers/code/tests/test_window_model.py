import pytest

from d2_dev.window_model import WindowModel, windows


class Base:
    artifact = {"threshold": .4, "parameters": {
        "scoring": "window", "window_words": 30, "window_stride": 15}}

    def __init__(self):
        self.batch_lengths = []

    def __call__(self, texts):
        self.batch_lengths.append(len(texts))
        return [.8 if "attack" in text.split() and len(text.split()) <= 30 else .1 for text in texts]


def test_tail_detection_and_bounded_batches():
    base = Base()
    model = WindowModel(base, batch_size=2)
    text = " ".join(["safe"] * 105 + ["attack"])
    assert base([text]) == [.1]
    assert model([text, "safe", ""]) == [.8, .1, .1]
    assert model.classify(text)
    assert max(base.batch_lengths) <= 2
    assert windows(text)[-1].endswith("attack")
    assert model([]) == []


def test_window_sequences_match_training_scorer():
    from d2_data.trainers_v2 import windows as reference
    for length in (0, 29, 30, 31, 45, 46, 60, 101):
        text = " ".join(str(i) for i in range(length))
        assert windows(text) == reference(text)


def test_invalid_window_parameters_rejected():
    base = Base()
    base.artifact = {"threshold": .4, "parameters": {
        "scoring": "window", "window_words": 30, "window_stride": 0}}
    with pytest.raises(ValueError):
        WindowModel(base)
