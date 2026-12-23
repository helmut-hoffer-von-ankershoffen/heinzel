"""A streamed chat turn holds off an automatic update until it has ended, through a real streamed request (ADR 0116).

The web head's middleware gets a streamed response back when its headers go out; the turn runs while its body streams,
and its operation's thread can run on after the browser left.
"""

import asyncio
import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from heinzel import Module, Progress
from heinzel.heads import web
from heinzel.heads._stream import WORK, StreamProgress, streamed
from heinzel.heads.web._auto_update import Activity, AutoUpdater
from heinzel.kernel import OperationLet
from heinzel.modules.system.client import Devices
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests-that-is-long-enough"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def turn_module(started: threading.Event, finish: threading.Event, kernel_of: list) -> Module:
    module = Module("talk", "A chat turn that waits to be told to finish.")

    @module.operation
    def turn() -> str:
        """Answer, slowly."""
        kernel_of[0].resolve(Progress).emitter()("text", {"text": "thinking"})
        started.set()
        assert finish.wait(10)
        return "done"

    return module


def build(make_kernel):
    started, finish, kernel_of = threading.Event(), threading.Event(), []
    kernel = make_kernel(builtins=True, talk=turn_module(started, finish, kernel_of))
    kernel_of.append(kernel)
    app = web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: None)
    updater = app.state.auto_update
    assert isinstance(updater, AutoUpdater)
    return TestClient(app, base_url=BASE), updater, started, finish


def test_a_streamed_turn_is_work_until_its_stream_has_ended(make_kernel):
    client, updater, started, finish = build(make_kernel)
    assert not updater.busy()
    with client.stream("POST", "/api/stream/talk/turn", headers=AUTH) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = response.iter_lines()
        assert "event: text" in next(lines)  # the headers and the first event are out; the turn still runs
        assert started.wait(5)
        assert updater.busy()
        finish.set()
        rest = "\n".join(lines)
    assert "event: result" in rest
    assert not updater.busy()


def test_a_turn_whose_browser_left_is_work_until_its_operation_ends(make_kernel):
    started, finish, kernel_of = threading.Event(), threading.Event(), []
    kernel = make_kernel(builtins=True, talk=turn_module(started, finish, kernel_of))
    kernel_of.append(kernel)
    kernel.bind(Progress, StreamProgress())  # as the web head does: events reach the stream
    activity = Activity()
    operation = next(op for record, op in kernel.lets(OperationLet) if record.qualname == "talk")

    async def leave_early() -> None:
        token = WORK.set((activity.enter, activity.leave))
        try:
            response = streamed(kernel, operation, {})
        finally:
            WORK.reset(token)
        body = response.body_iterator
        await anext(body)  # the first event reached the browser
        await body.aclose()  # and the browser left
        closed.set()

    closed = threading.Event()
    # The loop waits for the operation's thread when it ends, so it runs on a thread of its own.
    loop = threading.Thread(target=asyncio.run, args=(leave_early(),))
    loop.start()
    assert closed.wait(5)
    assert started.wait(5)
    assert activity.busy  # the stream is gone, the operation's thread still answers
    finish.set()
    for _ in range(100):
        if not activity.busy:
            break
        threading.Event().wait(0.05)
    assert not activity.busy
    loop.join(5)


@pytest.mark.parametrize(("method", "counts_on"), [("PUT", True), ("POST", False)])
def test_a_page_that_opens_leaves_the_countdown_and_pairing_a_device_still_holds_it(
    make_kernel, monkeypatch, method, counts_on
):
    """main's Mac lane, 23 December: every page that opens says which device it is. A step of the updater that fell into
    that took the countdown from every window, and a new one began at 30 seconds."""
    client, updater, inside, answer = build(make_kernel)

    def slowly(*_args):
        inside.set()
        assert answer.wait(scaled(10))
        device = SimpleNamespace(id="d1", name="Mira's Mac")
        return device if method == "PUT" else (device, "t" * 43)

    monkeypatch.setattr(Devices, "check" if method == "PUT" else "pair", slowly)
    monkeypatch.setattr(updater, "reason", lambda: None)
    now = updater._clock()
    updater._next_check = now + timedelta(hours=1)
    due = now + timedelta(minutes=5)
    with updater._editing() as plan:
        plan.core, plan.window_at, plan.apply_at = "99.0.0", now, due
    body = {"token": "t" * 43} if method == "PUT" else {"name": "Mira's Mac"}
    opening = threading.Thread(
        target=client.request, args=(method, "/api/_web/device"), kwargs={"json": body} | {"headers": AUTH}
    )
    opening.start()
    try:
        assert inside.wait(scaled(10))
        updater.tick()
        assert updater.status().apply_at == (due if counts_on else None)
    finally:
        answer.set()
        opening.join(scaled(10))
