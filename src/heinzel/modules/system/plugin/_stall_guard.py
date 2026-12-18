"""A plugin change that stalls is ended, so it never holds the installation lock for days (raf0m).

Every step of a plugin change has its own time limit (uv 15 minutes, git and GitHub seconds), yet a change as a whole
had none: a process that hung anyway (Pro 18 Dec: `hz system plugin add ... --confirm` for 2 days 8 hours) held the
plugin installer lock and its mutation marker until someone killed it by hand, and every update waited.

The guard runs beside the installer lock (`PluginReceipts.installing`) and watches the change's child processes. A
change counts as stalled once nothing it runs made progress (a child started or ended, or used CPU) for the limit
(`[system.plugin] change_stall_minutes`, 30 by default), or once it ran four times that long in all. Then, in order,
each step only while the change still hasn't ended:

1. It stops the change's own child processes (in a command all of them; in a server those started since the change
   began) and writes an abandoned-change receipt beside the operation receipts, with a warning in the log. A change
   blocked on a child then fails the usual way: its mutation scope aborts, the tool's recovery runs, its locks go.
2. After `EXIT_GRACE` it interrupts the change itself with `StalledChangeError` (a signal on a command's main thread,
   an asynchronous exception on a server's worker thread), so the same failure path, rollback included, runs there.
3. After another `EXIT_GRACE` it ends the process with `STALLED_EXIT`: the kernel releases every lock, the operation
   receipt reads as unknown (its owner is gone), and a server's service manager starts it again. Only this last step
   skips the in-process rollback; the daemon's self-heal then archives the mutation marker of an owner that exited
   when the tool still matches its startup checkpoint (`daemon._abandoned_mutation`), and otherwise the standard
   reinstall (`uvx --from heinzel@latest hz-install`) retires it, as for any change that died mid-install.

A change that finished never stops anything: the guard decides each step under the lock its exit takes first.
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
"""The default of `change_stall_minutes`: how long a change may run without progress before it counts as stalled."""
TOTAL_FACTOR = 4
"""However much progress it makes, a change counts as stalled after this many times the limit in all."""
EXIT_GRACE = timedelta(minutes=1)
"""How long a stalled change may take to fail by itself after each step, before the next one."""
POLL = timedelta(seconds=15)
"""How often the guard looks at the change's children for progress."""
STOP_SECONDS = 5.0
"""How long a stopped child may take to end after SIGTERM before it is killed."""
STALLED_EXIT = 124
"""The exit status of a process ended as stalled, as with timeout(1)."""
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


def _descendants(since: float | None) -> "list[psutil.Process]":
    import psutil  # noqa: PLC0415 - only the watch needs it

    try:
        found = psutil.Process().children(recursive=True)
    except psutil.Error:
        return []
    if since is None:
        return found
    kept: list[psutil.Process] = []
    for child in found:
        with contextlib.suppress(psutil.Error):
            if child.create_time() >= since:
                kept.append(child)
    return kept


def child_progress(since: float | None) -> tuple[frozenset[int], int]:
    """What the change's children are doing: which run, and their CPU seconds in all (whole seconds)."""
    import psutil  # noqa: PLC0415 - only the watch needs it

    children = _descendants(since)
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


def stop_children(since: float | None) -> list[int]:
    """Stop the change's child processes (and theirs), politely first; the ids that were stopped."""
    import psutil  # noqa: PLC0415 - only a stalled change needs it

    children = _descendants(since)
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


def interrupt_thread(thread: threading.Thread) -> None:
    """Raise `StalledChangeError` in `thread` at its next Python instruction."""
    if thread.ident is not None:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread.ident), ctypes.py_object(StalledChangeError))


