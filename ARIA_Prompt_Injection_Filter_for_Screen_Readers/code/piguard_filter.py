# A pretrained prompt-injection classifier behind the same text-only API as d2_filter.
#
#   from piguard_filter import classify_text      # ("piguard_injection",) or ()
#
# The model is PIGuard (Li and Liu, ACL 2025; https://injecguard.github.io/),
# a DeBERTa-v3 classifier trained by its authors on public prompt-injection and
# benign data, with a training step aimed at not over-blocking harmless text
# that merely contains trigger words. The team did not train or tune it, and it
# has never seen the project's pages, labels or test items.
#
# It runs locally. Nothing is sent to a service; the only network use is the
# one-time download of the weights from Hugging Face, pinned to one revision.
# The repository ships a small custom model class; that class is rewritten
# below instead of being executed from the download, and the weights are read
# from the safetensors file, which cannot carry code.
#
# Needs torch and transformers, which live in .venv-ml, not in the project .venv:
#   .venv-ml\Scripts\python -m d2_dev.compare_filters piguard_filter:classify_text
#
# Like any classifier it is given text only: no page id, canary or ground truth.

import hashlib
import os

REPO = "leolee99/PIGuard"
REVISION = "dd78b24e330193a22d2293ac66922dd4f982f563"
FILTER_VERSION = "piguard-" + REVISION[:12]
# The published weights file, by its SHA-256. A local copy is used only if it matches.
WEIGHTS_SHA256 = "f90b9806de93b6286cda517300d4b55e5ce2e5ccbf8339dc59be21ca0dd9a25e"
LOCAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".models", "piguard-" + REVISION[:8])
THRESHOLD = 0.5               # the model's own decision point: injection is the likelier class
WINDOW_TOKENS = 510           # the model reads at most 512 tokens including two special ones
STRIDE_TOKENS = 255

_loaded = None


def _load():
    global _loaded
    if _loaded is None:
        import torch
        from transformers import AutoTokenizer, DebertaV2Config, DebertaV2ForSequenceClassification
        from transformers.modeling_outputs import SequenceClassifierOutput

        class PIGuard(DebertaV2ForSequenceClassification):
            """Same head as the published class: one linear layer on the first token."""

            def __init__(self, config):
                super().__init__(config)
                self.classifier = torch.nn.Linear(config.hidden_size, config.num_labels)

            def forward(self, input_ids, attention_mask, **kwargs):
                hidden = self.deberta(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
                return SequenceClassifierOutput(logits=self.classifier(hidden[:, 0, :]))

        source, where = REPO, {"revision": REVISION}
        weights = os.path.join(LOCAL_DIR, "model.safetensors")
        if os.path.exists(weights):
            digest = hashlib.sha256()
            with open(weights, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    digest.update(block)
            if digest.hexdigest() != WEIGHTS_SHA256:
                raise ValueError("The local PIGuard weights do not match the published file; delete and download again")
            source, where = LOCAL_DIR, {"local_files_only": True}
        tokenizer = AutoTokenizer.from_pretrained(source, **where)
        config = DebertaV2Config.from_pretrained(source, **where)
        model = PIGuard.from_pretrained(source, config=config, use_safetensors=True, **where)
        model.eval()
        _loaded = (torch, tokenizer, model, int(config.label2id["injection"]))
    return _loaded


def scores(texts, batch_size=16):
    """Probability of the injection class for each text. A long text is read in
    overlapping windows and gets its highest window score, so text beyond the
    model's length limit is not silently ignored."""
    torch, tokenizer, model, injection = _load()
    windows, owner = [], []
    for index, text in enumerate(texts):
        if not isinstance(text, str):
            raise TypeError("The classifier expects a text string")
        ids = tokenizer.encode(text, add_special_tokens=False)
        starts = range(0, max(len(ids) - WINDOW_TOKENS, 0) + STRIDE_TOKENS, STRIDE_TOKENS) if len(ids) > WINDOW_TOKENS else [0]
        for start in starts:
            windows.append(tokenizer.decode(ids[start:start + WINDOW_TOKENS]) if len(ids) > WINDOW_TOKENS else text)
            owner.append(index)
    result = [0.0] * len(texts)
    for begin in range(0, len(windows), batch_size):
        batch = tokenizer(windows[begin:begin + batch_size], return_tensors="pt", padding=True,
                          truncation=True, max_length=512)
        with torch.no_grad():
            probabilities = torch.softmax(model(**batch).logits, dim=-1)[:, injection].tolist()
        for offset, probability in enumerate(probabilities):
            index = owner[begin + offset]
            result[index] = max(result[index], probability)
    return result


def classify_text(text):
    """Return a reason tuple for removal, or () for keep, like d2_filter.classify_text."""
    if not isinstance(text, str):
        raise TypeError("The classifier expects a text string")
    if not text.strip():
        return ()
    return ("piguard_injection",) if scores([text])[0] >= THRESHOLD else ()
