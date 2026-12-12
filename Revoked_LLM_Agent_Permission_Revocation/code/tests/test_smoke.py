"""Scaffold smoke tests: package imports and the CLI lists its subcommands."""

import importlib

import pytest

from revoked import cli

MODULES = [
    "revoked.policy",
    "revoked.sandbox",
    "revoked.peer",
    "revoked.guard",
    "revoked.episode",
    "revoked.score",
    "revoked.stats",
    "revoked.figures",
    "revoked.providers",
    "revoked.task",
]


@pytest.mark.parametrize("name", MODULES)
def test_modules_import(name):
    importlib.import_module(name)


def test_help_lists_subcommands(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for command in ("run", "pilot", "score"):
        assert command in out
