"""A restart of `hz ui` replaces the process although the server it replaces never finishes stopping.

The event loop waits up to five minutes for the work in its default executor (streamed operations, terminals) before
it closes. Until then the old server stayed, and every new request waited in the socket's backlog (the header's refresh
button spinning).
"""

import threading
from types import SimpleNamespace

import pytest

from heinzel.heads import web
from heinzel.heads.web import _resume, _shutdown
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def test_the_restart_deadline_is_short_enough_for_a_person():
    assert _shutdown.RESTART_SECONDS <= 30


def test_a_server_that_never_stops_is_replaced_all_the_same(monkeypatch, tmp_path):
    replaced = threading.Event()
    executed: list[tuple] = []
    while_running: list[bool] = []
    restarts: list = []

    def execute(*args) -> None:
        executed.append(args)
        replaced.set()

    class Server:
        started = True
        should_exit = False

        def run(self, sockets):
            restarts[0]()
            while_running.append(replaced.wait(scaled(5)))  # still "stopping" when the deadline passes

    app = SimpleNamespace(
        state=SimpleNamespace(
            lifecycle=SimpleNamespace(instance="i", version="v"),
            auto_update=SimpleNamespace(start=lambda: None, stop=lambda: None, holding=lambda begins, _what: begins),
        )
    )
    listener = SimpleNamespace(getsockname=lambda: ("127.0.0.1", 8737), fileno=lambda: 3, close=lambda: None)
    fake_os = SimpleNamespace(environ={}, dup=lambda _fd: 7, set_inheritable=lambda *_: None)
    monkeypatch.setattr(_shutdown, "RESTART_SECONDS", 0)
    monkeypatch.setattr(web, "os", fake_os)
    monkeypatch.setattr(web, "_session", lambda *_: (listener, "t" * 32, False))
    monkeypatch.setattr(web, "restart_when_settled", lambda restart, **_: restarts.append(restart) or restart)
    monkeypatch.setattr(web, "build", lambda *_, **__: app)
    monkeypatch.setattr(web, "stopping_server", lambda *_: Server())
    monkeypatch.setattr(
        web,
        "Config",
        SimpleNamespace(load=lambda _: SimpleNamespace(settings=lambda *_: SimpleNamespace(state_dir=tmp_path))),
    )
    monkeypatch.setattr(
        web, "WebPublication", lambda *_, **__: SimpleNamespace(publish=lambda *_, **__: None, close=lambda: None)
    )
    kernel = SimpleNamespace(
        settings=SimpleNamespace(state_dir=tmp_path, activity_sampling=False), provides=lambda _port: False
    )

    web.serve(kernel, static=None, execute=execute)

    assert while_running == [True]
    assert _resume.accept(executed[0][2][web.RESUME], None) == ("7:" + "t" * 32, None)
