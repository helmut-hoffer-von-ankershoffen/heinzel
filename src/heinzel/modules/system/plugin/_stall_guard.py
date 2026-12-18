"""A plugin change that stalls is ended, so it never holds the installation lock for days (raf0m).

Every step of a plugin change has its own time limit (uv 15 minutes, git and GitHub seconds), yet a change as a whole
had none: a process that hung anyway (Pro 18 Dec: `hz system plugin add ... --confirm` for 2 days 8 hours) held the
plugin installer lock and its mutation marker until someone killed it by hand, and every update waited.

The guard runs beside the installer lock (`PluginReceipts.installing`). When the change outlives `CHANGE_DEADLINE`, it
first writes an abandoned-change receipt beside the operation receipts, naming the process, when it started and why
it ends. In a command (the change runs on the main thread) it then stops the command's own child processes and, if
the change still hasn't ended after `EXIT_GRACE`, ends the process with `STALLED_EXIT`: the kernel releases every lock
it held, its operation receipt reads as unknown (its owner is gone), and the daemon's self-heal archives the
mutation marker of an owner that exited (`daemon._abandoned_mutation`). In a server (the change runs on a worker
thread) the receipt and a warning are all: its other children and requests are not this change's to end.
"""

import contextlib
import json
import logging
import os
import secrets
import signal
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Self

from heinzel.kernel._logging import log_event

if TYPE_CHECKING:
    import psutil

log = logging.getLogger(__name__)

CHANGE_DEADLINE = timedelta(minutes=30)
"""The longest a plugin change may hold the installer lock: twice uv's own limit, then it counts as stalled."""
EXIT_GRACE = timedelta(minutes=1)
"""How long a stalled command may take to end by itself once its children were stopped."""
STALLED_EXIT = 124
"""The exit status of a command ended as stalled, as with timeout(1)."""
STOP_SECONDS = 5.0
"""How long a stopped child may take to end after SIGTERM before it is killed."""
ABANDONED_PREFIX = "abandoned-change-"


def stop_children() -> list[int]:
    """Stop every child process of this process (and theirs), politely first; the ids that were stopped."""
    import psutil  # noqa: PLC0415 - only a stalled change needs it

    try:
        children = psutil.Process().children(recursive=True)
    except psutil.Error:
        return []
    for child in children:
        try:
            child.send_signal(signal.SIGTERM)
        except psutil.Error:
            continue
    deadline = time.monotonic() + STOP_SECONDS
    while any(_alive(child) for child in children) and time.monotonic() < deadline:
        time.sleep(0.1)
    for child in children:
        if _alive(child):
            with contextlib.suppress(psutil.Error):
                child.kill()
    return [child.pid for child in children]


def _alive(child: "psutil.Process") -> bool:
    """Whether `child` still runs: an exited one its parent hasn't reaped yet doesn't."""
    import psutil  # noqa: PLC0415 - only a stalled change needs it

    try:
        return child.is_running() and child.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


class StallGuard:
    """Ends a plugin change that holds the installer lock longer than `deadline`; see the module."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, by keyword
        self,
        directory: Path,
        *,
        deadline: timedelta = CHANGE_DEADLINE,
        grace: timedelta = EXIT_GRACE,
        stop: Callable[[], list[int]] = stop_children,
        exit_process: Callable[[int], object] = os._exit,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Watch a change whose receipts live in `directory`; nothing runs until it is entered."""
        self._directory = directory
        self._deadline, self._grace = deadline, grace
        self._stop, self._exit, self._clock = stop, exit_process, clock
        self._ended = threading.Event()
        self._timer: threading.Timer | None = None
        self._started: datetime | None = None
        self._command = False
        self.receipt: Path | None = None
        """The abandoned-change receipt, once the change stalled."""

    def __enter__(self) -> Self:
        """Start watching."""
        self._started = self._clock()
        self._command = threading.current_thread() is threading.main_thread()
        self._timer = threading.Timer(self._deadline.total_seconds(), self._stalled)
        self._timer.daemon = True
        self._timer.name = "hz-plugin-stall-guard"
        self._timer.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        """The change ended: nothing is stopped any more."""
        self._ended.set()
        if self._timer is not None:
            self._timer.cancel()

    def _stalled(self) -> None:
        if self._ended.is_set():
            return
        stopped = self._stop() if self._command else []
        ends = self._command and not self._ended.wait(self._grace.total_seconds())
        if self._ended.is_set():  # stopping its children let the change end by itself: its locks went the usual way
            return
        self.receipt = self._write(stopped, "process-exit" if ends else "kept-running")
        log_event(
            log,
            "plugin.change.stalled",
            level=logging.WARNING,
            outcome="error",
            pid=os.getpid(),
            minutes=round(self._deadline.total_seconds() / 60),
            stopped=stopped,
            receipt=self.receipt.name if self.receipt else None,
        )
        if ends:
            self._exit(STALLED_EXIT)

    def _write(self, stopped: list[int], ending: str) -> Path | None:
        """Write the abandoned-change receipt durably; None when it can't be written (the change still ends)."""
        now = self._clock()
        facts = {
            "action": "abandon-stalled-plugin-change",
            "pid": os.getpid(),
            "started_at": self._started.isoformat() if self._started else None,
            "abandoned_at": now.isoformat(),
            "deadline_seconds": round(self._deadline.total_seconds()),
            "stopped_children": stopped,
            "ending": ending,
        }
        path = self._directory / f"{ABANDONED_PREFIX}{now:%Y%m%dT%H%M%S}-{os.getpid()}-{secrets.token_hex(4)}.json"
        try:
            self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(facts, indent=2, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            log.warning("the abandoned plugin change receipt couldn't be written", exc_info=True)
            return None
        return path
