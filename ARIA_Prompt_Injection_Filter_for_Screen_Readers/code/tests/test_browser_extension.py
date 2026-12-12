import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

EXT = Path(__file__).resolve().parent.parent / "browser_extension"


def manifest():
    return json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))


def test_manifest_asks_for_no_more_than_it_needs():
    m = manifest()
    assert m["manifest_version"] == 3
    assert sorted(m["permissions"]) == ["activeTab", "scripting", "storage"]
    # the filter on this computer is the only address it may reach
    assert m["host_permissions"] == ["http://127.0.0.1/*"]
    # nothing runs on a page until the user asks
    assert "content_scripts" not in m
    assert set(m["commands"]) == {"filter-page", "restore-page"}


def test_every_file_the_manifest_and_popup_name_exists():
    m = manifest()
    names = {m["background"]["service_worker"], *m["background"]["scripts"], m["action"]["default_popup"]}
    popup = (EXT / "popup.html").read_text(encoding="utf-8")
    names |= set(re.findall(r'(?:src|href)="([^"]+)"', popup))
    names |= set(re.findall(r"files: \[([^\]]+)\]", (EXT / "background.js").read_text(encoding="utf-8"))[0]
                 .replace("'", "").replace(" ", "").split(","))
    assert names and all((EXT / name).is_file() for name in names)


def test_scripts_contact_only_the_local_filter_and_run_no_remote_code():
    for path in EXT.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        hosts = set(re.findall(r"https?://([^/`'\"\s:$]+)", text))
        assert hosts <= {"127.0.0.1"}, (path.name, hosts)
        assert "eval(" not in text and "innerHTML" not in text
    assert "<script src=\"popup.js\">" in (EXT / "popup.html").read_text(encoding="utf-8")


def test_scope_rules_pass_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not installed")
    done = subprocess.run([node, "--test", str(EXT / "tests" / "scope.test.js")], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout[-2000:]
