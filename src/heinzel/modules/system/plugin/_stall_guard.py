"""A plugin change that stalls is ended, so it never holds the installation lock for days (raf0m).

Every step of a plugin change has its own time limit (uv 15 minutes, git and GitHub seconds), yet a change as a whole
had none: a process that hung anyway (Pro 18 Dec: `hz system plugin add ... --confirm` for 2 days 8 hours) held the
plugin installer lock and its mutation marker until someone killed it by hand, and every update waited.

The guard runs inside each change's mutation scope (`PluginReceipts.guarding`), with the limit
`[system.plugin] change_stall_minutes` (30 by default). It ends before the scope's rollback starts, so nothing it does
ever lands in a rollback.

In a person's `hz` command every child process is the change's own. The change stalls once none of them started,
ended or used CPU for the limit (or after four times the limit in all). Then, each step only while the change still
runs:

1. It stops the children and writes an abandoned-change receipt beside the operation receipts, with a warning.
   A change blocked on a child then fails the usual way: its mutation scope aborts, the tool's recovery runs.
2. After `EXIT_GRACE` it interrupts the change with `StalledChangeError` (a signal on the main thread): the same
   failure path, rollback included.
3. After another `EXIT_GRACE` it ends the process with `STALLED_EXIT`. The kernel releases its locks; only this step
   skips the rollback. The daemon's self-heal then archives the mutation marker of an owner that exited when the tool
   still matches its startup checkpoint (`daemon._abandoned_mutation`); otherwise the standard reinstall
   (`uvx --from heinzel@latest hz-install`) retires it.

In a server or the daemon, other sessions run children too, so none is stopped and none counts as progress: the
change stalls once its scope ran for the limit in all (each uv step in it has its own 15-minute limit, and a uv retry
can take another 15, so the limit should stay above 30 minutes there). The guard interrupts it on its thread (an
asynchronous exception, step 2), which a change waiting on uv or git receives once that step returns. A change blocked
in a call that never returns keeps the lock until its worker returns or the service restarts: the guard only marks it
abandoned in the receipt and logs an error, and leaves the process running, since ending it would end every other
session; the standard reinstall frees it too.

A change that finished is never ended: its exit marks it ended first, and every step decides under the lock that exit
then takes.
"""

import contextlib
import ctypes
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
from types import FrameType, TracebackType
from typing import TYPE_CHECKING, Any, Self

from heinzel import HeinzelError
from heinzel.kernel import current_caller
from heinzel.kernel._logging import log_event

if TYPE_CHECKING:
    import psutil

log = logging.getLogger(__name__)

CHANGE_DEADLINE = timedelta(minutes=30)
"""The default of `change_stall_minutes`."""
TOTAL_FACTOR = 4
"""However much progress a command's change makes, it counts as stalled after this many times the limit in all."""
EXIT_GRACE = timedelta(minutes=1)
"""How long a stalled change may take to fail by itself after each step, before the next one."""
POLL = timedelta(seconds=15)
"""How often the guard looks at a command's children for progress."""
STOP_SECONDS = 5.0
"""How long a stopped child may take to end after SIGTERM before it is killed."""
STALLED_EXIT = 124
"""The exit status of a command ended as stalled, as with timeout(1)."""
ABANDONED_PREFIX = "abandoned-change-"
KEEP_RECEIPTS = 20
"""How many abandoned-change receipts are kept; older ones go when the next change starts."""
_SIGNAL = signal.SIGUSR2


class StalledChangeError(HeinzelError):
    """The plugin change made no progress for too long and was ended; its own failure path rolls it back."""


def is_command() -> bool:
    """Whether the change runs for a person's `hz` command (the CLI head said so), not in a server or the daemon."""
    try:
        caller = current_caller()
    except HeinzelError:
        return False
    return caller.kind == "person" and caller.id == "cli"


