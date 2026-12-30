"""Hypothesis profiles for the property tests: a bounded example count, so each one stays inside the unit budget.

`ci` (chosen when the CI variable is set, as on GitHub Actions) also derandomizes, so every CI run tries the same
examples and takes the same time; `dev` explores new examples on every local run. `HYPOTHESIS_PROFILE` overrides.
"""

import fcntl
import functools
import os
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from importlib import import_module
from inspect import isbuiltin
from pathlib import Path
from typing import Any

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from pydantic_ai import models  # imported at collection: the guard below would import it inside the first test

settings.register_profile("dev", max_examples=40, deadline=None, database=None)
settings.register_profile("ci", settings.get_profile("dev"), derandomize=True, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE") or ("ci" if os.environ.get("CI") else "dev"))


def pytest_collection_finish() -> None:
    """Prepare static dependency data before any test's clock starts.

    Cold Unicode tables and bundled model prices have each exhausted the first unit test's 5 s budget.
    Collection still counts toward the session cap; model construction and tool execution stay inside each test.
    """
    st.text().validate()
    import_module("genai_prices.data")


@pytest.fixture(autouse=True)
def no_paid_model_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit tests can use FunctionModel/TestModel, never a real paid provider by accident."""
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)


REFUSING_GH = """#!/bin/sh
echo "gh $*" >> "${0%/*}/started"
echo "the suite stays offline: a unit test started gh" >&2
exit 1
"""


@contextmanager
def no_real_gh(folder: Path) -> Iterator[None]:
    """Put `folder` first on the PATH, with a `gh` that only notes that it was started; one start fails the test."""
    gh, started = folder / "gh", folder / "started"
    if not gh.exists():
        gh.write_text(REFUSING_GH, encoding="utf-8")
        gh.chmod(0o755)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PATH", str(folder), prepend=os.pathsep)
        yield
    if started.exists():
        calls = started.read_text(encoding="utf-8")
        started.unlink()
        pytest.fail(f"a unit test started the machine's gh; put a stub first on its PATH:\n{calls}", pytrace=False)


_GH_FOLDER = pytest.StashKey[Path]()
_GH_GUARD = pytest.StashKey[AbstractContextManager[None]]()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> Iterator[None]:
    """No unit test starts the GitHub CLI of the machine: it would ask GitHub as whoever runs the tests.

    Without a HOME it also leaves `.local/state/gh/device-id` in the folder it was started in, which was this checkout.
    The PATH is set before the first fixture and put back after the last: a fixture's own `monkeypatch`, undone after a
    guard inside it, would leave the folder on the PATH of every later test.
    """
    if (folder := item.config.stash.get(_GH_FOLDER, None)) is None:
        folder = item.config.stash[_GH_FOLDER] = Path(tempfile.mkdtemp(prefix="hz-no-real-gh-"))
        item.config.add_cleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
    item.stash[_GH_GUARD] = guard = no_real_gh(folder)
    guard.__enter__()
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> Iterator[None]:
    """Put the PATH back once every fixture is done, and fail a test that started `gh`."""
    try:
        return (yield)
    finally:
        if (guard := item.stash.get(_GH_GUARD, None)) is not None:
            del item.stash[_GH_GUARD]
            guard.__exit__(None, None, None)


class _UnsyncedConnection(sqlite3.Connection):
    """Skip the stores' explicit request for synchronous commits in tests that opt in."""

    def execute(self, sql: str, *parameters: Any) -> sqlite3.Cursor:
        return super().execute("PRAGMA synchronous = OFF" if sql == "PRAGMA synchronous = FULL" else sql, *parameters)


@pytest.fixture
def berlin_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The computer's clock is Berlin's, as a person there has it; a machine of the CI has UTC."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()  # Linux takes a new zone only when it is told to
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def without_claude_code(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """This computer has no Claude Code, as on the CI's machines: a run in the background would ask the installed one.

    It is not what these tests are about, and one that hangs held each run for ten seconds, past the end of its test.
    """
    monkeypatch.setenv("HZ_SYSTEM_RUNNER__CLAUDE_EXECUTABLE", str(tmp_path / "no-claude"))


@pytest.fixture(autouse=True)
def no_file_syncs(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip direct file flush waits unless the test is about durability, a crash or the order of syncs.

    A sync takes as long as the disk's queue. On a hosted runner one took over 5 s and failed whichever test was in it.
    A process that a test starts is a real run of its program and syncs as it always does.
    """
    if request.node.get_closest_marker("real_disk_syncs"):
        return
    control = fcntl.fcntl
    full_sync = getattr(fcntl, "F_FULLFSYNC", None)  # only a Mac has it

    def written(descriptor: int) -> None:
        del descriptor

    def controlled(descriptor: int, command: int, *argument: Any) -> Any:
        return 0 if command == full_sync else control(descriptor, command, *argument)

    monkeypatch.setattr(os, "fsync", written)
    monkeypatch.setattr(fcntl, "fcntl", controlled)


@pytest.fixture
def no_disk_waits(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also skip explicit SQLite sync requests when a test opts in and does not check durability."""
    if not request.node.get_closest_marker("real_disk_syncs"):
        monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect, factory=_UnsyncedConnection))


@pytest.fixture
def flushed_inodes(no_file_syncs: None, monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Record the device and inode of each file or directory successfully flushed to the OS."""
    real_fsync = os.fsync
    assert isbuiltin(real_fsync), "flushed_inodes requires pytest.mark.real_disk_syncs"
    flushed: list[tuple[int, int]] = []

    def sync(descriptor: int) -> None:
        info = os.fstat(descriptor)
        real_fsync(descriptor)
        flushed.append((info.st_dev, info.st_ino))

    monkeypatch.setattr(os, "fsync", sync)
    return flushed
