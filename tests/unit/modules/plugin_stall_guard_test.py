"""A plugin change that stalls is ended, rolled back where it can be, and releases the installer lock (raf0m)."""

import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import psutil
import pytest

from heinzel import HeinzelError
from heinzel.kernel import Caller
from heinzel.kernel.ai._agent_writes import calling
from heinzel.modules.system.plugin._models import PluginSettings
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._stall_guard import (
    ABANDONED_PREFIX,
    KEEP_RECEIPTS,
    STALLED_EXIT,
    StalledChangeError,
    StallGuard,
    is_command,
)
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

_STALLED_ADD = """
import signal, subprocess, sys, time
from datetime import timedelta
from functools import partial
from pathlib import Path
from heinzel import HeinzelError
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._stall_guard import StallGuard

if sys.argv[2] == "deaf":  # a hang the interrupt can't reach either, as in a blocked system call
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR2})
step = timedelta(seconds=0.5)
guard = partial(StallGuard, limit=step, grace=step, poll=timedelta(seconds=0.1), command=True)
try:
    with PluginReceipts(Path(sys.argv[1]), guard=guard).installing():
        deaf = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)"
        child = subprocess.Popen([sys.executable, "-c", deaf])
        print(child.pid, flush=True)
        try:
            time.sleep(120)  # a hung step the change's own limits never end; its child ignores SIGTERM
        finally:
            print("rolled back", flush=True)
except HeinzelError as exc:
    print(type(exc).__name__, flush=True)
    sys.exit(1)
"""


class _Recorder:
    """Stands in for stopping children and ending the process: records each call."""

    def __init__(self) -> None:
        self.stopped = 0
        self.exits: list[int] = []
        self.on_stop: Callable[[], None] = lambda: None

    def stop(self, _since: float | None) -> list[int]:
        self.stopped += 1
        self.on_stop()
        return [4242]

    def exit(self, status: int) -> None:
        self.exits.append(status)

    def guard(
        self, limit: float, *, command: bool = False, progress: Callable[[float | None], object] | None = None
    ) -> Callable[[Path], StallGuard]:
        def make(directory: Path) -> StallGuard:
            return StallGuard(
                directory,
                limit=timedelta(seconds=limit),
                grace=timedelta(seconds=0.3),
                poll=timedelta(seconds=0.05),
                command=command,
                progress=progress or (lambda _since: None),
                stop=self.stop,
                exit_process=self.exit,
            )

        return make