class StallGuard:
    """Ends a plugin change that holds the installer lock without progress for too long; see the module."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, by keyword
        self,
        directory: Path,
        *,
        limit: timedelta = CHANGE_DEADLINE,
        grace: timedelta = EXIT_GRACE,
        poll: timedelta = POLL,
        command: bool | None = None,
        progress: Callable[[float | None], object] = child_progress,
        stop: Callable[[float | None], list[int]] = stop_children,
        exit_process: Callable[[int], object] = os._exit,
    ) -> None:
        """Watch a change whose receipts live in `directory`; nothing runs until it is entered.

        `command` None asks the caller (`is_command`): only a command stops every child of its process.
        """
        self._directory = directory
        self._limit, self._grace, self._poll = limit, grace, poll
        self._command_given = command
        self._progress, self._stop, self._exit = progress, stop, exit_process
        self._lock = threading.Lock()
        self._ended = threading.Event()
        self._closing = False
        self._command = False
        self._since: float | None = None
        self._thread = threading.current_thread()
        self._handler: object = None
        self._started = datetime.now(UTC)
        self.receipt: Path | None = None
        """The abandoned-change receipt, once the change stalled."""

    def __enter__(self) -> Self:
        """Start watching."""
        self._started = datetime.now(UTC)
        self._command = is_command() if self._command_given is None else self._command_given
        self._since = None if self._command else time.time() - 1
        self._thread = threading.current_thread()
        if self._command and self._thread is threading.main_thread():
            self._handler = signal.signal(_SIGNAL, self._on_signal)
        self._prune()
        threading.Thread(target=self._watch, name="hz-plugin-stall-guard", daemon=True).start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        """The change ended: nothing is stopped any more."""
        self._closing = True  # before the lock: a signal arriving while this waits for it is ignored
        with self._lock:
            self._ended.set()
        if self._handler is not None:
            signal.signal(_SIGNAL, self._handler)  # type: ignore[arg-type] # pyright: ignore[reportArgumentType]

    def _on_signal(self, _number: int, _frame: FrameType | None) -> None:
        if not self._closing:
            raise StalledChangeError(self._message())

    def _message(self) -> str:
        minutes = round(self._limit.total_seconds() / 60)
        return (
            f"The plugin change made no progress for {minutes} minutes and was ended; it was rolled back. "
            "Try it again; `hz system doctor` names anything left to repair."
        )

    def _watch(self) -> None:
        start = last = time.monotonic()
        seen = self._progress(self._since)
        while not self._ended.wait(self._poll.total_seconds()):
            now, sample = time.monotonic(), self._progress(self._since)
            if sample != seen:
                seen, last = sample, now
            if now - last >= self._limit.total_seconds() or now - start >= TOTAL_FACTOR * self._limit.total_seconds():
                self._stalled()
                return

    def _step(self, action: Callable[[], None]) -> bool:
        """Run `action` unless the change ended; whether it ran."""
        with self._lock:
            if self._ended.is_set() or self._closing:
                return False
            action()
            return True

    def _stalled(self) -> None:
        def stop() -> None:
            stopped = self._stop(self._since)
            self._record(stopped, "children-stopped")

        if not self._step(stop) or self._ended.wait(self._grace.total_seconds()):
            return  # the change failed by itself once its children went: its own rollback ran

        def interrupt() -> None:
            self._record(None, "interrupted")
            if self._handler is not None:
                signal.pthread_kill(threading.main_thread().ident or 0, _SIGNAL)
            else:
                interrupt_thread(self._thread)

        if not self._step(interrupt) or self._ended.wait(self._grace.total_seconds()):
            return

        def end() -> None:
            self._record(None, "process-exit")
            self._exit(STALLED_EXIT)

        self._step(end)

    def _record(self, stopped: list[int] | None, ending: str) -> None:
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
        name = self.receipt.name if self.receipt else f"{ABANDONED_PREFIX}{datetime.now(UTC):%Y%m%dT%H%M%S}"
        if self.receipt is None:
            name += f"-{os.getpid()}-{secrets.token_hex(4)}.json"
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
            level=logging.WARNING,
            outcome="error",
            pid=os.getpid(),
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
