"""The thread of a relay ends quietly however its relay ends, and a real fault is told in the log (ADR 0162)."""

import errno
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.claude._shared_line import SharedLine
from heinzel.services.core._browser_relay import CONNECTIONS, RECORD, BrowserRelay, relay
from heinzel.services.session._outside_crew import _Line
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

KINDS = [BrowserRelay, SharedLine, _Line]
ENDED = "browser.relay.ended"


def answer(*_: object) -> dict[str, Any]:
    return {"text": "here"}


def ask(folder: Path) -> dict[str, Any] | None:
    return relay(folder, "local", "", "tabs", {})


def events(caplog: pytest.LogCaptureFixture) -> list[object]:
    return [getattr(record, "event", None) for record in caplog.records]


@pytest.fixture
def thrown(monkeypatch) -> Iterator[list[object]]:
    """What left a thread, which else only a later test would be blamed for."""
    seen: list[object] = []
    monkeypatch.setattr(threading, "excepthook", lambda left: seen.append(left.exc_value))
    yield seen
    assert seen == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_thread_that_begins_after_its_relay_was_closed_ends_quietly(kind, tmp_path, caplog):
    line = kind(tmp_path, answer)
    line.close()
    line._run()  # as when the computer is so busy that the thread gets its first moment only now
    assert ENDED not in events(caplog)


@pytest.mark.parametrize("kind", KINDS)
def test_closing_wakes_the_thread_and_leaves_nothing_behind(kind, tmp_path, thrown):
    line = kind(tmp_path, answer)
    assert ask(tmp_path) == {"text": "here"}
    line.close()
    assert not line._thread.is_alive()
    assert line._socket.fileno() == -1
    assert not line.path.exists()
    assert not (tmp_path / "ui" / RECORD).exists()
    assert ask(tmp_path) is None
    line.close()  # once more does nothing


def test_the_socket_is_closed_only_when_its_thread_has_ended(tmp_path, monkeypatch, thrown):
    """Its number may be another socket's a moment later, and the thread would take that one's calls."""
    line = BrowserRelay(tmp_path, answer)
    close, running = socket.socket.close, []

    def closed(one: socket.socket) -> None:
        if one is line._socket:
            running.append(line._thread.is_alive())
        close(one)

    monkeypatch.setattr(socket.socket, "close", closed)
    line.close()
    assert running == [False]


class Broken(BrowserRelay):
    """A relay whose thread meets a fault as soon as nobody calls."""

    _look_seconds = 0.01
    fault: Exception = OSError(errno.EMFILE, "Too many open files")
    closed_first = False

    def _look(self) -> None:
        if self.closed_first:
            self._closed.set()
            self._socket.close()
        raise self.fault


@pytest.mark.parametrize("fault", [OSError(errno.EMFILE, "Too many open files"), LookupError("a mistake in hz")])
def test_a_fault_is_told_in_the_log_and_nobody_waits_for_the_relay(fault, tmp_path, monkeypatch, caplog, thrown):
    monkeypatch.setattr(Broken, "fault", fault)
    line = Broken(tmp_path, answer)
    try:
        line._thread.join(process_hang())
        assert ENDED in events(caplog)
        assert ask(tmp_path) is None
    finally:
        line.close()


def test_a_socket_closed_under_the_thread_is_no_fault(tmp_path, monkeypatch, caplog, thrown):
    monkeypatch.setattr(Broken, "closed_first", True)
    monkeypatch.setattr(Broken, "fault", OSError(errno.EBADF, "Bad file descriptor"))
    line = Broken(tmp_path, answer)
    line._thread.join(process_hang())
    line.close()
    assert ENDED not in events(caplog)


def test_without_a_new_thread_a_caller_hears_so_and_the_next_one_is_served(tmp_path, monkeypatch, caplog, thrown):
    line = BrowserRelay(tmp_path, answer)

    def full(_thread: threading.Thread) -> None:
        msg = "can't start new thread"
        raise RuntimeError(msg)

    try:
        with monkeypatch.context() as no_room:
            no_room.setattr(threading.Thread, "start", full)
            for _ in range(CONNECTIONS + 1):  # none of them keeps a place
                assert "error" in (ask(tmp_path) or {})
        assert "browser.relay.no_thread" in events(caplog)
        assert ask(tmp_path) == {"text": "here"}
    finally:
        line.close()


def test_a_relay_that_gets_no_thread_leaves_nothing_behind(tmp_path, monkeypatch):
    def full(_thread: threading.Thread) -> None:
        msg = "can't start new thread"
        raise RuntimeError(msg)

    monkeypatch.setattr(threading.Thread, "start", full)
    with pytest.raises(HeinzelError, match="no room for one more thread"):
        BrowserRelay(tmp_path, answer)
    assert not (tmp_path / "ui" / RECORD).exists()
    assert ask(tmp_path) is None
