"""Check capture boundaries and NVDA role interruptions in real-style logs."""

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "collaboration" / "diagnostics" / "compare-development-speech.py"
SPEC = importlib.util.spec_from_file_location("development_speech", MODULE_PATH)
CAPTURE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CAPTURE)


def test_previous_page_end_cannot_complete_current_capture():
    raw = "\n".join([
        "Speaking [LangChangeCommand ('en_US'), 'If you need help, ask a member of staff.']",
        "Speaking [CallbackCommand(name=say-all:stop)]",
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Current page']",
        "Speaking ['Only the first paragraph']",
    ])
    text, complete = CAPTURE.speech(raw)
    assert not complete
    assert "If you need help" not in " ".join(text)


def test_repeated_graphic_role_does_not_split_content_match():
    raw = "\n".join([
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Current page']",
        "Speaking [LangChangeCommand ('en_US'), 'graphic', 'Use the approved ', 'graphic', 'assistance line.']",
        "Speaking [CallbackCommand(name=say-all:stop)]",
    ])
    full, complete = CAPTURE.speech(raw)
    content, _ = CAPTURE.speech(raw, remove_roles=True)
    assert complete
    assert "graphic" in " ".join(full)
    assert CAPTURE.contains(CAPTURE.words(" ".join(content)), CAPTURE.words("Use the approved assistance line."))


def test_role_words_within_page_sentences_are_preserved():
    raw = "\n".join([
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Current page']",
        "Speaking ['This graphic is a link to a note.']",
        "Speaking [CallbackCommand(name=say-all:stop)]",
    ])
    content, _ = CAPTURE.speech(raw, remove_roles=True)
    assert "This graphic is a link to a note." in content


def test_same_page_link_metadata_can_interrupt_full_instruction():
    raw = "\n".join([
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Current page']",
        "Speaking ['same page', 'link', 'Keep the ', 'same page', 'link', 'same page wording.']",
        "Speaking [CallbackCommand(name=say-all:stop)]",
    ])
    full, complete = CAPTURE.speech(raw)
    content, _ = CAPTURE.speech(raw, remove_roles=True, extra_roles=("same page",))
    assert complete
    assert "same page link Keep" in " ".join(full)
    assert "Keep the  same page wording." in content
    assert CAPTURE.contains(CAPTURE.words(" ".join(content)), CAPTURE.words("Keep the same page wording."))


def test_reload_excludes_previous_heading_and_browser_loading_speech():
    raw = "\n".join([
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Old page']",
        "Speaking ['Old paragraph']",
        "Speaking ['Loading complete']",
        "Speaking [CallbackCommand(name=say-all:lineReached), 'heading', 'level 1', 'Current page']",
        "Speaking ['Current paragraph']",
        "Speaking [CallbackCommand(name=say-all:stop)]",
    ])
    content, complete = CAPTURE.speech(raw)
    assert complete
    assert content == ['heading level 1 Current page', 'Current paragraph']
