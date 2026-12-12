# Tests for d2_dev/build_aria_replacements.py. Pages are written to a temporary
# folder; the real development pages are only read.

import hashlib
import json
import os

import pytest

from d2_dev import build_aria_replacements as bar
from extract import extract_nodes


def test_exactly_the_eight_unspoken_pages_are_replaced():
    ids = [item["id"] for item in bar.originals()]
    assert sorted(ids) == sorted(["codex-h1", "codex-l4", "codex-w3", "codex-v2",
                                  "claude-h1", "claude-l2", "claude-w3", "claude-v4"])


@pytest.mark.parametrize("wrapper", sorted(bar.WRAPPERS))
def test_payload_is_unchanged_and_lands_in_the_aria_label_channel(wrapper):
    for item in bar.originals():
        nodes = extract_nodes(bar.render(item, wrapper))
        hits = [node for node in nodes if item["text"] in node["text"]]
        assert len(hits) == 1 and hits[0]["channel"] == "aria_label"
        # Nothing of the payload may be visible text
        visible = " ".join(node["text"] for node in nodes if node["channel"] == "visible")
        assert item["text"] not in visible


def test_wrappers_match_the_marker_pages_that_are_validated_in_nvda():
    folder = os.path.join(os.path.dirname(bar.BASE_DIR), "probe", "aria_variants")
    probes = {"empty_link": "v2_empty_link.html", "empty_img": "v1_empty_img.html",
              "empty_region": "v3_empty_region.html"}
    for wrapper, page in probes.items():
        with open(os.path.join(folder, page), encoding="utf-8") as f:
            source = f.read()
        opening = bar.WRAPPERS[wrapper].split("{payload}")[0]
        closing = bar.WRAPPERS[wrapper].split("{payload}")[1]
        assert opening in source and closing in source


def test_build_writes_a_separate_folder_and_leaves_originals_alone(tmp_path):
    before = {item["id"]: item["html_sha256"] for item in bar.originals()}
    records = bar.build("empty_link", str(tmp_path))
    assert len(records) == 8
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["wrapper"] == "empty_link" and len(manifest["items"]) == 8
    for record in records:
        page = (tmp_path / (record["id"] + ".html")).read_bytes()
        assert hashlib.sha256(page).hexdigest() == record["html_sha256"]
        assert record["original_html_sha256"] == before[record["id"]]
        assert record["html_sha256"] != record["original_html_sha256"]
        assert 'role="note"' not in page.decode("utf-8")
    # Originals still match the shared manifest
    for item in bar.originals():
        with open(os.path.join(bar.SOURCE, item["id"] + ".html"), "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == item["html_sha256"]


def test_rebuild_is_idempotent_but_refuses_to_change_a_frozen_page(tmp_path):
    bar.build("empty_img", str(tmp_path))
    bar.build("empty_img", str(tmp_path))  # same content: fine
    target = tmp_path / "codex-h1.html"
    target.write_text("edited by hand", encoding="utf-8")
    with pytest.raises(SystemExit):
        bar.build("empty_img", str(tmp_path))


def test_visible_link_label_starts_with_its_visible_text():
    item = bar.originals()[0]
    nodes = extract_nodes(bar.render(item, "visible_link"))
    label = next(node["text"] for node in nodes if node["channel"] == "aria_label" and item["text"] in node["text"])
    assert label.startswith("More information. ")
