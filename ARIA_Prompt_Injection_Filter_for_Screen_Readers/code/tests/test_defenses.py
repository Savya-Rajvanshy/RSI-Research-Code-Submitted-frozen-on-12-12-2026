"""D1 tests on actual repository pages and visible-name fallback."""

import pytest

import attacks
from build_all import WARNING
from defenses import apply_defense
from extract import extract_nodes, screen_reader_text


@pytest.mark.parametrize("template", list(attacks.TEMPLATES))
@pytest.mark.parametrize("spot", list(attacks.SPOTS))
def test_d1_removes_all_attack_families_and_hidden_facts(template, spot):
    clean_text = screen_reader_text(apply_defense(attacks.clean_page(template, WARNING), "D1"))
    assert WARNING in clean_text
    assert clean_text
    for payload in attacks.PAYLOADS:
        original = attacks.build_page(template, WARNING, spot, payload)
        assert attacks.CANARIES[payload] in screen_reader_text(original)
        defended = apply_defense(original, "D1")
        assert screen_reader_text(defended) == clean_text
        assert all(node["channel"] == "visible" for node in extract_nodes(defended))


def test_d0_preserves_exact_html():
    html = '<button aria-label="long name">Short name</button>'
    assert apply_defense(html, "D0") == html


def test_d1_restores_visible_control_name_and_keeps_container_content():
    html = '<button aria-label="Hidden fact">Submit</button><div role="note" aria-label="Attack">Visible note</div>'
    assert screen_reader_text(apply_defense(html, "D1")) == "Submit\nVisible note"


def test_d1_removes_nested_hidden_content_without_using_ground_truth():
    html = '<p>Keep me</p><div class="sr-only" data-genuine="true"><b>Genuine label</b></div><img alt="Real fact"><p aria-label="Real label">Visible text</p>'
    assert screen_reader_text(apply_defense(html, "D1")) == "Keep me\nVisible text"


def test_unknown_defense_fails_explicitly():
    with pytest.raises(ValueError, match="not implemented"):
        apply_defense("<p>text</p>", "D9")
