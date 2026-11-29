"""Web assembly preserves the published factory and live runtime hooks."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from heinzel.heads import web
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration


def test_simultaneous_harness_builds_leave_default_lookup_unchanged(make_kernel, monkeypatch):
    kernels = [make_kernel(builtins=True), make_kernel(builtins=True)]
    lookup = web.devices_for_user
    add_terminal = web._terminal.add_route
    rendezvous = Barrier(2)

    def overlapping_build(*args, **kwargs):
        rendezvous.wait(timeout=scaled(5))
        assert web.devices_for_user is lookup
        assert kwargs["accept"].__self__ is not None
        return add_terminal(*args, **kwargs)

    monkeypatch.setattr(web._terminal, "add_route", overlapping_build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        harnesses = list(pool.map(lambda kernel: WebHarness(kernel, port=8000, token="session-token"), kernels))
    assert harnesses[0].devices is not harnesses[1].devices
    assert web.devices_for_user is lookup


def test_build_resolves_late_historical_route_hooks(make_kernel, monkeypatch):
    calls = []

    def terminal(*args, **kwargs):
        calls.append("terminal")

    def bridge(*args, **kwargs):
        calls.append("bridge")

    def updates(*args, **kwargs):
        calls.append("updates")

    monkeypatch.setattr(web._terminal, "add_route", terminal)
    monkeypatch.setattr(web._browser_bridge, "add_route", bridge)
    monkeypatch.setattr(web, "_add_update_routes", updates)
    WebHarness(make_kernel(builtins=True), port=8000, token="session-token", static=None)
    assert calls == ["terminal", "bridge", "updates"]
