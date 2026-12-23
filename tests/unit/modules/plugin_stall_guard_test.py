"""A plugin change that stalls is ended, rolled back where it can be, and releases the installer lock (raf0m)."""

import contextlib
import json
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import psutil
import pytest

from heinzel import HeinzelError
from heinzel.kernel import Caller
from heinzel.kernel.ai._agent_writes import calling
from heinzel.modules.system.plugin import _stall_guard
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
from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

_STALLED_ADD = """
import signal, subprocess, sys, time
from datetime import timedelta
from functools import partial
from types import SimpleNamespace
from pathlib import Path
from heinzel import HeinzelError
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._stall_guard import StallGuard

if sys.argv[2] == "deaf":  # a hang the interrupt can't reach either, as in a blocked system call
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR2})
# No race with a busy machine: the clock stands until the child runs and is a second further at each reading after that,
# so the limit passes then, whichever thread is late. A change that hears has time to roll back.
graces, running = [0.1, 0.1 if sys.argv[2] == "deaf" else 50], []
readings, seconds = [], []


def clock():
    readings.append(True)
    seconds.extend(running)
    return float(len(seconds))


def watch(guard, watch=StallGuard._watch):
    while sys.argv[3] == "guard-late" and not running:
        time.sleep(0.01)
    watch(guard)


StallGuard._watch = watch
guard = partial(
    StallGuard,
    limit=timedelta(seconds=0.5),
    grace=SimpleNamespace(total_seconds=lambda: graces.pop(0)),
    poll=timedelta(seconds=0.1),
    command=True,
    clock=clock,
)
try:
    receipts = PluginReceipts(Path(sys.argv[1]), guard=guard)
    with receipts.installing(), receipts.guarding():
        deaf = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)"
        while sys.argv[3] == "child-late" and len(readings) < 3:  # the guard has looked twice and saw no child
            time.sleep(0.01)
        child = subprocess.Popen([sys.executable, "-c", deaf])
        print(child.pid, flush=True)
        running.append(child.pid)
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

    def stop(self) -> list[int]:
        self.stopped += 1
        self.on_stop()
        return [4242]

    def exit(self, status: int) -> None:
        self.exits.append(status)

    def guard(
        self,
        limit: float,
        *,
        command: bool = False,
        progress: Callable[[], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> Callable[[Path], StallGuard]:
        def make(directory: Path) -> StallGuard:
            return StallGuard(
                directory,
                limit=timedelta(seconds=limit),
                grace=timedelta(seconds=0.3),
                poll=timedelta(seconds=0.05),
                command=command,
                progress=progress or (lambda: None),
                stop=self.stop,
                exit_process=self.exit,
                clock=clock,
            )

        return make


class _Clock:
    """The guard's clock: one second further at each reading, standing still from `until` on.

    The guard reads it once as it starts and once per poll, so the test decides how far a change gets, whatever the
    machine's load or timeout scale.
    """

    def __init__(self, until: int) -> None:
        self.now, self.until = -1, until
        self.reached = threading.Event()

    def __call__(self) -> float:
        self.now = min(self.now + 1, self.until)
        if self.now == self.until:
            self.reached.set()
        return float(self.now)


@contextlib.contextmanager
def _change(receipts: PluginReceipts) -> Iterator[None]:
    """One plugin change as the service runs it: the installer lock, and the guard inside it."""
    with receipts.installing(), receipts.guarding():
        yield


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


def _wait(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + process_hang()
    while not done() and time.monotonic() < deadline:
        time.sleep(scaled(0.02))


def _stalled_command(tmp_path: Path, mode: str, late: str) -> tuple[subprocess.Popen[str], int, list[str]]:
    process = subprocess.Popen(
        [sys.executable, "-c", _STALLED_ADD, str(tmp_path), mode, late], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout is not None
    try:
        child = int(process.stdout.readline())
        with (
            pytest.raises(HeinzelError, match="Another plugin installation is running"),
            PluginReceipts(tmp_path).installing(),
        ):
            pass
        process.wait(timeout=process_hang())
        lines = process.stdout.read().split()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
    return process, child, lines


@pytest.mark.timeout(30)  # a real interpreter that imports hz and stalls past its limit and grace
@pytest.mark.parametrize("late", ["guard-late", "child-late"])
def test_a_stalled_command_is_interrupted_rolls_back_and_releases_the_lock(tmp_path: Path, late: str) -> None:
    process, child, lines = _stalled_command(tmp_path, "hears", late)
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
@pytest.mark.parametrize("late", ["guard-late", "child-late"])
def test_a_command_the_interrupt_cant_reach_is_ended_and_its_lock_goes_with_it(tmp_path: Path, late: str) -> None:
    process, _, lines = _stalled_command(tmp_path, "deaf", late)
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
    others = iter(range(1_000_000))  # other sessions' children keep busy: not the change's progress
    # The limit is 2 clock seconds and the clock stops at 3: only a change whose others' progress is ignored stalls.
    guard = recorder.guard(2, progress=lambda: next(others), clock=_Clock(until=3))

    def change() -> None:
        try:
            with _change(PluginReceipts(tmp_path, guard=guard)):
                try:
                    for _ in range(4000):  # Python keeps running here: the interrupt reaches it
                        time.sleep(scaled(0.01))
                finally:
                    outcome.append("rolled back")
        except StalledChangeError:
            outcome.append("stalled")

    worker = threading.Thread(target=change)
    worker.start()
    worker.join(process_hang())
    assert outcome == ["rolled back", "stalled"]
    with PluginReceipts(tmp_path).installing():  # a later change goes ahead in the same process
        pass
    assert recorder.exits == []
    (receipt,) = _abandoned(tmp_path)
    facts = _facts(receipt)
    assert (facts["mode"], facts["ending"]) == ("server", "interrupted")
    assert recorder.stopped == 0  # other sessions' children are never the change's to stop


def test_children_stopped_are_recorded_even_when_the_change_then_fails_by_itself(tmp_path: Path) -> None:
    recorder = _Recorder()
    killed = threading.Event()
    recorder.on_stop = killed.set

    def change() -> None:
        with _change(PluginReceipts(tmp_path, guard=recorder.guard(0.2, command=True))):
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
    with _change(PluginReceipts(tmp_path, guard=recorder.guard(5))):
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
    clock = _Clock(until=5)  # two and a half times the limit, a sample of new progress at every poll
    guard = recorder.guard(2, command=True, progress=lambda: next(ticks), clock=clock)
    with _change(PluginReceipts(tmp_path, guard=guard)):
        assert clock.reached.wait(scaled(10))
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
    with _change(PluginReceipts(tmp_path, guard=_Recorder().guard(60))):
        pass
    kept = _abandoned(tmp_path)
    assert len(kept) == KEEP_RECEIPTS
    assert kept[0].name == f"{ABANDONED_PREFIX}202601005.json"
    assert (folder / "operation.json").exists()


def test_a_server_change_the_interrupt_cant_reach_is_marked_abandoned_and_the_server_keeps_running(
    tmp_path: Path,
) -> None:
    recorder = _Recorder()
    release = threading.Event()
    entered = threading.Event()

    outcome: list[str] = []

    def change() -> None:
        try:
            with _change(PluginReceipts(tmp_path, guard=recorder.guard(0.2))):
                entered.set()
                release.wait(scaled(10))  # blocked in a call that doesn't return to Python meanwhile
        except StalledChangeError:
            outcome.append("stalled")  # once it returns, the interrupt still ends it the usual way

    worker = threading.Thread(target=change)
    worker.start()
    entered.wait(scaled(5))
    _wait(lambda: bool(_abandoned(tmp_path)) and _facts(_abandoned(tmp_path)[0])["ending"] == "abandoned")
    (receipt,) = _abandoned(tmp_path)
    assert _facts(receipt)["ending"] == "abandoned"
    assert recorder.exits == []  # never the process of other sessions
    release.set()
    worker.join(scaled(5))
    assert outcome == ["stalled"]


def _custom(_number: int, _frame: object) -> None:
    """A handler the process had before the change."""


@pytest.mark.parametrize("before", ["custom", "default"])
def test_the_signal_handler_before_the_change_comes_back_and_no_child_inherits_an_ignored_signal(before: str) -> None:
    handler = _custom if before == "custom" else signal.SIG_DFL
    previous = signal.signal(signal.SIGUSR2, handler)
    try:
        with StallGuard(Path("/nonexistent"), limit=timedelta(hours=1), command=True):
            assert signal.getsignal(signal.SIGUSR2) not in {_custom, signal.SIG_DFL}
        assert signal.getsignal(signal.SIGUSR2) == handler
        seen = subprocess.run(
            [sys.executable, "-c", "import signal; print(signal.getsignal(signal.SIGUSR2).name)"],
            capture_output=True,
            text=True,
            check=True,
            timeout=scaled(20),
        )
        assert seen.stdout.strip() == "SIG_DFL"  # a later child starts with the default, never an ignored signal
    finally:
        signal.signal(signal.SIGUSR2, previous)


def test_an_interrupt_posted_just_before_the_change_ended_is_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    posted: list[object] = []
    monkeypatch.setattr(_stall_guard, "_async_raise", lambda _thread, error: posted.append(error))
    guard = StallGuard(
        tmp_path, limit=timedelta(hours=1), grace=timedelta(hours=1), command=False, exit_process=lambda _: None
    )
    with guard:
        watcher = threading.Thread(target=guard._stalled)  # the watch decides to interrupt while the change ends
        watcher.start()
        _wait(lambda: posted == [StalledChangeError])
    watcher.join(scaled(5))
    assert posted == [StalledChangeError, None]  # posted, then taken back by the change's exit
