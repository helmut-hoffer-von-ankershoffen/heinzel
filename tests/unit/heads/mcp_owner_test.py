"""The CLI and web app only ask the native controller, the one owner of the managed MCP server (ADR 0175, 4pih.3).

A fictional owner answers on a real Unix socket in a temporary configuration folder; nothing here reaches a real app.
"""

import json
import shutil
import socket
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from heinzel.heads import _mcp_owner as owner
from heinzel.kernel import HeinzelError, Settings
from heinzel.testing import scaled
from heinzel.testing.transports import CliHarness

pytestmark = pytest.mark.unit

READY = {
    "generation": "g-fictional",
    "endpoint": "http://127.0.0.1:8123/mcp",
    "state": "ready",
    "readiness": "authenticated-initialized",
    "ownership": "retained-child",
    "descendants": "unverified",
    "tools": 3,
}
STOPPED = {
    "generation": "g-fictional",
    "state": "stopped",
    "ownedServer": "closed",
    "descendants": "unverified",
    "forced": False,
    "termination": "graceful",
}
ON = Settings(features=frozenset({"managed_mcp"}))
OFF = Settings(features=frozenset())


@pytest.fixture
def config(monkeypatch) -> Iterator[Path]:
    # A Unix socket path is limited to about 104 bytes on macOS: pytest's tmp_path can be longer.
    folder = Path(tempfile.mkdtemp(prefix="hzo-"))
    monkeypatch.setenv("HZ_CONFIG_HOME", str(folder))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


class Owner:
    """A fictional owner: answers each connection with the next scripted bytes and records what it was sent."""

    def __init__(self, path: Path, answers: list[bytes]) -> None:
        path.parent.mkdir(mode=0o700, exist_ok=True)
        self.received: list[bytes] = []
        self._answers = answers
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(str(path))
        path.chmod(0o600)
        self._server.listen()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        for answer in self._answers:
            connection, _ = self._server.accept()
            with connection:
                self.received.append(connection.recv(512))
                connection.sendall(answer)

    def close(self) -> None:
        self._thread.join(timeout=scaled(5))
        self._server.close()


def line(data: object) -> bytes:
    return json.dumps(data).encode() + b"\n"


@pytest.fixture
def serve(config) -> Iterator[list[Owner]]:
    owners: list[Owner] = []
    yield owners
    for running in owners:
        running.close()


def start_owner(serve: list[Owner], answers: list[bytes]) -> Owner:
    running = Owner(owner.control_path(), answers)
    serve.append(running)
    return running


def test_nothing_answering_is_unavailable(config):
    assert owner.ask("check", ON).state == "unavailable"
    (config / "mcp-owner").mkdir(mode=0o700)
    assert owner.ask("stop", ON).state == "unavailable"
    # A socket whose owner died: it is there but refuses.
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(str(owner.control_path()))
    dead.close()
    owner.control_path().chmod(0o600)
    assert owner.ask("check", ON).as_json() == {"op": "check", "state": "unavailable", "folder": str(config)}


def test_start_sends_only_the_operation_and_shows_the_receipt(serve):
    running = start_owner(serve, [line({"version": 1, "op": "start", "receipt": READY})])
    answer = owner.ask("start", ON)
    assert running.received == [b'{"version": 1, "op": "start"}\n']
    assert answer.as_json() == {"op": "start", "state": "ready", "receipt": READY}
    assert "token" not in json.dumps(answer.as_json())


def test_stop_says_descendants_are_not_verified(serve):
    start_owner(serve, [line({"version": 1, "op": "stop", "receipt": STOPPED})])
    answer = owner.ask("stop", OFF)
    assert answer.state == "stopped"
    assert answer.as_json()["receipt"]["descendants"] == "unverified"


def test_start_waits_for_the_preview_but_check_and_stop_do_not(serve):
    running = start_owner(serve, [line({"version": 1, "op": "check", "refused": "not-running"})])
    assert owner.ask("start", OFF).as_json() == {"op": "start", "state": "refused", "reason": "preview-off"}
    assert owner.ask("check", OFF).as_json() == {"op": "check", "state": "refused", "reason": "not-running"}
    assert running.received == [b'{"version": 1, "op": "check"}\n']


@pytest.mark.parametrize(
    "raw",
    [
        line({"version": 1, "op": "start", "receipt": {**READY, "token": "hzmcp_fictional"}}),
        line({"version": 1, "op": "start", "receipt": {**READY, "descendants": "verified"}}),
        line({"version": 1, "op": "start", "receipt": {**READY, "endpoint": "http://example.test/mcp"}}),
        line({"version": 1, "op": "start", "receipt": STOPPED}),
        line({"version": 1, "op": "stop", "receipt": READY}),
        line({"version": 2, "op": "start", "receipt": READY}),
        line({"version": 1, "op": "stop", "refused": "busy"}),
        line({"version": 1, "op": "start", "refused": "because"}),
        line([READY]),
        b"not json\n",
        json.dumps({"version": 1, "op": "start", "receipt": READY}).encode(),
        b"x" * (owner.ANSWER_LIMIT + 10) + b"\n",
    ],
)
def test_an_answer_outside_the_schema_is_unverified_and_never_echoed(serve, raw):
    start_owner(serve, [raw])
    assert owner.ask("start", ON).as_json() == {"op": "start", "state": "unverified"}


