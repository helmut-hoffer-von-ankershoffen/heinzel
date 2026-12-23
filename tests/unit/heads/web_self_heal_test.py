"""The web server's background watcher: the installed hz's `system doctor heal`, after start and on its interval."""

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.heads.web import _self_heal
from heinzel.heads.web._self_heal import SelfHealWatcher, change_left, heal_command, installed_hz
from heinzel.kernel import Installation
from heinzel.kernel._lifecycle_repair import LifecycleRepair
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Tool(Installation):
    """An installation that is a standard tool with one verified `hz` link, or not."""

    def __init__(self, *, tool: bool = True, links: tuple[Path, ...] = (Path("/tool/bin/hz"),)) -> None:
        self.tool, self.links = tool, links

    @property
    def is_tool(self) -> bool:
        return self.tool

    def tool_entrypoints(self) -> tuple[Path, ...]:
        if self.links is None:
            msg = "unverified"
            raise HeinzelError(msg)
        return self.links


def test_the_installed_tool_heals_and_nothing_else_does(monkeypatch):
    monkeypatch.delenv("HZ_DESKTOP_ISOLATED", raising=False)
    assert installed_hz(Tool()) == ["/tool/bin/hz", "system", "doctor", "heal"]
    assert installed_hz(Tool(tool=False)) is None
    assert installed_hz(Tool(links=(Path("/tool/bin/hz-install"),))) is None
    assert installed_hz(Tool(links=None)) is None
    monkeypatch.setenv("HZ_DESKTOP_ISOLATED", "1")
    assert installed_hz(Tool()) is None


def test_heal_command_resolves_the_kernels_installation(monkeypatch):
    monkeypatch.delenv("HZ_DESKTOP_ISOLATED", raising=False)
    assert heal_command(SimpleNamespace(resolve=lambda kind: Tool())) == ["/tool/bin/hz", "system", "doctor", "heal"]

    def missing(kind):
        raise LookupError(kind)

    assert heal_command(SimpleNamespace(resolve=missing)) is None
    assert heal_command(object()) is None


def test_it_waits_for_the_server_then_runs_on_its_interval_until_stopped():
    started, ran, done = threading.Event(), [], threading.Event()

    def run(command):
        ran.append(list(command))
        if len(ran) == 2:
            done.set()
        return 0

    watcher = SelfHealWatcher(lambda: ["hz", "heal"], started.is_set, interval=0.01, first_delay=0.01, run=run)
    watcher.start()
    assert not done.wait(scaled(0.2))
    assert ran == []  # nothing before the server answers
    started.set()
    assert done.wait(scaled(5))
    watcher.stop()
    assert watcher._thread is not None
    watcher._thread.join(scaled(5))
    assert not watcher._thread.is_alive()


def test_stopping_before_the_server_started_runs_nothing():
    ran = []
    watcher = SelfHealWatcher(lambda: ["hz"], lambda: False, run=lambda command: ran.append(command) or 0)
    watcher.start()
    watcher.stop()
    assert watcher._thread is not None
    watcher._thread.join(scaled(5))
    assert ran == []


def test_once_reports_the_exit_code_and_survives_a_child_that_fails():
    assert SelfHealWatcher(lambda: None, lambda: True).once() is None
    assert SelfHealWatcher(lambda: ["hz"], lambda: True, run=lambda command: 3).once() == 3

    def broken(command):
        raise subprocess.TimeoutExpired(command, 1)

    assert SelfHealWatcher(lambda: ["hz"], lambda: True, run=broken).once() is None


def test_a_server_that_stops_within_the_first_delay_never_starts_a_child():
    """A start is often an update's relaunch or recovery: a look at once ran repairs against that change."""
    ran = []
    watcher = SelfHealWatcher(lambda: ["hz"], lambda: True, run=lambda command: ran.append(command) or 0)
    assert watcher.first_delay == _self_heal.FIRST_DELAY_SECONDS >= 30  # past a relaunch and its 15 s settle
    watcher.start()
    assert watcher._thread is not None
    watcher._thread.join(scaled(0.3))
    watcher.stop()
    watcher._thread.join(scaled(5))
    assert not watcher._thread.is_alive()
    assert ran == []


def test_a_change_that_ended_half_way_is_looked_at_as_soon_as_the_server_answers():
    """Nothing goes on there any more, and until it is finished no job starts."""
    ran = threading.Event()
    watcher = SelfHealWatcher(lambda: ["hz"], lambda: True, run=lambda _command: ran.set() or 0, left=lambda: True)
    watcher.start()
    assert ran.wait(scaled(5))
    watcher.stop()


def test_whether_a_change_ended_half_way_is_the_repairs_word():
    def kernel(repair):
        return SimpleNamespace(resolve=lambda kind: repair if kind is LifecycleRepair else None)

    assert change_left(kernel(LifecycleRepair(checks=(), left=lambda: True)))
    assert not change_left(kernel(LifecycleRepair(checks=(), left=lambda: False)))
    assert not change_left(kernel(LifecycleRepair(checks=())))

    def broken():
        raise HeinzelError("unreadable")  # noqa: EM101 - a stand-in

    assert not change_left(kernel(LifecycleRepair(checks=(), left=broken)))
    assert not change_left(object())


def test_the_child_runs_without_an_update_check(monkeypatch):
    seen = {}

    def run(command, *, timeout, env):
        seen.update(command=command, timeout=timeout, env=env)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(_self_heal.SYSTEM_RUNNER, "run", run)
    assert _self_heal._run(["hz"]) == 0
    assert seen["env"]["HZ_UPDATE_CHECK"] == "false"
    assert seen["timeout"] == _self_heal.HEAL_TIMEOUT_SECONDS
