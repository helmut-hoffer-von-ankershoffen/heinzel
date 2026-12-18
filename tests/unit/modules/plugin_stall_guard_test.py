"""A plugin change that stalls is ended and releases the installer lock (raf0m)."""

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
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._stall_guard import ABANDONED_PREFIX, STALLED_EXIT, StallGuard
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

_STALLED_ADD = """
import subprocess, sys, time
from datetime import timedelta
from functools import partial
from pathlib import Path
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.testing import scaled
from heinzel.modules.system.plugin._stall_guard import StallGuard

guard = partial(StallGuard, deadline=timedelta(seconds=1), grace=timedelta(seconds=1))
with PluginReceipts(Path(sys.argv[1]), guard=guard).installing():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print(child.pid, flush=True)
    time.sleep(120)  # a hung step the change's own limits never end
"""


class _Recorder:
    """Stands in for stopping children and ending the process: records each call."""

    def __init__(self) -> None:
        self.stopped = 0
        self.exits: list[int] = []

    def stop(self) -> list[int]:
        self.stopped += 1
        return []

    def exit(self, status: int) -> None:
        self.exits.append(status)

    def guard(self, deadline: float, grace: float = 0.2) -> Callable[[Path], StallGuard]:
        def make(directory: Path) -> StallGuard:
            return StallGuard(
                directory,
                deadline=timedelta(seconds=deadline),
                grace=timedelta(seconds=grace),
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


@pytest.mark.timeout(30)  # a real interpreter that imports hz, stalls past a 1 s deadline and a 1 s grace
def test_a_stalled_plugin_add_is_ended_and_releases_the_installer_lock(tmp_path: Path) -> None:
    process = subprocess.Popen([sys.executable, "-c", _STALLED_ADD, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    assert process.stdout is not None
    try:
        child = int(process.stdout.readline())
        with (
            pytest.raises(HeinzelError, match="Another plugin installation is running"),
            PluginReceipts(tmp_path).installing(),
        ):
            pass
        assert process.wait(timeout=scaled(20)) == STALLED_EXIT
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
    with PluginReceipts(tmp_path).installing():  # the lock went with the process
        pass
    deadline = time.monotonic() + scaled(10)
    while not _gone(child) and time.monotonic() < deadline:
        time.sleep(scaled(0.1))
    assert _gone(child)
    (receipt,) = _abandoned(tmp_path)
    facts = _facts(receipt)
    assert facts["action"] == "abandon-stalled-plugin-change"
    assert facts["pid"] == process.pid
    assert facts["ending"] == "process-exit"
    assert child in facts["stopped_children"]


def test_a_change_that_ends_in_time_leaves_no_receipt_and_stops_nothing(tmp_path: Path) -> None:
    recorder = _Recorder()
    with PluginReceipts(tmp_path, guard=recorder.guard(5)).installing():
        pass
    time.sleep(scaled(0.1))
    assert (recorder.stopped, recorder.exits) == (0, [])
    assert _abandoned(tmp_path) == []


def test_a_stalled_change_on_a_server_thread_is_reported_but_its_process_keeps_running(tmp_path: Path) -> None:
    recorder = _Recorder()
    release = threading.Event()

    def change() -> None:
        with PluginReceipts(tmp_path, guard=recorder.guard(0.2)).installing():
            release.wait(scaled(10))

    worker = threading.Thread(target=change)
    worker.start()
    deadline = time.monotonic() + scaled(4)
    while not _abandoned(tmp_path) and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    release.set()
    worker.join(scaled(5))
    (receipt,) = _abandoned(tmp_path)
    assert _facts(receipt)["ending"] == "kept-running"
    assert (recorder.stopped, recorder.exits) == (0, [])
