"""Health checks that may never come back: each gets a limited time, and none runs twice at once.

Doctor, the connectors and a playbook's checklist ask the checks of every module and plugin, for every open page again
and again. A check that waits for a dead disk or a program that hangs can't be stopped from outside: it keeps its
thread. So the asker waits outside that thread, and once the check's time is over it reports that as a finding and goes
on with the others. The run stays noted until it comes back. Until then nobody starts the check again, and nobody waits
for it again: it costs one thread and one wait, however often anybody looks.
"""

import contextvars
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import Protocol
from weakref import WeakKeyDictionary

from heinzel.services.core._github_limit import clock
from heinzel.services.core._headline import UNANSWERED
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._health import Check, Status

log = get_logger("health")

LIMIT = 15.0
"""Seconds a check may take. One that starts a program gives that up after 10 and can still say so itself."""
LEAST = 5.0
"""Seconds a check gets at least, however many in the same look did not answer before it: a healthy one needs less."""
END = 2.0
"""Seconds a command that has done its work waits for what a check left running."""

type Provider = Callable[..., list[Check]]
type Answer = list[Check] | Exception
"""What a check found, or the error it ended with."""


class _Origin(Protocol):
    @property
    def builtin(self) -> bool: ...
    @property
    def distribution(self) -> str: ...


class _Record(Protocol):
    @property
    def qualname(self) -> str: ...
    @property
    def origin(self) -> _Origin: ...


class _Kernel(Protocol):
    def call[R](self, func: Callable[..., R], /) -> R: ...


class _Run:
    """One run of a check, from its start until it comes back."""

    def __init__(self, owner: str, provider: Provider) -> None:
        self.owner = owner
        self.provider = provider
        self.since = time.time()
        self.began = time.monotonic()
        self.back = threading.Event()

    def left(self, limit: float) -> float:
        """Seconds until it has had `limit` seconds, 0 once it has."""
        return max(0.0, self.began + limit - time.monotonic())


