"""The process of its own in which a Heinzel works in a folder; private, no command of its own (ADR 0224).

Such a run may take an hour. The background service has room for few children, and ends one that takes much memory
together with all it started, so the service only starts this process and is free again. The app does the same for
*Try it now*. It runs `python -P -m heinzel.modules.heinzel._folder_worker SESSION RUN` with the environment of whoever
started it, so the profile, the home and the state folder are the same. The run stands in the Heinzel's journal already;
this process takes it, once, and nobody can hand it any other work.

It ends with the run, or `LATE` after the run's time is over, whatever hangs. If it is gone before, the background
service says so within a minute and ends the command it left (`_job_left`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_folder",
]

import logging
import os
import re
import signal
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final, override

from pydantic import TypeAdapter, ValidationError

from heinzel import CurrentUser
from heinzel.kernel import Progress, boot
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._rule_folder import runs_for
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.core._error_kind import broke

LATE: Final = timedelta(minutes=5)
"""How long after its time a run that hangs is ended for good."""
TIMED_OUT: Final = 124
_SESSION = TypeAdapter(SessionId)
_RUN = re.compile(r"run-(?:first-)?[0-9a-f]{40}")
_EVENTS = get_logger("heinzel.folder")
_exit: Callable[[int], object] = os._exit  # the end of the process; tests record it instead


class _Ending(Progress):
    """Tells the turn that this process is about to end, as the web server tells its own."""

    def __init__(self, leaving: Callable[[], bool]) -> None:
        self._leaving = leaving

    @override
    def ending(self) -> Callable[[], bool]:
        return self._leaving


def _valid(session: str, run_id: str) -> bool:
    try:
        _SESSION.validate_python(session)
    except ValidationError:
        return False
    return _RUN.fullmatch(run_id) is not None


def _end(code: int) -> None:
    for handler in (*logging.getLogger().handlers, *_EVENTS.handlers, logging.lastResort):
        if handler is not None:
            handler.flush()
    _exit(code)


def _too_late() -> None:
    log_event(_EVENTS, "heinzel.folder.timed_out", level=logging.WARNING)
    _end(TIMED_OUT)


def _ends_on_signals() -> Callable[[], bool]:
    """Whether the computer or a person asked this process to end; the run then ends its command and says so."""
    asked = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda _number, _frame: asked.set())
    return asked.is_set


def main(argv: list[str] | None = None) -> int:
    """Carry out one run that was handed over; 2 for arguments that aren't a chat and a run."""
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 2 or not _valid(*arguments):  # noqa: PLR2004 - the chat and the run
        return 2
    session, run_id = arguments
    leaving, code = _ends_on_signals(), 0

    def until(moment: datetime) -> None:
        timer = threading.Timer(max(0.0, (moment + LATE - datetime.now(UTC)).total_seconds()), _too_late)
        timer.daemon = True
        timer.start()

    try:
        kernel = boot(cwd=Path.home())  # the background service's own folder
        kernel.bind(Progress, _Ending(leaving))
        with kernel.resolve(CurrentUser).local("daemon"), calling(Caller("daemon", "tick")):
            runs_for(kernel, session, run_id).work(session, run_id, leaving, until)
    except Exception as exc:  # noqa: BLE001 - reported in the log; the background service tells the person
        log_event(_EVENTS, "heinzel.folder.broke", level=logging.ERROR, error=broke(exc))
        code = 1
    _end(code)  # never waits for a thread a plugin left running
    return code


if __name__ == "__main__":
    sys.exit(main())
