"""Workspace version observations distinguish loaded, installed and historical daemon code."""

import os
import platform
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from functools import partial
from ipaddress import IPv4Address
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from fastapi.testclient import TestClient

from heinzel import HeinzelError, __version__
from heinzel.heads import web
from heinzel.heads.web import _workspace_version as route
from heinzel.heads.web._workspace_version import _backend_ip
from heinzel.modules.system.client import _workspace_version as subject
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def test_web_process_start_is_distinct_from_instance_initialization(monkeypatch):
    started = datetime.now(UTC) - timedelta(hours=2)
    initialized = started + timedelta(hours=1)
    monkeypatch.setattr(psutil, "Process", lambda: SimpleNamespace(create_time=started.timestamp))
    monkeypatch.setattr(subject, "_installed", lambda _kernel: subject.WorkspaceInstalledVersion())
    monkeypatch.setattr(subject, "_daemon", lambda _kernel, _now: subject.WorkspaceDaemonVersion())
    result = subject.observe(FakeKernel(), initialized)
    assert result.web.running_since == started
    assert result.web.observed_since == initialized
    assert result.web.backend_ip is None
    assert result.daemon.running_since is None
    assert result.installed.updated_at is None


@pytest.mark.parametrize("timestamp", [0, -1, True, float("nan"), float("inf"), 1e100, None, "unknown"])
def test_invalid_process_start_is_unknown(monkeypatch, timestamp):
    monkeypatch.setattr(psutil, "Process", lambda: SimpleNamespace(create_time=lambda: timestamp))
    assert subject._process_started(datetime.now(UTC)) is None