class _Runs:
    """The checks at work in one kernel, whoever asked."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._at_work: dict[int, _Run] = {}

    def begin(self, owner: str, provider: Provider) -> tuple[_Run, bool]:
        """The run of `provider` at work, or a new one; whether it is new, so the caller has to do it."""
        with self._guard:
            if (run := self._at_work.get(id(provider))) is not None:
                return run, False
            run = self._at_work[id(provider)] = _Run(owner, provider)
            return run, True

    def end(self, run: _Run) -> None:
        """`run` came back: the check may run again."""
        with self._guard:
            del self._at_work[id(run.provider)]
        run.back.set()
        if (took := time.monotonic() - run.began) > LIMIT:
            log_event(log, "health.check.back", owner=run.owner, seconds=round(took))

    def any(self) -> bool:
        """Whether a check is at work."""
        with self._guard:
            return bool(self._at_work)


_RUNS: WeakKeyDictionary[_Kernel, _Runs] = WeakKeyDictionary()


class HealthLook:
    """One look at health checks. It asks them one after the other, on one thread of its own.

    That thread stays behind with a check that does not answer in time, and a new one goes on with the others. Each
    wait that was in vain halves the time the checks after it get: where a dead disk holds them all, the look still
    comes to its end.
    """

    def __init__(self, kernel: _Kernel) -> None:
        """Look at checks of `kernel`."""
        self._kernel = kernel
        self._runs = _RUNS.setdefault(kernel, _Runs())
        self._limit = LIMIT

    def ask(self, asked: Sequence[tuple[_Record, Provider]]) -> list[Answer]:
        """What each check answers now, in order: one finding for a check that does not answer in time.

        A run that somebody else started may have read something before this asker changed it, so its answer is not
        used: once it is back, the check runs again.

        Raises:
            BaseException: What a check raised that is no error and no exit, such as an interrupt.
        """
        if not asked:
            return []
        errand = _Errand(self._kernel, self._runs, asked, self._limit)
        found = errand.finish()
        self._limit = errand.limit
        return found


class _Errand:
    """The checks of one question: a thread works through them while the asker watches how long each takes."""

    def __init__(self, kernel: _Kernel, runs: _Runs, asked: Sequence[tuple[_Record, Provider]], limit: float) -> None:
        self._kernel, self._runs, self._asked, self.limit = kernel, runs, asked, limit
        self._guard = threading.Lock()
        """Held for every change of what follows and of `limit`. A thread changes what follows only while it is
        `_thread`; its last change of `limit` may come later, when nobody reads that any more."""
        self._found: list[Answer] = []
        self._over = threading.Event()
        self._stopped: BaseException | None = None
        self._thread: threading.Thread | None = None
        """The thread at work; any other was left behind and only has to end."""
        self._run: _Run | None = None
        """The check that thread runs now; None while it waits for a run somebody else started."""

    def finish(self) -> list[Answer]:
        try:
            self._go_on()
            while not self._over.wait(self._patience()):
                if self._leave():
                    self._go_on()
        finally:
            with self._guard:
                self._thread = None
        if self._stopped is not None:
            raise self._stopped
        return self._found

    def _go_on(self) -> None:
        # One thread for all: a thread per check, or a word between two threads per check, would slow every look down.
        thread = threading.Thread(
            target=contextvars.copy_context().run, args=(self._work,), name="hz-health", daemon=True
        )
        with self._guard:
            self._thread = thread
        thread.start()

    def _patience(self) -> float:
        with self._guard:
            run = self._run
            return self.limit if run is None or run.back.is_set() else run.left(self.limit)

    def _leave(self) -> bool:
        """Leave the thread behind if its check has had its time; whether it did."""
        with self._guard:
            run = self._run
            if run is None or run.back.is_set() or run.left(self.limit):
                return False
            record, _ = self._asked[len(self._found)]
            self._found.append([_no_answer(record, run.since)])
            self._run = self._thread = None  # from here on what it brings back is nobody's answer
            self._in_vain()
        log_event(log, "health.check.left", level=logging.WARNING, owner=run.owner)
        return True

    def _in_vain(self) -> None:
        self.limit = max(self.limit / 2, LEAST)

    def _work(self) -> None:
        me = threading.current_thread()
        while True:
            with self._guard:
                if self._thread is not me:
                    return
                if len(self._found) == len(self._asked):
                    self._over.set()
                    return
                record, provider = self._asked[len(self._found)]
            stopped: BaseException | None = None
            answer: Answer = []
            try:
                answer = self._answer(record, provider)
            except BaseException as exc:  # noqa: BLE001 - raised again where it was asked for
                stopped = exc
            with self._guard:
                if self._thread is not me:  # the asker went on without this answer
                    return
                self._run = None
                self._found.append(answer)
                if stopped is not None:
                    self._stopped = stopped
                    self._over.set()
                    return

    def _answer(self, record: _Record, provider: Provider) -> Answer:
        while True:
            run, new = self._runs.begin(record.qualname, provider)
            if new:
                break
            if (left := run.left(self.limit)) and not run.back.wait(left):
                with self._guard:
                    self._in_vain()
            if not run.back.is_set():
                return [_no_answer(record, run.since)]
        try:
            with self._guard:
                if self._thread is not threading.current_thread():  # the asker is gone: nobody wants to know
                    return []
                self._run = run
            return self._kernel.call(provider)
        except SystemExit:  # it would end the whole server, or a command before the others have answered
            return [_exited(record)]
        except Exception as exc:  # noqa: BLE001 - the asker says it in its own words
            return exc
        finally:
            self._runs.end(run)


def _remedy(record: _Record) -> str:
    if record.origin.builtin:
        return "report it"
    return f"update, reinstall or remove the plugin {record.origin.distribution}"


def _exited(record: _Record) -> Check:
    detail, fix = f"The health check of {record.qualname} tried to end hz.", _remedy(record)
    cause = f"Heinzel couldn't check {record.qualname.rpartition('.')[2]}"
    return Check(name="checks", status=Status.DOWN, detail=detail, fix=fix[0].upper() + fix[1:], cause=cause)


def _no_answer(record: _Record, since: float) -> Check:
    return Check(
        name="checks",
        status=Status.DEGRADED,
        detail=f"The health check of {record.qualname} did not answer in time (asked at {clock(since)}).",
        fix=f"Look again later. If it stays, restart hz, then {_remedy(record)}",
        cause=UNANSWERED,
        remedy="Look again later",
    )


def end_in_time(
    code: object,
    *,
    timer: Callable[[float, Callable[[], None]], threading.Timer] = threading.Timer,
    end: Callable[[int], object] = os._exit,
) -> None:
    """Let this process end with exit code `code` in `END` seconds at the latest, if a check is still at work.

    Python doesn't wait for the check's own thread, but for every thread of a pool that the check waits for.
    """
    if not any(runs.any() for runs in list(_RUNS.values())):
        return

    def overdue() -> None:
        for stream in (sys.stdout, sys.stderr):
            with suppress(Exception):  # closed, or its reader is gone
                stream.flush()
        end(code if isinstance(code, int) else int(code is not None))

    deadline = timer(END, overdue)
    deadline.daemon = True
    deadline.start()
