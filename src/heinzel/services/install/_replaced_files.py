"""What a running hz does about its own files being replaced beneath it by an update.

Python loads a module at its first use. After `uv tool install` that use finds the new version's file, or none: names
are missing, a module is gone, and a command that did its work ends with an import error. So the process that replaces
the files loads all of hz first (`load_everything`), and from then on needs nothing of it from the disk.

A server, a daemon or an MCP process can't know that another process is about to do so, and loading everything would
cost each of them 100 MB for good. They answer what they can no longer do with `RestartingError` (`answering`), and the
web server's updater then restarts it at once (`noticed`).
"""

import importlib
import logging
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._errors import HeinzelError

log = get_logger("install.files")

PACKAGE = Path(__file__).resolve().parents[2]
"""The folder of the hz this process runs."""
NOT_RUNNING = ("heinzel.testing", "heinzel._testing", "heinzel.conformance", "heinzel.__main__")
"""The start of the names of what no running hz uses: the test harness, which needs pytest, and the program's entry."""
RESTARTING = "Heinzelmännchen was updated and is restarting. Try again in a moment; if this stays, restart it yourself."
_once = threading.Lock()
_loaded = False
_noticed = threading.Event()


class RestartingError(HeinzelError):
    """What was asked needs a part of hz that this process had not loaded before an update replaced its files."""

    def __init__(self) -> None:
        """Say that it restarts."""
        super().__init__(RESTARTING)


def _files() -> tuple[int, int, int, int] | None:
    """What tells this hz's files from those of another installation; None while there are none."""
    try:
        found = (PACKAGE / "__init__.py").stat()
    except OSError:
        return None
    return found.st_dev, found.st_ino, found.st_mtime_ns, found.st_size


_started_with = _files()


def replaced() -> bool:
    """Whether this process now loads from another version's files, or from none; an installation again is neither."""
    running = getattr(sys.modules["heinzel"], "__version__", "")
    return _files() != _started_with and not (PACKAGE.parent / f"heinzel-{running}.dist-info").is_dir()


def noticed() -> bool:
    """Whether this process has already failed at something because its files were replaced."""
    return _noticed.is_set()


@contextmanager
def answering() -> Generator[None]:
    """Say that hz restarts when the block fails because its files were replaced.

    Old code that meets new files fails at the import, at a name the loaded module lacks or at a changed signature.

    Raises:
        RestartingError: Then.
        ImportError: As raised, like the next two, with the files as they were or all of hz in memory: a bug.
        AttributeError: The same.
        TypeError: The same.
    """
    try:
        yield
    except (ImportError, AttributeError, TypeError) as exc:
        if _loaded or not replaced():
            raise
        _noticed.set()
        log_event(log, "update.files_replaced", level=logging.WARNING, outcome="restarting", exc_info=True)
        raise RestartingError from exc


def runs_from(prefix: Path) -> bool:
    """Whether this process runs hz from the environment `prefix`."""
    running = Path(sys.prefix)
    return running.parent.resolve() / running.name == prefix.parent.resolve() / prefix.name


def built_in_modules() -> list[str]:
    """Every module of the hz this process runs, by its files."""
    parts = (path.relative_to(PACKAGE).with_suffix("").parts for path in PACKAGE.rglob("*.py"))
    names = {".".join(("heinzel", *(p[:-1] if p[-1:] == ("__init__",) else p))) for p in parts}
    return sorted(name for name in names if not name.startswith(NOT_RUNNING))


def load_everything() -> None:
    """Load every module of hz that this process has not used yet, once; about a second.

    A module that can't be loaded here, for example for want of an extra, could not have been used either.
    """
    global _loaded  # noqa: PLW0603 - once per process
    with _once:
        if _loaded:
            return
        writes = sys.dont_write_bytecode
        sys.dont_write_bytecode = True  # compiled files would change the very tool the update has just inspected
        try:
            for name in built_in_modules():
                if name not in sys.modules:
                    _load(name)
        finally:
            sys.dont_write_bytecode = writes
        _loaded = True


def _load(name: str) -> None:
    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - it could not have been used either: the update goes on
        log_event(log, "update.load_first", level=logging.DEBUG, missing=name, error=type(exc).__name__)


__all__ = [
    "RestartingError",
    "answering",
    "built_in_modules",
    "load_everything",
    "noticed",
    "replaced",
    "runs_from",
]