def test_future_process_start_is_unknown_after_wall_clock_change(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(psutil, "Process", lambda: SimpleNamespace(create_time=(now + timedelta(seconds=1)).timestamp))
    assert subject._process_started(now) is None


@pytest.mark.parametrize("error", [psutil.AccessDenied(), psutil.NoSuchProcess(123), OSError("unavailable")])
def test_process_inspection_failure_is_unknown(monkeypatch, error):
    def inaccessible():
        raise error

    monkeypatch.setattr(psutil, "Process", inaccessible)
    assert subject._process_started(datetime.now(UTC)) is None


class FakeKernel:
    def __init__(self, status=None, *, fail=False):
        self.status = status
        self.fail = fail

    def lets(self, _kind):
        operation = SimpleNamespace(name="status", read_only=True, private=False, heads=None, func=lambda: None)
        return [(SimpleNamespace(qualname="system.daemon"), operation)]

    def available(self, _func):
        return True

    def invoke(self, _operation):
        if self.fail:
            message = "private detail"
            raise HeinzelError(message)
        return self.status


def test_daemon_reports_old_observation_as_historical_and_stale():
    now = datetime(2026, 11, 16, 12, tzinfo=UTC)
    status = SimpleNamespace(
        version="0.9.43",
        last_tick=now - timedelta(hours=1),
        last_tick_interval_minutes=5,
        installed_at=now - timedelta(days=2),
        loaded=True,
        owned=True,
    )
    result = subject._daemon(FakeKernel(status), now)
    assert result.running_version is None
    assert result.running_since is None
    assert result.last_observed_version == "0.9.43"
    assert result.last_observed_at == status.last_tick
    assert result.observation_stale is True
    assert result.registered_at == status.installed_at
    assert result.loaded is True
    assert result.owned is True


def test_builtin_daemon_status_operation_is_selected_without_running_manager(make_kernel, monkeypatch):
    now = datetime.now(UTC)
    status = SimpleNamespace(
        version="0.9.43",
        last_tick=now - timedelta(minutes=1),
        last_tick_interval_minutes=5,
        installed_at=None,
        loaded=True,
        owned=True,
    )
    kernel = make_kernel(builtins=True)
    invoked = []

    def invoke(operation):
        invoked.append(operation.name)
        return status

    monkeypatch.setattr(kernel, "invoke", invoke)
    result = subject._daemon(kernel, now)
    assert invoked == ["status"]
    assert result.last_observed_version == "0.9.43"
    assert result.observation_stale is False


def test_staleness_uses_observed_tick_interval_not_current_registration():
    now = datetime(2026, 11, 16, 12, tzinfo=UTC)
    status = SimpleNamespace(
        version="0.9.43",
        last_tick=now - timedelta(minutes=10),
        interval_minutes=1,
        last_tick_interval_minutes=20,
        installed_at=None,
        loaded=True,
        owned=True,
    )
    assert subject._daemon(FakeKernel(status), now).observation_stale is False
    status.last_tick_interval_minutes = None
    assert subject._daemon(FakeKernel(status), now).observation_stale is None


def test_missing_unavailable_or_unattested_daemon_is_unknown():
    now = datetime(2026, 11, 16, 12, tzinfo=UTC)
    assert subject._daemon(FakeKernel(fail=True), now) == subject.WorkspaceDaemonVersion()
    status = SimpleNamespace(
        version="0.9.43", last_tick=None, last_tick_interval_minutes=5, installed_at=None, loaded=False, owned=False
    )
    result = subject._daemon(FakeKernel(status), now)
    assert result.last_observed_version is None
    assert result.last_observed_at is None
    assert result.observation_stale is None
    assert result.loaded is None
    status.last_tick = now + timedelta(minutes=1)
    assert subject._daemon(FakeKernel(status), now).last_observed_version is None


@pytest.mark.parametrize(
    "operation",
    [
        SimpleNamespace(name="status", read_only=False, private=False, heads=None, func=lambda: None),
        SimpleNamespace(name="status", read_only=True, private=True, heads=None, func=lambda: None),
        SimpleNamespace(name="status", read_only=True, private=False, heads={"cli"}, func=lambda: None),
    ],
)
def test_workspace_never_invokes_non_web_or_private_daemon_operation(operation):
    class Restricted(FakeKernel):
        def lets(self, _kind):
            return [(SimpleNamespace(qualname="system.daemon"), operation)]

    assert subject._daemon(Restricted(), datetime.now(UTC)) == subject.WorkspaceDaemonVersion()


def test_installed_version_is_read_through_the_polled_view_and_never_inferred_from_server():
    class Installation:
        is_tool = True
        version = "0.9.43"

        def polled_core_version(self):
            return self.installed_core_version()

        def installed_core_version(self):
            if self.version is None:
                message = "not verified"
                raise HeinzelError(message)
            return self.version

    installation = Installation()
    kernel = SimpleNamespace(resolve=lambda _type: installation)
    assert subject._installed(kernel).version == "0.9.43"
    installation.version = "0.9.49"
    assert subject._installed(kernel).version == "0.9.49"
    installation.version = None
    result = subject._installed(kernel)
    assert result.version is None
    assert result.updated_at is None


def test_workspace_version_is_authenticated_and_refreshes_installed_facts(make_kernel, monkeypatch):
    monkeypatch.setattr(route, "SlowWorkspaceFacts", partial(subject.SlowWorkspaceFacts, ttl=0))
    current = ["0.9.49"]
    monkeypatch.setattr(subject, "_installed", lambda _kernel: subject.WorkspaceInstalledVersion(version=current[0]))
    monkeypatch.setattr(subject, "_daemon", lambda _kernel, _now: subject.WorkspaceDaemonVersion())
    token = "t" * 43
    app = web.build(make_kernel(builtins=True), port=8000, token=token, static=None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.get("/api/workspace-version").status_code == 401
    response = client.get("/api/workspace-version", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["web"]["version"] == __version__
    assert result["web"]["observed_since"] is not None
    actual_start = datetime.fromtimestamp(psutil.Process().create_time(), UTC)
    assert datetime.fromisoformat(result["web"]["running_since"]) == actual_start
    assert actual_start <= datetime.fromisoformat(result["web"]["observed_since"])
    assert result["installed"] == {"version": "0.9.49", "updated_at": None, "source": None, "channel": None}
    assert result["daemon"]["running_version"] is None
    assert result["daemon"]["status_observed_at"] is None
    current[0] = "0.9.50"
    refreshed = _until(
        lambda: client.get("/api/workspace-version", headers={"Authorization": f"Bearer {token}"}),
        lambda reply: reply.json()["installed"]["version"] == "0.9.50",
    )
    assert refreshed.json()["web"]["observed_since"] == result["web"]["observed_since"]
    assert refreshed.json()["web"]["running_since"] == result["web"]["running_since"]

    def unavailable():
        raise psutil.AccessDenied

    monkeypatch.setattr(psutil, "Process", unavailable)
    unavailable_response = client.get("/api/workspace-version", headers={"Authorization": f"Bearer {token}"})
    assert unavailable_response.status_code == 200
    assert unavailable_response.json()["web"]["running_since"] is None
    assert unavailable_response.json()["web"]["observed_since"] == result["web"]["observed_since"]


def test_public_version_answers_without_a_token_and_keeps_the_handshake_private(make_kernel, monkeypatch):
    monkeypatch.setattr(subject, "_daemon", lambda _kernel, _now: subject.WorkspaceDaemonVersion(loaded=True))
    monkeypatch.setattr(
        subject,
        "_installed",
        lambda _kernel: subject.WorkspaceInstalledVersion(version="0.9.99rc7", source="local", channel="edge"),
    )
    token = "t" * 43
    app = web.build(make_kernel(builtins=True), port=8000, token=token, static=None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    response = client.get(web.PUBLIC_VERSION_ROUTE)
    assert response.status_code == 200
    # The exact release with its pre-release suffix and the channel; no source, daemon or machine facts.
    assert response.json() == {"version": __version__, "installed": "0.9.99rc7", "channel": "edge"}
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/workspace-version").status_code == 401
    assert client.get(web.PUBLIC_VERSION_ROUTE, headers={"Host": "evil.example:8000"}).status_code == 403


def test_public_version_follows_an_update_within_the_refresh_window(make_kernel, monkeypatch):
    """A Mac that installs a new release says so on the next read, not only once the web server restarts."""
    now = [0.0]
    checks = []

    def installed(_kernel):
        checks.append(now[0])
        if now[0] >= 20:
            raise OSError
        version = "0.9.98" if now[0] == 0 else "0.9.99rc7"
        return subject.WorkspaceInstalledVersion(version=version, channel="edge")

    class TimedFacts(subject.SlowWorkspaceFacts):
        def __init__(self, kernel):
            super().__init__(kernel, clock=lambda: now[0])

    monkeypatch.setattr(route, "SlowWorkspaceFacts", TimedFacts)
    monkeypatch.setattr(subject, "_installed", installed)
    daemon_checks = []
    monkeypatch.setattr(subject, "_daemon", lambda *_: daemon_checks.append(True))
    app = web.build(make_kernel(builtins=True), port=8000, token="t" * 43, static=None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.get(web.PUBLIC_VERSION_ROUTE).json()["installed"] == "0.9.98"
    now[0] = 9
    assert client.get(web.PUBLIC_VERSION_ROUTE).json()["installed"] == "0.9.98"
    now[0] = 10
    refreshed = client.get(web.PUBLIC_VERSION_ROUTE)
    assert refreshed.json() == {"version": __version__, "installed": "0.9.99rc7", "channel": "edge"}
    now[0] = 20
    assert client.get(web.PUBLIC_VERSION_ROUTE).json() == {"version": __version__, "installed": None, "channel": None}
    assert client.get(web.PUBLIC_VERSION_ROUTE).json()["installed"] is None
    assert checks == [0, 10, 20]
    assert not daemon_checks


def test_concurrent_public_read_cannot_relabel_an_expired_installation(monkeypatch):
    facts = subject.SlowWorkspaceFacts.for_public(object())
    now = [0.0]
    monkeypatch.setattr(facts, "_clock", lambda: now[0])
    concurrent = []

    def installed(_kernel):
        if not now[0]:
            return subject.WorkspaceInstalledVersion(version="0.9.99rc7", channel="edge")
        # A second reader enters after the old receipt expires but before its replacement is available.
        concurrent.append(facts.read()[0])
        return subject.WorkspaceInstalledVersion(version="0.9.99rc8", channel="edge")

    monkeypatch.setattr(subject, "_installed", installed)
    assert facts.read()[0].version == "0.9.99rc7"
    now[0] = 10
    assert facts.read()[0].version == "0.9.99rc8"
    assert concurrent == [subject.WorkspaceInstalledVersion()]


def test_public_version_leaves_an_unknown_installation_unknown(make_kernel, monkeypatch):
    monkeypatch.setattr(subject, "_installed", lambda _kernel: subject.WorkspaceInstalledVersion())
    monkeypatch.setattr(subject, "_daemon", lambda _kernel, _now: subject.WorkspaceDaemonVersion())
    app = web.build(make_kernel(builtins=True), port=8000, token="t" * 43, static=None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.get(web.PUBLIC_VERSION_ROUTE).json() == {"version": __version__, "installed": None, "channel": None}


@pytest.mark.parametrize(
    "server",
    [
        None,
        (),
        ("192.0.2.1",),
        "192.0.2.1",
        (123, 8000),
        ("192.0.2.1", None),
        ("192.0.2.1", True),
        ("192.0.2.1", 0),
        ("backend.example", 8000),
        (str(IPv4Address(0)), 8000),
        ("::", 8000),
        ("192.168.001.1", 8000),
        ("[::1]", 8000),
        ("fe80::1%en0", 8000),
        (" 192.0.2.1", 8000),
    ],
)
def test_backend_ip_rejects_missing_wildcard_or_nonliteral_addresses(server):
    assert _backend_ip(server) is None


@pytest.mark.parametrize(
    ("server", "expected"),
    [
        (("192.0.2.10", 8000), "192.0.2.10"),
        (("2001:db8:0:0::1", 8000), "2001:db8::1"),
        (None, None),
        ((str(IPv4Address(0)), 8000), None),
    ],
)
def test_authenticated_route_reports_local_backend_not_proxy_or_forwarded_headers(
    make_kernel, monkeypatch, server, expected
):
    monkeypatch.setattr(subject, "_installed", lambda _kernel: subject.WorkspaceInstalledVersion())
    monkeypatch.setattr(subject, "_daemon", lambda _kernel, _now: subject.WorkspaceDaemonVersion())
    token = "t" * 43
    app = web.build(make_kernel(builtins=True), port=8000, token=token, static=None)

    async def behind_proxy(scope, receive, send):
        scope = dict(scope)
        scope["client"] = ("198.51.100.25", 45678)
        if server is None:
            scope.pop("server", None)
        else:
            scope["server"] = server
        await app(scope, receive, send)

    client = TestClient(behind_proxy, base_url="http://127.0.0.1:8000")
    headers = {
        "Forwarded": "for=203.0.113.10;host=203.0.113.11",
        "X-Forwarded-For": "203.0.113.12",
        "X-Forwarded-Host": "203.0.113.13",
        "X-Real-IP": "203.0.113.14",
    }
    assert client.get("/api/workspace-version", headers=headers).status_code == 401
    response = client.get("/api/workspace-version", headers={**headers, "Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["web"]["backend_ip"] == expected


def test_old_web_version_payload_keeps_backend_ip_unknown():
    old_payload = {"version": "0.9.57", "observed_since": datetime.now(UTC).isoformat()}
    assert subject.WorkspaceWebVersion.model_validate(old_payload).backend_ip is None


@pytest.mark.parametrize(
    ("kind", "ref", "expected"),
    [
        ("index", None, "pypi"),
        ("release", "v0.9.58", "release"),
        (
            "url",
            "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/edge-v0.9.59/x.whl",
            "edge",
        ),
        ("url", "https://example.test/private/heinzel.whl", "url"),
        ("ref", "main", "git"),
        ("commit", "a" * 40, "git"),
        ("default", None, "git"),
        ("local", "/Users/someone/Code/heinzel", "local"),
    ],
)
def test_installed_source_is_the_receipt_kind_without_private_refs(kind, ref, expected):
    from heinzel.kernel import CorePin

    class Installation:
        is_tool = True

        def polled_core_version(self):
            return self.installed_core_version()

        def installed_core_version(self):
            return "0.9.58"

        def core_pin(self):
            return CorePin(kind=kind, requirement="heinzel", ref=ref)

    settings = SimpleNamespace(update_channel="stable")
    kernel = SimpleNamespace(resolve=lambda _type: Installation(), settings=settings)
    result = subject._installed(kernel)
    assert result.version == "0.9.58"
    assert result.source == expected
    assert result.channel == "stable"
    assert ref is None or ref not in result.model_dump_json()


def test_unreadable_receipt_or_settings_leave_source_and_channel_unknown():
    class Installation:
        is_tool = True

        def polled_core_version(self):
            return self.installed_core_version()

        def installed_core_version(self):
            return "0.9.58"

        def core_pin(self):
            message = "receipt changed"
            raise HeinzelError(message)

    result = subject._installed(SimpleNamespace(resolve=lambda _type: Installation()))
    assert (result.version, result.source, result.channel) == ("0.9.58", None, None)


def _until(read, done, *, seconds=30.0):
    deadline = time.monotonic() + seconds
    while True:
        value = read()
        if done(value) or time.monotonic() >= deadline:
            return value
        time.sleep(scaled(0.02))


def test_slow_daemon_status_never_holds_the_version_request(make_kernel, monkeypatch):
    """A 0.9.57 host spent seconds in launchctl inside the request; the iPhone gave up after 5 s (jg2t5)."""
    release = threading.Event()
    calls = []

    def slow_daemon(_kernel, now):
        calls.append(now)
        release.wait(scaled(30))
        return subject.WorkspaceDaemonVersion(loaded=True, status_observed_at=now)

    monkeypatch.setattr(subject, "_installed", lambda _kernel: subject.WorkspaceInstalledVersion(version="0.9.57"))
    monkeypatch.setattr(subject, "_daemon", slow_daemon)
    token = "t" * 43
    app = web.build(make_kernel(builtins=True), port=8000, token=token, static=None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        started = time.monotonic()
        first = client.get("/api/workspace-version", headers=headers)
        first_seconds = time.monotonic() - started
        assert first.status_code == 200
        # The daemon check stays blocked for scaled(30) s, so any answer well before that never waited for it.
        assert not release.is_set()
        assert first_seconds < scaled(15), f"the first answer took {first_seconds:.1f} s"
        assert first.json()["web"]["version"] == __version__
        assert first.json()["daemon"]["loaded"] is None
        assert first.json()["installed"]["version"] is None

        started = time.monotonic()
        second = client.get("/api/workspace-version", headers=headers)
        assert time.monotonic() - started < scaled(15)
        assert not release.is_set()
        assert second.json()["web"]["version"] == __version__
        assert len(calls) == 1, "a refresh already running is never started twice"
    finally:
        release.set()
    filled = _until(
        lambda: client.get("/api/workspace-version", headers=headers),
        lambda reply: reply.json()["daemon"]["loaded"] is True,
    )
    assert filled.json()["installed"]["version"] == "0.9.57"
    assert len(calls) == 1, "a fresh result is served without checking again"


def test_slow_facts_keep_the_last_result_when_a_refresh_fails():
    clock = [0.0]
    answers = [subject.WorkspaceInstalledVersion(version="0.9.57")]

    def installed(_kernel):
        if not answers:
            message = "receipt unreadable"
            raise RuntimeError(message)
        return answers.pop()

    facts = subject.SlowWorkspaceFacts(object(), ttl=10, first_wait=5, clock=lambda: clock[0])
    original = subject._installed, subject._daemon
    subject._installed = installed
    subject._daemon = lambda _kernel, _now: subject.WorkspaceDaemonVersion()
    try:
        assert facts.read()[0].version == "0.9.57"
        clock[0] = 11
        assert facts.read()[0].version == "0.9.57"
        assert _until(lambda: facts._refresh, lambda pending: pending is None) is None
        assert facts.read()[0].version == "0.9.57"
    finally:
        subject._installed, subject._daemon = original


@pytest.fixture
def fresh_machine():
    subject._fixed_machine.cache_clear()
    yield
    subject._fixed_machine.cache_clear()


@pytest.mark.usefixtures("fresh_machine")
def test_machine_facts_name_the_computer_without_any_subprocess(monkeypatch, tmp_path):
    def refuse(*_args, **_kwargs):
        pytest.fail("Machine facts must not start a process")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "tools" / "heinzel"))
    (tmp_path / "tools" / "heinzel").mkdir(parents=True)
    machine = subject._machine()
    assert machine.install_dir == "~/tools/heinzel"
    assert machine.os_name
    assert machine.architecture
    assert machine.cpu_cores
    assert machine.memory_total
    assert machine.memory_available
    assert machine.disk_total
    assert machine.disk_free
    assert str(tmp_path) not in machine.model_dump_json()


@pytest.mark.parametrize(("path", "shown"), [("/h/ada", "~"), ("/h/ada/x", "~/x"), ("/h/adalbert/x", "/h/adalbert/x")])
def test_only_the_home_folder_itself_is_shortened(monkeypatch, path, shown):
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: Path("/h/ada")))
    assert subject._home_shortened(path) == shown


def test_linux_is_named_by_its_pretty_name_and_kernel(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "freedesktop_os_release", lambda: {"PRETTY_NAME": "Ubuntu 24.04 LTS"})
    monkeypatch.setattr(platform, "release", lambda: "6.8.0")
    assert subject._system() == ("Ubuntu 24.04 LTS", None, "6.8.0")


def test_a_fact_the_system_cannot_give_is_unknown(monkeypatch):
    def unavailable():
        raise OSError

    monkeypatch.setattr(psutil, "virtual_memory", unavailable)
    monkeypatch.setattr(os, "getloadavg", unavailable)
    machine = subject._machine()
    assert (machine.memory_total, machine.memory_available, machine.load_1m) == (None, None, None)
    assert machine.disk_total
