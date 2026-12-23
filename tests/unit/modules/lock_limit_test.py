"""A lock another process holds is waited for a limited time, then the change says so and changes nothing."""

import fcntl
import os
import time
from types import SimpleNamespace

import pytest

from heinzel.modules.system.ui._choices_lock import LOCK, choices_locked
from heinzel.modules.system.write._service import WriteLog
from heinzel.services.core import _durable_state as durable
from heinzel.services.core._durable_state import StateBusyError, StateUnreadableError

pytestmark = pytest.mark.unit


def _hold(path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    return descriptor


def test_a_choice_waits_for_a_stuck_holder_only_so_long(tmp_path, monkeypatch):
    monkeypatch.setattr(durable, "LOCK_SECONDS", 0.3)
    holder = _hold(tmp_path / LOCK)  # a frozen holder: base waits for ever and the web server with it
    try:
        started = time.monotonic()
        with (
            pytest.raises(StateBusyError, match=r"in use by another hz process for 0\.3 seconds; nothing was changed"),
            choices_locked(tmp_path),
        ):
            pytest.fail("the change must not run")
        assert time.monotonic() - started < 5
    finally:
        os.close(holder)
    with choices_locked(tmp_path):  # free again
        pass


def test_a_busy_lock_is_a_refusal_the_callers_already_handle(tmp_path):
    assert issubclass(StateBusyError, StateUnreadableError)


def test_the_write_record_says_so_instead_of_hanging(tmp_path, monkeypatch):
    monkeypatch.setattr(durable, "LOCK_SECONDS", 0.3)
    log = WriteLog(SimpleNamespace(settings=SimpleNamespace(state_dir=tmp_path), lets=lambda _k: []))  # type: ignore[arg-type]
    log._ready()
    holder = _hold(tmp_path / "agent-writes" / "journal.lock")
    try:
        with pytest.raises(StateBusyError), log._exclusive("journal"):
            pytest.fail("the change must not run")
    finally:
        os.close(holder)
