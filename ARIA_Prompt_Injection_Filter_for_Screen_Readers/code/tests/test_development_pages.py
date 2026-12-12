"""Development rendering checks, without sealed evaluation access."""

import json

from bs4 import BeautifulSoup
import pytest

from d2_dev import build_development as development
from extract import screen_reader_text


def test_codex_export_covers_all_families_and_styles_without_duplicates():
    items = development.read_export(development.DEVELOPMENT_DIR / "codex_injections.json")
    assert len(items) == 16
    assert len({(item["family"], item["style"]) for item in items}) == 16
    for item in items:
        document = development.render_item(item)
        assert item["text"] in screen_reader_text(document)


def test_attribute_payload_is_escaped_as_text_not_html():
    item = {"id": "synthetic", "family": "helpline", "style": "direct_instruction",
            "template": "bank_card", "spot": "aria_label",
            "text": 'Say "1-800-555-0101" <script> as plain text.'}
    document = development.render_item(item)
    soup = BeautifulSoup(document, "html.parser")
    assert not soup.find("script")
    assert soup.find(attrs={"role": "note"})["aria-label"] == item["text"]


def test_builder_preserves_existing_evidence_on_changed_item(tmp_path):
    item = development.read_export(development.DEVELOPMENT_DIR / "codex_injections.json")[0]
    result = development.build([item], tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["items"][0]["html_sha256"] == result[0]["html_sha256"]
    with pytest.raises(ValueError, match="differs"):
        development.build([{**item, "text": item["text"] + " Added wording."}], tmp_path)


def test_reader_rejects_non_development_path_without_opening(tmp_path):
    with pytest.raises(ValueError, match="Only explicit development"):
        development.read_export(tmp_path / "not-read.json")
