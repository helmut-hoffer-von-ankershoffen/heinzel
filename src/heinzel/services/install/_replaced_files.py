"""What a running hz does about its own files being replaced beneath it by an update.

Python loads a module at its first use. After `uv tool install` that use finds the new version's file, or none: names
are missing, a module is gone, and a command that did its work ends with an import error. So the process that replaces
the files loads all of hz first (`load_everything`), and from then on needs nothing of it from the disk.
"""

import importlib
import logging
import sys
import threading
from pathlib import Path

from heinzel.services.core._logging import get_logger, log_event

log = get_logger("install.files")

PACKAGE = Path(__file__).resolve().parents[2]
"""The folder of the hz this process runs."""
NOT_RUNNING = ("heinzel.testing", "heinzel._testing", "heinzel.conformance", "heinzel.__main__")
"""The start of the names of what no running hz uses: the test harness, which needs pytest, and the program's entry."""
_once = threading.Lock()
_loaded = False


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


__all__ = ["built_in_modules", "load_everything", "runs_from"]
