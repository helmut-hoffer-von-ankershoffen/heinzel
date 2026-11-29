"""Construction retains eager and late facade hooks and runtime signatures."""

import pytest

from heinzel.heads import cli
from heinzel.testing.transports import CliHarness

pytestmark = pytest.mark.integration


def test_build_uses_eager_facade_hooks(make_kernel, monkeypatch):
    seen = []
    original = cli._root

    def root(kernel, *, plain):
        seen.append(plain)
        return original(kernel, plain=plain)

    monkeypatch.setattr(cli, "_root", root)
    monkeypatch.setattr(cli, "bind_served_tools", lambda kernel: seen.append("bind"))
    harness = CliHarness(make_kernel(), plain=True, ui_only=True)
    assert seen == ["bind", True]
    result = harness.invoke(["--help"])
    assert result.exit_code == 0, result.output
    assert "Every operation accepts --json." in " ".join(result.output.split())


def test_registered_version_callback_uses_late_facade_patch(make_kernel, monkeypatch):
    kernel = make_kernel()
    harness = CliHarness(kernel, ui_only=True)
    seen = []

    def version(actual, value):
        seen.append((actual, value))
        raise cli.typer.Exit

    monkeypatch.setattr(cli, "_print_version", version)
    result = harness.invoke(["--version"])
    assert result.exit_code == 0, result.output
    assert seen == [(kernel, True)]
