"""The real children of the resident scheduler: one process per run, in its own session and process group (ADR 0169)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
    "heinzel.modules.system.daemon._process_use",
]

import contextlib
import logging
import os
import signal
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, TYPE_CHECKING, cast

from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon import _nothing_due, _run_receipts
from heinzel.modules.system.daemon._process_use import Waited, process_use
from heinzel.services.core._error_kind import broke
from heinzel.services.core._job_start import VARIABLE, JobStart
from heinzel.services.core._service_mark import VARIABLE as MARK
from heinzel.services.core._service_mark import ServiceMark

if TYPE_CHECKING:
    from psutil import Process

    from heinzel.modules.system.daemon._child import Child

logger = logging.getLogger(__name__)
_SAID: set[Path] = set()
"""The error logs whose absence was told already: once per process."""

KILL_WAIT = 5.0
"""How long a killed child may take to end (seconds)."""


class ProcessChild:
    """A real child in its own process group."""

    def __init__(self, process: subprocess.Popen[bytes], listening: int | None = None) -> None:
        """Watch `process`, which may tell something through the pipe read at `listening` (`_nothing_due`)."""
        self._process = process
        self._listening = listening
        self._word: bytes | None = None
        self._tree: list[Process] | None = None
        self._known: list[Process] | None = None
        self._used: float | None = None
        self._waits: dict[int, tuple[Waited, float]] = {}
        self._waited: float | None = None
        self._polling = False

    @property
    def pid(self) -> int:
        """Its process id, which is also its process group id."""
        return self._process.pid

    def poll(self) -> int | None:
        """Its exit code once it ended; reaping it also says what it used."""
        if self._process.returncode is not None or self._polling:  # a stop signal's handler may poll within a poll
            return self._process.returncode
        self._polling = True
        try:
            pid, status, usage = os.wait4(self._process.pid, os.WNOHANG)
            if pid:
                self._used = usage.ru_utime + usage.ru_stime
                self._process.returncode = os.waitstatus_to_exitcode(status)
        except ChildProcessError:  # reaped elsewhere: Popen has its own answer for that
            code = self._process.poll()
        else:
            code = self._process.returncode
        finally:
            self._polling = False
        if code is not None:
            self._hear()
        return code

    def word(self) -> bytes | None:
        """What it told before it ended."""
        return self._word

    def _hear(self) -> None:
        """Read what the ended child told, and close the pipe; a descendant that holds the other end changes nothing."""
        listening, self._listening = self._listening, None
        if listening is None:
            return
        with contextlib.suppress(OSError):  # nothing was told, and something still holds the other end
            os.set_blocking(listening, False)
            self._word = os.read(listening, _nothing_due.MOST_BYTES + 1) or None
        os.close(listening)

    def terminate(self) -> None:
        """SIGTERM to its process group."""
        _signal_group(self._process.pid, signal.SIGTERM)

    def kill(self) -> None:
        """SIGKILL to its process group, then reap it."""
        _signal_group(self._process.pid, signal.SIGKILL)
        deadline = time.monotonic() + KILL_WAIT
        while self.poll() is None and time.monotonic() < deadline:
            time.sleep(0.005)
        if self._process.returncode is None:
            log_event(logger, "daemon.child.unkillable", level=logging.WARNING, pid=self._process.pid)

    def cpu_seconds(self) -> float | None:
        """User and system CPU time of the child and its descendants, in seconds; once it ended, the final sum."""
        if self._used is not None:
            return self._used
        import psutil  # noqa: PLC0415 - only the resident service measures children

        try:
            total = 0.0
            for process in self._look(again=False):
                with contextlib.suppress(psutil.Error):  # one that ended meanwhile counts nothing
                    times = cast("tuple[float, ...]", process.cpu_times())  # user and system are the first two
                    total += times[0] + times[1]
        except psutil.Error:
            return None
        return total

    def rss_mb(self) -> float | None:
        """Memory the child and its descendants hold, wherever it is."""
        import psutil  # noqa: PLC0415 - only the resident service measures children

        try:
            self._known = self._look(again=True)
        except psutil.Error:
            return None
        return self.known_mb()

    def known_mb(self) -> float:
        """Memory of the child and the descendants the last look found; an ended one counts nothing.

        What left RAM for want of space counts too (`_process_use`), or a job that grew and then sits still is missed.
        """
        import psutil  # noqa: PLC0415 - only the resident service measures children

        total = 0
        with contextlib.suppress(psutil.Error):
            self._known = self._known or [psutil.Process(self._process.pid)]
        for process in self._known or ():
            with contextlib.suppress(psutil.Error):
                use = process_use(process.pid)
                total += use.memory if use is not None else process.memory_info().rss
        return total / 1_000_000

    def waited_seconds(self) -> float | None:
        """How long the child and the descendants the last look found waited for a processor, added up since the start.

        One that ended keeps what the last call counted for it. None while the system doesn't say.
        """
        for pid in {self._process.pid, *(process.pid for process in self._known or ())}:
            process, before = self._waits.get(pid, (Waited(), 0.0))
            use = process_use(pid)
            total = process.look(use, time.monotonic()) if use is not None else None
            if total is not None:
                self._waited = (self._waited or 0.0) + max(0.0, total - before)
                self._waits[pid] = process, total
        return self._waited

    def _look(self, *, again: bool) -> "list[Process]":
        """The child and its descendants; the CPU time takes the ones its memory was just read from.

        Finding descendants lists every process of the machine.
        """
        import psutil  # noqa: PLC0415 - only the resident service measures children

        found, self._tree = self._tree, None
        if again or found is None:
            parent = psutil.Process(self._process.pid)
            found = [parent, *parent.children(recursive=True)]
        if again:
            self._tree = found
        return found


@dataclass(frozen=True, slots=True)
class ProcessSpawner:
    """Starts `<command> system daemon run-job ID [--slot ISO]`, each in its own session and process group."""

    command: Sequence[str]
    """How to run hz: the shim, or `python -m heinzel`."""
    environment: Mapping[str, str] | None = None
    stderr: Path | None = None
    starts: Mapping[str, JobStart] = field(default_factory=dict[str, JobStart])
    """The jobs whose plugin may be loaded alone; every other run loads all plugins."""
    service_start: str = ""
    """Names this start of the background service: its first run checks all receipts (`_run_receipts`)."""
    mark: ServiceMark | None = None
    """What tells a child that this service started it (`_service_mark`); None for one that needs no such word."""

    def __call__(self, task_id: str, slot: datetime | None) -> "Child":
        """Start the child for one run.

        Raises:
            OSError: If it can't be started.
        """
        argv = [*self.command, "system", "daemon", "run-job", task_id, *(["--slot", slot.isoformat()] if slot else [])]
        if self.stderr is None:
            return self._start(argv, subprocess.DEVNULL, self._environment(task_id), self.mark)
        errors = self._errors(self.stderr)
        if errors is None:
            return self._start(argv, subprocess.DEVNULL, self._environment(task_id), self.mark)
        with errors:
            return self._start(argv, errors, self._environment(task_id), self.mark)

    @staticmethod
    def _errors(path: Path) -> IO[bytes] | None:
        """The children's error log, opened for appending; its folder is made (0700, as `install` does) if it is gone.

        If it can't be made or opened, the run goes without the file and the log says so once.
        """
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            return path.open("ab")
        except OSError as exc:
            if path not in _SAID:
                _SAID.add(path)
                log_event(
                    logger, "daemon.children.log_missing", level=logging.WARNING, path=str(path), error=broke(exc)
                )
            return None

    def _environment(self, task_id: str) -> dict[str, str] | None:
        own = dict(self.environment) if self.environment is not None else None
        if self.service_start:
            own = {**(os.environ if own is None else own), _run_receipts.VARIABLE: self.service_start}
        if (start := self.starts.get(task_id)) is None:
            return own
        return {**(os.environ if own is None else own), VARIABLE: start.variable()}

    @staticmethod
    def _start(
        argv: list[str], errors: int | IO[bytes], environment: dict[str, str] | None, mark: ServiceMark | None
    ) -> "Child":
        given = mark.descriptor() if mark is not None else None
        words = {MARK: str(given)} if given is not None else {}
        listening, telling = os.pipe()
        try:
            process = subprocess.Popen(  # noqa: S603 - the fixed hz command and a registered job id, no shell
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                env={
                    **(os.environ if environment is None else environment),
                    _nothing_due.VARIABLE: str(telling),
                    **words,
                },
                start_new_session=True,
                close_fds=True,
                pass_fds=(telling,) if given is None else (telling, given),
            )
        except BaseException:
            os.close(listening)
            raise
        finally:
            os.close(telling)
        return ProcessChild(process, listening)


def _signal_group(pid: int, sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)