def _children() -> "list[psutil.Process]":
    import psutil  # noqa: PLC0415 - only a command's watch needs it

    try:
        return psutil.Process().children(recursive=True)
    except psutil.Error:
        return []


def child_progress() -> tuple[frozenset[int], int]:
    """What this command's children are doing: which run, and their CPU seconds in all (whole seconds)."""
    import psutil  # noqa: PLC0415 - only a command's watch needs it

    children = _children()
    used = 0.0
    for child in children:
        with contextlib.suppress(psutil.Error):
            times: Any = child.cpu_times()
            used += float(times.user) + float(times.system)
    return frozenset(child.pid for child in children), int(used)


def _alive(child: "psutil.Process") -> bool:
    """Whether `child` still runs: an exited one its parent hasn't reaped yet doesn't."""
    import psutil  # noqa: PLC0415 - only a stalled change needs it

    try:
        return child.is_running() and child.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def stop_children() -> list[int]:
    """Stop this command's child processes (and theirs), politely first; the ids that were stopped."""
    import psutil  # noqa: PLC0415 - only a stalled change needs it

    children = _children()
    for child in children:
        with contextlib.suppress(psutil.Error):
            child.send_signal(signal.SIGTERM)
    deadline = time.monotonic() + STOP_SECONDS
    while any(_alive(child) for child in children) and time.monotonic() < deadline:
        time.sleep(0.1)
    for child in children:
        if _alive(child):
            with contextlib.suppress(psutil.Error):
                child.kill()
    return [child.pid for child in children]


def _async_raise(thread: threading.Thread, error: type[BaseException] | None) -> None:
    """Raise `error` in `thread` at its next Python instruction; None takes back one not raised yet."""
    if thread.ident is not None:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(
            ctypes.c_ulong(thread.ident), None if error is None else ctypes.py_object(error)
        )