def test_a_loose_or_linked_owner_folder_or_socket_is_refused(config, serve):
    folder = config / "mcp-owner"
    folder.mkdir(mode=0o700)
    folder.chmod(0o755)
    with pytest.raises(HeinzelError, match="not private"):
        owner.ask("check", ON)
    folder.chmod(0o700)
    elsewhere = config / "elsewhere.sock"
    elsewhere.write_text("")
    owner.control_path().symlink_to(elsewhere)
    with pytest.raises(HeinzelError, match="not private"):
        owner.ask("stop", ON)
    owner.control_path().unlink()
    start_owner(serve, [])
    owner.control_path().chmod(0o666)
    with pytest.raises(HeinzelError, match="not private"):
        owner.ask("check", ON)


def test_an_owner_that_does_not_answer_in_time_leaves_the_state_unknown(serve, monkeypatch):
    monkeypatch.setitem(owner.WAIT, "check", 0.2)
    path = owner.control_path()
    path.parent.mkdir(mode=0o700)
    silent = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    silent.bind(str(path))
    path.chmod(0o600)
    silent.listen()
    try:
        with pytest.raises(HeinzelError, match="unknown"):
            owner.ask("check", ON)
    finally:
        silent.close()


def test_cli_commands_ask_the_owner_and_confirm_start_and_stop(make_kernel, settings, serve):
    flagged = settings.model_copy(update={"features": frozenset({"managed_mcp"})})
    cli = CliHarness(make_kernel(builtins=True, settings_=flagged))
    running = start_owner(
        serve,
        [
            line({"version": 1, "op": "start", "receipt": READY}),
            line({"version": 1, "op": "check", "receipt": READY}),
            line({"version": 1, "op": "stop", "receipt": STOPPED}),
            line({"version": 1, "op": "check", "receipt": READY}),
            line({"version": 1, "op": "stop", "receipt": STOPPED}),
        ],
    )
    declined = cli.invoke(["system", "serve", "mcp-owned-start"], stdin="n\n")
    assert declined.exit_code == 1
    assert running.received == []
    started = cli.invoke(["system", "serve", "mcp-owned-start", "--yes", "--json"])
    assert started.exit_code == 0, started.output
    assert json.loads(started.stdout) == {"op": "start", "state": "ready", "receipt": READY}
    checked = cli.invoke(["system", "serve", "mcp-owned-check", "--json"])
    assert json.loads(checked.stdout)["state"] == "ready"
    stopped = cli.invoke(["system", "serve", "mcp-owned-stop", "--json"], stdin="y\n")
    assert stopped.exit_code == 0, stopped.output
    assert json.loads(stopped.stdout.splitlines()[-1])["receipt"]["descendants"] == "unverified"
    # Without --json a person reads one line, which never claims the server's own processes were stopped.
    plain = cli.invoke(["system", "serve", "mcp-owned-check"])
    assert (
        plain.stdout.strip()
        == "Running at http://127.0.0.1:8123/mcp with 3 tools; processes it started are not checked."
    )
    plain = cli.invoke(["system", "serve", "mcp-owned-stop", "--yes"])
    assert plain.stdout.strip() == "Stopped; processes it started are not checked."


def test_cli_exits_non_zero_when_the_owner_is_unavailable_or_refuses(make_kernel, config):
    cli = CliHarness(make_kernel(builtins=True))
    unavailable = cli.invoke(["system", "serve", "mcp-owned-check", "--json"])
    assert unavailable.exit_code == 1
    assert json.loads(unavailable.stdout)["state"] == "unavailable"
    assert "No Heinzel app answers in" in unavailable.stderr
    off = cli.invoke(["system", "serve", "mcp-owned-start", "--yes", "--json"])
    assert off.exit_code == 1
    assert json.loads(off.stdout)["reason"] == "preview-off"
    plain = cli.invoke(["system", "serve", "mcp-owned-start", "--yes"])
    assert (plain.exit_code, plain.stdout) == (1, "")
    assert "Starting it is a preview" in plain.stderr


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"HZ_CONFIG_HOME": "/x/hz"}, "/x/hz"),
        ({"HZ_CONFIG_HOME": "~/hzc"}, "{home}/hzc"),
        ({"HZ_CONFIG_HOME": "~"}, "{home}"),
        ({"HZ_CONFIG_HOME": "", "XDG_CONFIG_HOME": "/x/xdg"}, "/x/xdg/hz"),
        ({"XDG_CONFIG_HOME": "~/xdg"}, "{home}/xdg/hz"),
        ({"HZ_CONFIG_HOME": "relative"}, None),
        ({"XDG_CONFIG_HOME": "relative"}, None),
        ({"HZ_CONFIG_HOME": "~root/x"}, None),
    ],
)
def test_the_owner_folder_is_hz_s_configuration_folder_or_none(monkeypatch, tmp_path, env, expected):
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("HZ_CONFIG_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    found = owner.owner_folder()
    assert (None if found is None else str(found)) == (None if expected is None else expected.format(home=tmp_path))
    if expected is None:
        with pytest.raises(HeinzelError, match="absolute"):
            owner.ask("check", ON)


def test_by_default_the_owner_folder_is_the_platform_s_hz_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("HZ_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    expected = tmp_path / ("Library/Application Support/hz" if sys.platform == "darwin" else ".config/hz")
    assert owner.owner_folder() == expected
