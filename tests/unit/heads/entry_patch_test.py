"""Moved head entry points still resolve their historical facade hooks at call time (refactor K6, K7)."""

import inspect
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import api, cli
from heinzel.heads.api import _serve as api_serve
from heinzel.heads.cli import _main as cli_main

pytestmark = pytest.mark.unit


class _Kernel:
    """Just enough of a booted kernel for the serve paths: settings and a recording resolver."""

    def __init__(self, directory: Path) -> None:
        self.settings = SimpleNamespace(api_allowed_hosts=("fixture.host",))
        self.resolved: list[object] = []
        self._user = SimpleNamespace(owner=lambda: "owner", directory=directory / "identity")

    def resolve(self, key: object) -> object:
        self.resolved.append(key)
        return self._user

    def children(self, parent: object) -> list[object]:
        del parent
        return []


def test_facades_keep_their_entry_signatures():
    assert inspect.signature(api.serve) == inspect.signature(api_serve.serve)
    assert api.serve.__module__ == "heinzel.heads.api"
    assert cli.main.__module__ == "heinzel.heads.cli"
    assert inspect.signature(cli.main) == inspect.signature(cli_main.main)


def test_public_api_serve_resolves_boot_build_and_uvicorn_per_call(monkeypatch, tmp_path):
    kernel = _Kernel(tmp_path)
    built, ran = [], []
    monkeypatch.setattr(api, "boot", lambda: kernel)
    monkeypatch.setattr(api, "build", lambda actual, **kwargs: built.append((actual, kwargs)) or "app")
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: ran.append((app, kwargs)))
    api.serve("127.0.0.2", 8123)
    assert built == [(kernel, {"port": 8123, "allowed_hosts": ("fixture.host",)})]
    assert ran == [("app", {"host": "127.0.0.2", "port": 8123})]


def test_private_api_serve_resolves_bearer_and_current_user_per_call(monkeypatch, tmp_path):
    kernel = _Kernel(tmp_path)
    issued, written, built, announced = [], [], [], []
    user_key = object()

    class Bearer:
        credential_id = "fixture-id"
        expires_at = datetime(2030, 1, 1, tzinfo=UTC)

        @classmethod
        def issue(cls, owner, audience):
            issued.append((owner, audience))
            return cls()

        def write(self, destination):
            written.append(destination)

    monkeypatch.setattr(api, "boot", lambda: kernel)
    monkeypatch.setattr(api, "ApiBearer", Bearer)
    monkeypatch.setattr(api, "CurrentUser", user_key)
    monkeypatch.setattr(api, "build", lambda actual, **kwargs: built.append(kwargs) or "private-app")
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: None)
    api.serve(private=True, announce=announced.append)
    assert kernel.resolved == [user_key, user_key]
    assert issued[0][0] == "owner"
    assert issued[0][1].startswith("hz-private-api:")
    assert written == [tmp_path / "api" / "fixture-id.json"]
    assert isinstance(built[0]["credentials"], Bearer)
    assert built[0]["audience"] == issued[0][1]
    assert announced == [f"Private API credential saved to {written[0]}; expires 2030-01-01T00:00:00+00:00"]


def _argv(monkeypatch, *argv, tty=False):
    terminal = SimpleNamespace(isatty=lambda: tty)
    exits = []

    def leave(code):
        exits.append(code)
        raise SystemExit(code)

    fake = SimpleNamespace(argv=["hz", *argv], stdout=terminal, stdin=terminal, exit=leave)
    monkeypatch.setattr(cli, "sys", fake)
    return exits


def test_cli_main_reports_configuration_errors_through_facade_hooks(monkeypatch):
    exits = _argv(monkeypatch, "system", "doctor")
    printed = []

    def broken():
        message = "fixture config"
        raise cli.HeinzelError(message)

    monkeypatch.setattr(cli, "boot", broken)
    monkeypatch.setattr(cli, "err_console", SimpleNamespace(print=printed.append))
    monkeypatch.setattr(cli, "message", lambda title, text: f"{title}|{text}")
    monkeypatch.setattr(cli, "EX_CONFIG", 99)
    with pytest.raises(SystemExit):
        cli.main()
    assert exits == [99]
    assert printed[0] == "Configuration error:|fixture config"


def test_cli_main_interactive_start_uses_banner_show_console_and_build(monkeypatch):
    _argv(monkeypatch, tty=True)
    kernel = _Kernel(Path("/nonexistent"))
    seen = []
    console = object()
    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda actual: pytest.fail("interactive status stays offline"))
    monkeypatch.setattr(cli, "_banner", lambda actual: seen.append(("banner", actual)))
    monkeypatch.setattr(cli, "console", console)
    monkeypatch.setattr(cli, "show", lambda actual, output: seen.append(("show", actual, output)))
    monkeypatch.setattr(
        cli, "build", lambda actual, **kwargs: lambda **call: seen.append(("build", actual, kwargs, call))
    )
    cli.main()
    assert seen == [
        ("banner", kernel),
        ("show", kernel, console),
        ("build", kernel, {}, {"args": ["--help"], "standalone_mode": False}),
    ]


def test_cli_main_dispatch_waits_for_the_patched_update_check(monkeypatch):
    _argv(monkeypatch, "system", "doctor")
    kernel = _Kernel(Path("/nonexistent"))
    seen = []
    monkeypatch.setattr(cli, "boot", lambda: kernel)
    monkeypatch.setattr(cli, "start_check", lambda actual: SimpleNamespace(wait=lambda: seen.append("waited")))
    monkeypatch.setattr(cli, "_banner", lambda actual: pytest.fail("only a bare run shows the banner"))
    monkeypatch.setattr(cli, "build", lambda actual, **kwargs: lambda: seen.append(("ran", kwargs)))
    cli.main()
    assert seen == [("ran", {}), "waited"]


def test_cli_main_uninstall_parses_before_boot(monkeypatch):
    exits = _argv(monkeypatch, "system", "uninstall", "--fixture")
    from heinzel.heads.cli import _uninstall

    monkeypatch.setattr(cli, "boot", lambda: pytest.fail("maintenance parses before discovery"))
    monkeypatch.setattr(_uninstall, "main", lambda arguments: 7 if arguments == ["--fixture"] else 1)
    with pytest.raises(SystemExit):
        cli.main()
    assert exits == [7]
    assert cli.sys is not sys
