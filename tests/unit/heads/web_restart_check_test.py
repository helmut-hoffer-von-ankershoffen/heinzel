"""A restart asked over the control socket answers first; whether the new hz starts is asked after that."""

import threading

import pytest

from heinzel.heads.web._serve import restart_after_answering
from heinzel.services.install import _replaced_files
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


@pytest.fixture
def changed(monkeypatch):
    """Another process has just changed the installed files."""
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",)))
    monkeypatch.setattr(_replaced_files, "_noticed", threading.Event())


def test_the_client_does_not_wait_for_the_new_hz_to_start(changed):
    started, restarted = threading.Event(), threading.Event()

    def restart():
        assert started.wait(scaled(5))  # a busy Mac: longer than the two seconds the client waits
        restarted.set()

    restart_after_answering(restart)()
    assert not restarted.is_set()  # answered, and not restarted yet
    started.set()
    assert restarted.wait(scaled(5))


def test_a_server_that_stays_leaves_the_rest_to_its_updater(changed):
    def refused():
        raise _replaced_files.RestartingError

    restart_after_answering(refused)()
    assert _replaced_files._noticed.wait(scaled(5))


def test_with_the_files_it_started_from_it_restarts_at_once():
    calls = []
    restart_after_answering(lambda: calls.append(threading.current_thread()))()
    assert calls == [threading.current_thread()]