def _gone(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def _abandoned(directory: Path) -> list[Path]:
    return sorted((directory / "plugin-operations").glob(f"{ABANDONED_PREFIX}*.json"))


def _facts(receipt: Path) -> dict[str, Any]:
    facts: dict[str, Any] = json.loads(receipt.read_text())
    return facts


def _wait(done: Callable[[], bool], seconds: float = 5) -> None:
    deadline = time.monotonic() + scaled(seconds)
    while not done() and time.monotonic() < deadline:
        time.sleep(scaled(0.02))


def _stalled_command(tmp_path: Path, mode: str) -> tuple[subprocess.Popen[str], int, list[str]]:
    process = subprocess.Popen(
        [sys.executable, "-c", _STALLED_ADD, str(tmp_path), mode], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    try:
        child = int(process.stdout.readline())
        with (
            pytest.raises(HeinzelError, match="Another plugin installation is running"),
            PluginReceipts(tmp_path).installing(),
        ):
            pass
        process.wait(timeout=scaled(20))
        lines = process.stdout.read().split()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
    return process, child, lines


@pytest.mark.timeout(30)  # a real interpreter that imports hz and stalls past its limit and grace
def test_a_stalled_command_is_interrupted_rolls_back_and_releases_the_lock(tmp_path: Path) -> None:
    process, child, lines = _stalled_command(tmp_path, "hears")
    assert process.returncode == 1  # its own failure path, not an exit that skips it
    assert lines == ["rolled", "back", "StalledChangeError"]
    with PluginReceipts(tmp_path).installing():  # the lock went the usual way
        pass
    _wait(lambda: _gone(child))
    assert _gone(child)  # killed although it ignores SIGTERM
    (receipt,) = _abandoned(tmp_path)
    facts = _facts(receipt)
    assert (facts["action"], facts["pid"], facts["mode"]) == ("abandon-stalled-plugin-change", process.pid, "command")
    assert facts["ending"] == "interrupted"
    assert child in facts["stopped_children"]


@pytest.mark.timeout(30)
def test_a_command_the_interrupt_cant_reach_is_ended_and_its_lock_goes_with_it(tmp_path: Path) -> None:
    process, _, lines = _stalled_command(tmp_path, "deaf")
    assert process.returncode == STALLED_EXIT
    assert lines == []
    with PluginReceipts(tmp_path).installing():
        pass
    (receipt,) = _abandoned(tmp_path)
    assert _facts(receipt)["ending"] == "process-exit"


def test_a_stalled_change_on_a_server_thread_is_interrupted_and_frees_the_lock_while_the_server_runs(
    tmp_path: Path,
) -> None:
    recorder = _Recorder()
    outcome: list[str] = []

    def change() -> None:
        try:
            with PluginReceipts(tmp_path, guard=recorder.guard(0.2)).installing():
                try:
                    for _ in range(400):  # Python keeps running here: the interrupt reaches it
                        time.sleep(scaled(0.01))
                finally:
                    outcome.append("rolled back")
        except StalledChangeError:
            outcome.append("stalled")

    worker = threading.Thread(target=change)
    worker.start()
    worker.join(scaled(5))
    assert outcome == ["rolled back", "stalled"]
    with PluginReceipts(tmp_path).installing():  # a later change goes ahead in the same process
        pass
    assert recorder.exits == []
    (receipt,) = _abandoned(tmp_path)
    facts = _facts(receipt)
    assert (facts["mode"], facts["ending"], facts["stopped_children"]) == ("server", "interrupted", [4242])


def test_children_stopped_are_recorded_even_when_the_change_then_fails_by_itself(tmp_path: Path) -> None:
    recorder = _Recorder()
    killed = threading.Event()
    recorder.on_stop = killed.set

    def change() -> None:
        with PluginReceipts(tmp_path, guard=recorder.guard(0.2)).installing():
            killed.wait(scaled(5))
            msg = "uv failed: killed"  # what a change blocked on a child sees once it is stopped
            raise HeinzelError(msg)

    with pytest.raises(HeinzelError, match="uv failed"):
        change()
    (receipt,) = _abandoned(tmp_path)
    assert _facts(receipt)["ending"] == "children-stopped"
    assert recorder.exits == []


def test_a_change_that_ends_in_time_leaves_no_receipt_and_stops_nothing(tmp_path: Path) -> None:
    recorder = _Recorder()
    with PluginReceipts(tmp_path, guard=recorder.guard(5)).installing():
        pass
    time.sleep(scaled(0.1))
    assert (recorder.stopped, recorder.exits) == (0, [])
    assert _abandoned(tmp_path) == []


def test_a_change_that_finished_is_never_stopped_even_when_its_limit_passes_at_that_moment(tmp_path: Path) -> None:
    recorder = _Recorder()
    guard = recorder.guard(60)(tmp_path)
    with guard:
        pass
    guard._stalled()  # the watch's decision, after the change's exit
    assert (recorder.stopped, recorder.exits, guard.receipt) == (0, [], None)


def test_progress_of_its_children_keeps_a_long_install_going(tmp_path: Path) -> None:
    recorder = _Recorder()
    ticks = iter(range(1_000_000))
    with PluginReceipts(tmp_path, guard=recorder.guard(0.2, progress=lambda _since: next(ticks))).installing():
        time.sleep(scaled(0.6))  # three times the limit, never without progress
    assert (recorder.stopped, recorder.exits) == (0, [])


def test_only_a_person_s_hz_command_is_a_command() -> None:
    assert is_command() is False
    with calling(Caller("person", "cli", attended=True)):
        assert is_command() is True
    with calling(Caller("daemon", "tick")):
        assert is_command() is False


def test_the_limit_is_a_setting_of_thirty_minutes_by_default() -> None:
    assert PluginSettings().change_stall_minutes == 30
    assert PluginSettings(change_stall_minutes=90).change_stall_minutes == 90


def test_old_abandoned_change_receipts_are_pruned(tmp_path: Path) -> None:
    folder = tmp_path / "plugin-operations"
    folder.mkdir()
    for number in range(KEEP_RECEIPTS + 5):
        (folder / f"{ABANDONED_PREFIX}2026010{number:02d}.json").write_text("{}")
    (folder / "operation.json").write_text("{}")
    with PluginReceipts(tmp_path, guard=_Recorder().guard(60)).installing():
        pass
    kept = _abandoned(tmp_path)
    assert len(kept) == KEEP_RECEIPTS
    assert kept[0].name == f"{ABANDONED_PREFIX}202601005.json"
    assert (folder / "operation.json").exists()
