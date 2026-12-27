"""How `hz ui` stops: the signal its long-lived responses watch, and the log records a stop keeps out."""

import asyncio
import logging
import signal
import threading
import time

import pytest
import uvicorn

from heinzel.heads.web import _shutdown
from heinzel.heads.web._shutdown import (
    OVERDUE,
    RESTART_SECONDS,
    STOP_SECONDS,
    QuietCancellation,
    Stopping,
    restart_deadline,
    stop_deadline,
)
from heinzel.services.core import _held_work
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("stopped", [False, True], ids=["serving", "stopping"])
def test_only_the_cancellations_of_a_stop_are_kept_out_of_the_log(stopped):
    stopping = Stopping()
    if stopped:
        stopping.stop()
    quiet = QuietCancellation(stopping)

    def record(message: str, exc: BaseException | None = None) -> logging.LogRecord:
        exc_info = (type(exc), exc, None) if exc else None
        return logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, message, (), exc_info)

    cancelled = record("Exception in ASGI application\n", asyncio.CancelledError())
    timed_out = record("Cancel 1 running task(s), timeout graceful shutdown exceeded")
    grouped = record("Exception in ASGI application\n", BaseExceptionGroup("tasks", [asyncio.CancelledError()]))
    assert [quiet.filter(r) for r in (cancelled, timed_out, grouped)] == [not stopped] * 3
    for real in (
        record("Exception in ASGI application\n", RuntimeError("a bug")),
        record("Exception in ASGI application\n", BaseExceptionGroup("tasks", [asyncio.CancelledError(), OSError()])),
    ):
        assert quiet.filter(real)  # a real error logs, stopping or not


def test_stopping_reaches_watchers_in_any_event_loop():
    stopping = Stopping()
    woke: list[bool] = []

    async def watch() -> None:
        with stopping.watch() as stopped:
            threading.Timer(0.05, stopping.stop).start()
            await asyncio.wait_for(stopped.wait(), 1)
            woke.append(stopped.is_set())

    asyncio.run(watch())
    asyncio.run(watch())  # a second loop, as a test's client uses per request
    assert woke == [True, True]


def test_the_stop_deadline_ends_the_process_with_exit_0_and_one_line(capsys):
    started: list[tuple[float, bool]] = []
    ended: list[int] = []

    class Timer(threading.Timer):
        def start(self) -> None:
            started.append((self.interval, self.daemon))
            self.function()  # the deadline passes at once

    deadline = stop_deadline(timer=Timer, end=ended.append)
    assert isinstance(deadline, Timer)
    assert started == [(STOP_SECONDS, True)]  # a daemon: a stop that ends in time isn't held up by it
    assert ended == [0]
    assert capsys.readouterr().err == OVERDUE + "\n"


def test_the_first_ctrl_c_alone_sets_the_stop_deadline(monkeypatch):
    armed: list[bool] = []
    monkeypatch.setattr(_shutdown, "stop_deadline", lambda: armed.append(True))
    stopping = Stopping()
    server = _shutdown.server(uvicorn.Config(lambda *_: None, lifespan="off"), stopping)
    server.handle_exit(signal.SIGINT, None)
    server.handle_exit(signal.SIGINT, None)
    assert armed == [True]
    assert stopping.interrupted
    assert server.force_exit


class _Timer:
    """A `threading.Timer` the test fires itself."""

    def __init__(self, seconds, run):
        self.seconds, self.run, self.daemon, self.started = seconds, run, False, False

    def start(self):
        self.started = True


def _deadline(*, pending=lambda: False, stopping=None):
    timers: list[_Timer] = []
    taken: list[int] = []

    def timer(seconds, run):
        timers.append(_Timer(seconds, run))
        return timers[-1]

    restart_deadline(lambda: taken.append(1), pending, stopping or Stopping(), timer=timer)
    return timers, taken


def test_a_restart_that_is_overdue_takes_over():
    timers, taken = _deadline()
    assert (timers[0].seconds, timers[0].daemon, timers[0].started, taken) == (RESTART_SECONDS, True, True, [])
    timers[0].run()
    assert taken == [1]


def test_an_overdue_restart_waits_while_an_installation_changes():
    changing = [True, False]
    timers, taken = _deadline(pending=lambda: changing.pop(0))
    timers[0].run()
    assert (len(timers), timers[1].started, taken) == (2, True, [])
    timers[1].run()
    assert taken == [1]


def test_an_overdue_restart_after_ctrl_c_stops_instead():
    stopping = Stopping()
    stopping.interrupted = True
    timers, taken = _deadline(stopping=stopping)
    timers[0].run()
    assert taken == []


def test_a_server_that_was_told_to_end_gives_work_of_its_own_a_moment(monkeypatch):
    async def ends(_server, _sockets=None):
        """Nobody waits for a response."""

    monkeypatch.setattr(uvicorn.Server, "shutdown", ends)
    server = _shutdown.server(uvicorn.Config(lambda *_: None, lifespan="off"), stopping := Stopping())
    done = []

    def work():
        while not stopping.stopped:
            time.sleep(scaled(0.01))
        done.append("its end is written")

    _held_work.go_on(work, "held")
    asyncio.run(server.shutdown())
    assert done == ["its end is written"]
