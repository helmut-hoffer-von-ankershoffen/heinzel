"""Web assembly preserves the published factory and live runtime hooks."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

import pytest
from fastapi._compat import v2

from heinzel.heads import web
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration


def test_simultaneous_harness_builds_leave_default_lookup_unchanged(make_kernel, settings, tmp_path, monkeypatch):
    other = settings.model_copy(update={"state_dir": tmp_path / "other"})
    kernels = [make_kernel(builtins=True), make_kernel(builtins=True, settings_=other)]
    lookup = web.devices_for_user
    add_terminal = web._terminal.add_route
    rendezvous, stands = Barrier(2), {}

    def overlapping_build(app, **kwargs):
        rendezvous.wait(timeout=scaled(5))
        assert web.devices_for_user is lookup
        stands[id(app)] = kwargs["still"]
        return add_terminal(app, **kwargs)

    monkeypatch.setattr(web._terminal, "add_route", overlapping_build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        harnesses = list(pool.map(lambda kernel: WebHarness(kernel, port=8000, token="session-token"), kernels))
    assert harnesses[0].devices is not harnesses[1].devices
    assert web.devices_for_user is lookup
    phone, _ = harnesses[0].devices.pair("phone")  # each app asks its own list of devices
    assert [stands[id(harness.app)](phone.id) for harness in harnesses] == [True, False]


def test_simultaneous_builds_construct_route_fields_one_at_a_time(make_kernel, monkeypatch):
    # FastAPI swaps the process-wide warning filters around each field; overlapping builds leaked pydantic's warning.
    kernels = [make_kernel(builtins=True), make_kernel(builtins=True)]
    construct = v2.ModelField.__post_init__
    guard, active, most = Lock(), [0], [0]
    rendezvous = Barrier(2)
    add_terminal = web._terminal.add_route

    def overlapping_build(*args, **kwargs):
        rendezvous.wait(timeout=scaled(5))
        return add_terminal(*args, **kwargs)

    def counted(self):
        with guard:
            active[0] += 1
            most[0] = max(most[0], active[0])
        try:
            time.sleep(scaled(0.0002))  # widen the window an unserialized build would overlap in
            construct(self)
        finally:
            with guard:
                active[0] -= 1

    monkeypatch.setattr(web._terminal, "add_route", overlapping_build)
    monkeypatch.setattr(v2.ModelField, "__post_init__", counted)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda kernel: WebHarness(kernel, port=8000, token="session-token"), kernels))
    assert most[0] == 1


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
