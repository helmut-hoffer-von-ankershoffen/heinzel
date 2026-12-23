"""What a service that runs for long writes to its log when something breaks: the kind and the place, never the words.

Python prints what nothing caught, in a thread, in a finalizer or at the end of the process, with the error's own words
to stderr, which is the log of the web server and of the background service. While `service_log` is open, such an error
is an event instead (ADR 0138). It also writes the warnings and errors of the heads, the background service and the
meetings: a command keeps its events off the terminal, but here the terminal is the log.
"""

import logging
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import TracebackType
from typing import override

from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import TextFormatter, get_logger, log_event
from heinzel.spec._errors import HeinzelError

SPEAKERS = (
    "heinzel.heads.",
    "heinzel.web.",
    "heinzel.mcp.http",
    "heinzel.modules.system.daemon.",
    "heinzel.heinzel.org.",
    "heinzel.uncaught",
)
"""The loggers whose events are written: those that `tests/unit/log_words_test.py` holds to `broke`."""
_EVENTS = get_logger("uncaught")
_LONGEST = 80


class _ToStderr(logging.Handler):
    """One line per warning or error event: when, how bad, which, and its fields."""

    @override
    def filter(self, record: logging.LogRecord) -> bool | logging.LogRecord:
        """Only an event of `SPEAKERS`; what is said in words is the terminal's."""
        return super().filter(record) and hasattr(record, "event") and record.name.startswith(SPEAKERS)

    @override
    def emit(self, record: logging.LogRecord) -> None:
        at = datetime.fromtimestamp(record.created, UTC).astimezone().isoformat(timespec="seconds")
        try:
            sys.stderr.write(f"{at} {record.levelname} {TextFormatter().format(record)}\n")
            sys.stderr.flush()
        except (OSError, ValueError):  # a log that is gone breaks nothing
            return


def _said(place: str, error: BaseException | None, **who: str) -> None:
    kind = "unknown" if error is None else broke(error)
    fields = {key: value[:_LONGEST] for key, value in who.items() if value}
    log_event(_EVENTS, f"service.{place}.failed", level=logging.ERROR, error=kind, **fields)  # type: ignore[arg-type]  # no level or exc_info


def _in_thread(args: threading.ExceptHookArgs) -> None:
    if not issubclass(args.exc_type, SystemExit):  # as Python's own: a thread may end that way
        _said("thread", args.exc_value, thread_name="" if args.thread is None else args.thread.name)


def _in_finalizer(args: "sys.UnraisableHookArgs") -> None:
    _said("finalizer", args.exc_value, of=str(getattr(args.object, "__qualname__", type(args.object).__name__)))


def _at_the_end(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, error, trace)
    else:
        _said("process", error)


@contextmanager
def service_log() -> Generator[None]:
    """For as long as a service runs, log what nothing caught by its kind and place.

    An error nobody expected that ends the process is Python's to report after this has closed: for it the hook stays.

    Raises:
        HeinzelError: As the service raised it: the command that started it says it in its own words.
        OSError: The same.
    """
    before = threading.excepthook, sys.unraisablehook, sys.excepthook
    handler, root = _ToStderr(logging.WARNING), logging.getLogger()
    root.addHandler(handler)
    threading.excepthook, sys.unraisablehook, sys.excepthook = _in_thread, _in_finalizer, _at_the_end
    try:
        yield
    except (HeinzelError, OSError):
        raise
    except Exception:
        before = (*before[:2], _at_the_end)
        raise
    finally:
        threading.excepthook, sys.unraisablehook, sys.excepthook = before
        if sys.excepthook is not _at_the_end:
            root.removeHandler(handler)
