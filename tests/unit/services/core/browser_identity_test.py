"""The browser bridge and its relay keep kernel paths, class homes, seams and the peer UID check (K4b)."""

import json
import os
import pickle
import socket
import threading

import pytest

import heinzel.kernel
from heinzel.kernel import _browser as published_browser
from heinzel.kernel import _browser_relay as published_relay
from heinzel.services.core import _browser as browser_service
from heinzel.services.core import _browser_relay as relay_service
from heinzel.services.core import _private_control

pytestmark = pytest.mark.unit


def test_both_historical_paths_are_their_service_modules():
    assert published_browser is browser_service
    assert published_relay is relay_service
    assert relay_service.HeinzelError is heinzel.kernel.HeinzelError
    assert issubclass(browser_service.BrowserError, heinzel.kernel.HeinzelError)
    assert relay_service.private_write is _private_control.private_write


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("heinzel.kernel._browser", "BrowserBridge"),
        ("heinzel.kernel._browser", "BrowserCaller"),
        ("heinzel.kernel._browser", "BrowserCommand"),
        ("heinzel.kernel._browser", "BrowserError"),
        ("heinzel.kernel._browser", "BrowserCommitError"),
        ("heinzel.kernel._browser", "PageImage"),
        ("heinzel.kernel._browser_relay", "BrowserRelay"),
        ("heinzel.kernel._browser_relay", "relay"),
        ("heinzel.kernel._browser_relay", "peer_uid"),
    ],
)
def test_moved_definitions_keep_their_published_module_and_pickle_path(module, name):
    value = getattr(published_browser if module.endswith("_browser") else published_relay, name)
    assert (value.__module__, value.__qualname__) == (module, name)
    reference = f"c{module}\n{name}\np0\n.".encode()
    assert pickle.dumps(value, protocol=0) == reference
    assert pickle.loads(reference) is value  # noqa: S301 - fixed reference in test


def test_a_browser_error_and_page_image_round_trip_through_pickle():
    error = published_browser.BrowserError("no tab")
    assert type(pickle.loads(pickle.dumps(error))) is browser_service.BrowserError  # noqa: S301 - own object
    image = published_browser.PageImage(tab="t", url="https://example.org", width=1, height=1, data="AA==")
    assert pickle.loads(pickle.dumps(image)) == image  # noqa: S301 - own object


def _serve_once(relay: relay_service.BrowserRelay) -> list[tuple[str, str, str]]:
    calls: list[tuple[str, str, str]] = []

    def handler(kind: str, session: str, tool: str, _arguments: dict) -> dict:
        calls.append((kind, session, tool))
        return {"ok": True}

    relay._handler = handler
    relay._slots.acquire()  # the accept loop holds a slot for each call it serves
    ours, theirs = socket.socketpair(socket.AF_UNIX)
    with ours:
        ours.sendall(json.dumps({"kind": "heinzel", "session": "s", "tool": "t", "arguments": {}}).encode() + b"\n")
        ours.shutdown(socket.SHUT_WR)
        relay._serve(theirs)
    return calls


def test_the_relay_still_refuses_a_foreign_peer_through_the_historical_seam(monkeypatch):
    relay = object.__new__(relay_service.BrowserRelay)
    relay._slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(published_relay, "peer_uid", lambda _connection: os.getuid() + 1)
    assert _serve_once(relay) == []
    monkeypatch.setattr(published_relay, "peer_uid", lambda _connection: os.getuid())
    assert _serve_once(relay) == [("heinzel", "s", "t")]


def test_the_real_peer_check_reads_this_process_owner():
    ours, theirs = socket.socketpair(socket.AF_UNIX)
    with ours, theirs:
        assert published_relay.peer_uid(theirs) == os.getuid()
