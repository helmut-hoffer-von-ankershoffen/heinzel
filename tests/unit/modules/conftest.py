"""Fixtures shared by the tests of modules."""

import errno
import sys
from pathlib import Path

import pytest

from heinzel.services.core import _durable_state as durable


@pytest.fixture(autouse=True)
def _no_places_of_the_test_before():
    """A process knows one hz and its two places; a test must not inherit those of another one."""
    if (places := sys.modules.get("heinzel.modules.heinzel._two_places")) is not None:
        places._known.clear()


@pytest.fixture
def without_commands(monkeypatch):
    """Commands are on for everybody, and only a Mac has them: switched off, a turn is offered the same everywhere."""
    monkeypatch.setenv("HZ_HEINZEL_HANDS", "false")


@pytest.fixture
def failing(monkeypatch):
    """`arm(path, code, times)`: the next `times` reads of `path` fail with `code` (-1: always)."""
    state: dict = {"path": None, "code": 0, "left": 0}
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def patched(name):
        def read(self, *args, **kwargs):
            if state["path"] == self and state["left"] != 0:
                state["left"] -= 1
                raise OSError(state["code"], "failed", str(self))
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))
    monkeypatch.setattr(durable.time, "sleep", lambda seconds: None)

    def arm(path, code, times=1):
        state.update(path=path, code=getattr(errno, code) if isinstance(code, str) else code, left=times)

    arm.off = lambda: state.update(path=None)
    return arm
