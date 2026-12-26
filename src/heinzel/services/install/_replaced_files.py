"""What a running hz does about its own files being replaced beneath it by an update.

Python loads a module at its first use. After `uv tool install` that use finds the new version's file, or none: names
are missing, a module is gone, and a command that did its work ends with an import error. So the process that replaces
the files loads all of hz first (`load_everything`), and from then on needs nothing of it from the disk.

A server, a daemon or an MCP process can't know that another process is about to do so, and loading everything would
cost each of them 100 MB for good. They answer what they can no longer do with `RestartingError` (`answering`). The
web server's updater then restarts it (`noticed`), once the new hz starts (`_start_check`).
"""

import importlib
import logging
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._errors import HeinzelError

log = get_logger("install.files")

PACKAGE = Path(__file__).resolve().parents[2]
"""The folder of the hz this process runs."""
NOT_RUNNING = ("heinzel.testing", "heinzel._testing", "heinzel.conformance", "heinzel.__main__")
"""The start of the names of what no running hz uses: the test harness, which needs pytest, and the program's entry."""
UPDATED = "Heinzelmännchen was updated while this ran. Start it again."
"""What a process says that nobody restarts: a command, or an agent's connection."""
UPDATING = "Heinzelmännchen is being updated. Try again in a moment."
"""What the web server says, which restarts itself."""
_once = threading.Lock()
_loaded = False
_noticed = threading.Event()
_words = UPDATED


class RestartingError(HeinzelError):
    """What was asked needs a part of hz that this process had not loaded before an update replaced its files."""

    def __init__(self) -> None:
        """Say what happens next, as this process last put it (`say`)."""
        super().__init__(_words)


class Files(NamedTuple):
    """What tells one installation of hz from another."""

    package: tuple[int, int, int, int] | None
    """The package's own file; None while there is none."""
    installed: tuple[str, ...]
    """The versions beside it that are recorded as installed: none for a checkout, two halfway through an update."""


def files() -> Files:
    """The installation this process loads from, as it is now."""
    try:
        found = (PACKAGE / "__init__.py").stat()
        package = found.st_dev, found.st_ino, found.st_mtime_ns, found.st_size
    except OSError:
        package = None
    return Files(package, tuple(sorted(path.name for path in PACKAGE.parent.glob("heinzel-*.dist-info"))))


_started_with = files()


def changed() -> bool:
    """Whether the installation is no longer the one this process started from; never for a checkout."""
    return bool(_started_with.installed) and files() != _started_with


def replaced() -> bool:
    """Whether this process now loads from another version's files, or from none.

    The same version installed again is neither: `hz system plugin add` does that, and nothing is missing then.
    """
    now = files()
    return changed() and (now.package is None or now.installed != _started_with.installed)


def notice() -> None:
    """Something this process should do needs the files it started from, which were replaced."""
    _noticed.set()


def noticed() -> bool:
    """Whether this process has already failed at something because its files were replaced."""
    return _noticed.is_set()


def say(words: str) -> None:
    """Answer with `words` from here on what this process can't do because its files were replaced."""
    global _words  # noqa: PLW0603 - once per process
    _words = words


def forget() -> None:
    """The files this process started from are back: nothing is missing any more."""
    _noticed.clear()


@contextmanager
def answering() -> Generator[None]:
    """Say that hz is being updated when the block fails because its files were replaced.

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
        notice()
        log_event(log, "update.files_replaced", level=logging.WARNING, outcome="missing", exc_info=True)
        raise RestartingError from exc


def caused(problem: Exception) -> bool:
    """Whether `problem`, caught by somebody else, came only from replaced files (`answering`)."""
    if isinstance(problem, RestartingError):
        return True
    if not isinstance(problem, ImportError | AttributeError | TypeError) or _loaded or not replaced():
        return False
    notice()
    return True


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


def load_before_change(prefix: Path) -> None:
    """Load all of hz when this process runs from the tool in `prefix`, whose files are about to be replaced."""
    if runs_from(prefix):
        load_everything()


def _load(name: str) -> None:
    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - it could not have been used either: the update goes on
        log_event(log, "update.load_first", level=logging.DEBUG, missing=name, error=type(exc).__name__)


__all__ = [
    "RestartingError",
    "answering",
    "built_in_modules",
    "caused",
    "changed",
    "files",
    "forget",
    "load_before_change",
    "load_everything",
    "notice",
    "noticed",
    "replaced",
    "runs_from",
    "say",
]
