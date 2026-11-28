"""Host execution marker for source-captured plugin initialization.

`heinzel.kernel._captured_source` stays the published path and is this very module: every class and function keeps it as
its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

import inspect
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar

from heinzel.services import _resident

_active: ContextVar[tuple[dict[str, object], Callable[[], bool]] | None] = ContextVar("captured_source", default=None)


@contextmanager
def executing_captured_source(module_globals: dict[str, object], verify: Callable[[], bool]) -> Generator[None]:
    """Set the host-owned marker only for one captured module execution."""
    token = _active.set((module_globals, verify))
    try:
        yield
    finally:
        _active.reset(token)


def captured_source_active() -> bool:
    """Whether the calling module is currently executing under the host's captured source loader.

    This reports source-loading context only. It does not grant access, establish publisher trust, or approve a read.
    """
    marker = _active.get()
    frame = inspect.currentframe()
    try:
        if marker is None or frame is None or frame.f_back is None or frame.f_back.f_globals is not marker[0]:
            return False
        try:
            return marker[1]()
        except Exception:  # noqa: BLE001 - an unavailable source must not claim capture
            return False
    finally:
        del frame


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._captured_source")