class StallGuard:
    """Ends a plugin change that holds the installer lock too long; see the module."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, by keyword
        self,
        directory: Path,
        *,
        limit: timedelta = CHANGE_DEADLINE,
        grace: timedelta = EXIT_GRACE,
        poll: timedelta = POLL,
        command: bool | None = None,
        progress: Callable[[], object] = child_progress,
        stop: Callable[[], list[int]] = stop_children,
        exit_process: Callable[[int], object] = os._exit,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Watch a change whose receipts live in `directory`; nothing runs until it is entered.

        `command` None asks the caller (`is_command`).
        """
        self._directory = directory
        self._limit, self._grace, self._poll = limit, grace, poll
        self._command_given = command
        self._progress, self._stop, self._exit, self._clock = progress, stop, exit_process, clock
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self._command = False
        self._thread = threading.current_thread()
        self._previous: Any = None
        self._watcher: threading.Thread | None = None
        self._signalled = False
        self._started = datetime.now(UTC)
        self.receipt: Path | None = None
        """The abandoned-change receipt, once the change stalled."""

    def __enter__(self) -> Self:
        """Start watching."""
        self._started = datetime.now(UTC)
        self._command = is_command() if self._command_given is None else self._command_given
        self._thread = threading.current_thread()
        if self._command and self._thread is threading.main_thread():
            self._previous = signal.signal(_SIGNAL, self._on_signal)
            self._signalled = True
        self._prune()
        self._watcher = threading.Thread(target=self._watch, name="hz-plugin-stall-guard", daemon=True)
        self._watcher.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        """The change ended: nothing is ended any more, and an interrupt not yet raised is taken back."""
        self._ended.set()  # first: whatever arrives from here on finds the change over
        with self._lock:  # a step that decided before has finished
            if not self._signalled:
                _async_raise(self._thread, None)
        if self._signalled:
            # A signal the guard sent was sent under that lock, so its handler has run by now; once the watch ended no
            # other can come. The handler before the change comes back, never an ignored signal children would inherit.
            if self._watcher is not None:
                self._watcher.join(STOP_SECONDS)
            signal.signal(_SIGNAL, signal.SIG_DFL if self._previous is None else self._previous)

    def _on_signal(self, _number: int, _frame: FrameType | None) -> None:
        if not self._ended.is_set():
            raise StalledChangeError(self._message())

    def _message(self) -> str:
        minutes = round(self._limit.total_seconds() / 60)
        return (
            f"The plugin change made no progress for {minutes} minutes and was ended; it was rolled back. "
            "Try it again; `hz system doctor` names anything left to repair."
        )

    def _watch(self) -> None:
        start = last = self._clock()
        seen = self._progress() if self._command else None
        while not self._ended.wait(self._poll.total_seconds()):
            now = self._clock()
            if self._command and (sample := self._progress()) != seen:
                seen, last = sample, now
            if now - last >= self._limit.total_seconds() or now - start >= TOTAL_FACTOR * self._limit.total_seconds():
                self._stalled()
                return

    def _step(self, action: Callable[[], None]) -> bool:
        """Run `action` unless the change ended; whether it ran."""
        with self._lock:
            if self._ended.is_set():
                return False
            action()
            return True

    def _stalled(self) -> None:
        if self._command:
            if not self._step(lambda: self._record(self._stop(), "children-stopped")):
                return
            if self._ended.wait(self._grace.total_seconds()):
                return  # the change failed by itself once its children went: its own rollback ran

        def interrupt() -> None:
            self._record(None, "interrupted")
            if self._signalled:
                signal.pthread_kill(threading.main_thread().ident or 0, _SIGNAL)
            else:
                _async_raise(self._thread, StalledChangeError)

        if not self._step(interrupt) or self._ended.wait(self._grace.total_seconds()):
            return

        def end() -> None:
            if not self._command:  # other sessions run in this process: it stays, the change stays abandoned
                self._record(None, "abandoned", level=logging.ERROR)
                return
            self._record(None, "process-exit")
            self._exit(STALLED_EXIT)

        self._step(end)

    def _record(self, stopped: list[int] | None, ending: str, *, level: int = logging.WARNING) -> None:
        """Write or update the abandoned-change receipt durably and say so in the log; a write failure only logs."""
        facts: dict[str, object] = {}
        if self.receipt is not None:
            with contextlib.suppress(OSError, ValueError):
                facts = json.loads(self.receipt.read_text(encoding="utf-8"))
        facts.update(
            {
                "action": "abandon-stalled-plugin-change",
                "pid": os.getpid(),
                "mode": "command" if self._command else "server",
                "started_at": self._started.isoformat(),
                f"{ending}_at": datetime.now(UTC).isoformat(),
                "limit_seconds": round(self._limit.total_seconds()),
                "ending": ending,
            }
        )
        if stopped is not None:
            facts["stopped_children"] = stopped
        if self.receipt is not None:
            name = self.receipt.name
        else:
            name = f"{ABANDONED_PREFIX}{datetime.now(UTC):%Y%m%dT%H%M%S}-{os.getpid()}-{secrets.token_hex(4)}.json"
        try:
            self._directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            partial = self._directory / f".{name}.{secrets.token_hex(4)}.tmp"
            descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(facts, indent=2, sort_keys=True) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            partial.replace(self._directory / name)
            self.receipt = self._directory / name
        except OSError:
            log.warning("the abandoned plugin change receipt couldn't be written", exc_info=True)
        log_event(
            log,
            "plugin.change.stalled",
            level=level,
            outcome="error",
            ending=ending,
            stopped=stopped or [],
            receipt=name,
        )

    def _prune(self) -> None:
        """Keep the newest `KEEP_RECEIPTS` abandoned-change receipts."""
        with contextlib.suppress(OSError):
            found = sorted(self._directory.glob(f"{ABANDONED_PREFIX}*.json"), key=lambda path: path.name)
            for old in found[:-KEEP_RECEIPTS]:
                old.unlink(missing_ok=True)
