"""Web update facts describe the running profile and frontend without checking the network or changing a pin."""

import hashlib
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from heinzel import HeinzelError, Settings, __version__
from heinzel.heads import web
from heinzel.heads._desktop_lifecycle import REOPEN_BEHIND
from heinzel.heads.web import _attention, _meeting_hold, _updates
from heinzel.kernel import CorePin, Installation, Kernel, ReleaseCache
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failed
from heinzel.services.core._attention_models import AttentionRead
from heinzel.services.core._desktop_update_settled import settle_desktop_update
from heinzel.testing import scaled

pytestmark = [pytest.mark.integration, pytest.mark.real_system]
TOKEN = "t" * 43
ANSWERED = datetime(2026, 1, 2, 12, tzinfo=UTC)
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Receipt(Installation):
    def __init__(self, pin, prefix):
        self.pin = pin
        self.prefix = prefix

    def core_pin(self):
        return self.pin

    def polled_core_version(self):
        return self.installed_core_version()

    def installed_core_version(self):
        msg = "This fixture has no installed core metadata."
        raise HeinzelError(msg)


@pytest.fixture(autouse=True)
def no_desktop_app(monkeypatch):
    """No case reads this machine's /Applications: the desktop app is what a case sets."""
    monkeypatch.setattr(_updates, "desktop_app_here", lambda: None)


REPORT_END = _updates._report_end


@pytest.fixture(autouse=True)
def nobody_waits_for_a_fake_installer(monkeypatch):
    monkeypatch.setattr(_updates, "_report_end", lambda _process: None)
    monkeypatch.setattr(_updates, "may_replace_app", lambda _app: True)  # never this machine's own /Applications


def client(make_kernel, tmp_path, **options):
    kind, ref = options.get("kind", "release"), options.get("ref", "v0.1.0")
    checking, restart, unsafe = options.get("checking", True), options.get("restart", True), options.get("unsafe")
    static = tmp_path / "static"
    static.mkdir(exist_ok=True)
    (static / "assets").mkdir(exist_ok=True)
    (static / "index.html").write_text(
        '<script type="module" src="/assets/app-a.js"></script>'
        "<script>window.splashReady = true;</script>"
        '<link rel="stylesheet" href="/assets/app-a.css">'
    )
    (static / "assets" / "app-a.js").write_text("export const ready = true;")
    (static / "assets" / "app-a.css").write_text("body { color: black; }")
    if unsafe == "remote":
        (static / "index.html").write_text('<script src="https://example.test/app.js"></script>')
    elif unsafe in {"missing", "symlink"}:
        (static / "assets" / "app-a.js").unlink()
        if unsafe == "symlink":
            outside = tmp_path / "outside.js"
            outside.write_text("not an installed asset")
            (static / "assets" / "app-a.js").symlink_to(outside)
    settings = Settings(
        cache_dir=tmp_path / "cache",
        update_check=checking,
        auto_update=options.get("automatic", False),
        update_channel=options.get("channel", "stable"),
    )
    kernel = make_kernel(builtins=True, settings_=settings)
    kernel.bind(
        Installation,
        options.get("installation")
        or Receipt(CorePin(kind, "heinzel", ref=ref) if kind else None, options.get("prefix", tmp_path)),
    )
    ReleaseCache(settings.cache_dir).remember("99.0.0", checked_at=ANSWERED)
    return TestClient(
        web.build(kernel, port=8000, token=TOKEN, static=static, restart=(lambda: None) if restart else None),
        base_url="http://127.0.0.1:8000",
    )


def test_update_facts_are_authenticated_cache_only_and_keep_source_intent(make_kernel, tmp_path):
    app = client(make_kernel, tmp_path)
    assert app.get("/api/update-status").status_code == 401
    response = app.get("/api/update-status", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "current": __version__,
        "latest": "99.0.0",
        "installed_at": None,
        "available": True,
        "supported": True,
        "checked_at": "2026-01-02T12:00:00Z",
        "last_ok_at": "2026-01-02T12:00:00Z",
        "check_failed": False,
        "check_error": None,
        "reason": None,
        "installed": None,
        "idle": True,
        "app_idle": True,
        "desktop": None,
    }


def test_a_failed_check_is_reported_and_keeps_the_last_answer(make_kernel, tmp_path):
    app = client(make_kernel, tmp_path)
    ReleaseCache(tmp_path / "cache").stamp(error="offline", checked_at=datetime(2026, 1, 3, 8, tzinfo=UTC))
    status = app.get("/api/update-status", headers=AUTH).json()
    assert status["check_failed"]
    assert status["check_error"] == "offline"
    assert status["checked_at"] == "2026-01-03T08:00:00Z"
    assert status["last_ok_at"] == "2026-01-02T12:00:00Z"
    assert status["latest"] == "99.0.0"


@pytest.mark.parametrize(
    ("kind", "ref"), [(None, None), ("commit", "a" * 40), ("ref", "work"), ("local", "/example/hz")]
)
def test_deliberate_pins_and_development_installs_have_no_one_click_override(make_kernel, tmp_path, kind, ref):
    result = client(make_kernel, tmp_path, kind=kind, ref=ref).get("/api/update-status", headers=AUTH).json()
    assert result["available"]
    assert not result["supported"]
    assert result["reason"]
    assert "/example/hz" not in str(result)


def test_check_opt_out_hides_the_hint_and_non_restartable_server_is_honest(make_kernel, tmp_path):
    result = client(make_kernel, tmp_path, checking=False, restart=False).get("/api/update-status", headers=AUTH).json()
    assert result["latest"] is None
    assert result["checked_at"] is None
    assert result["last_ok_at"] is None
    assert not result["check_failed"]
    assert not result["available"]
    assert not result["supported"]


def test_frontend_descriptor_hashes_only_installed_assets_and_entrypoints(make_kernel, tmp_path):
    app = client(make_kernel, tmp_path)
    assert app.get("/api/frontend").status_code == 401
    response = app.get("/api/frontend", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    result = response.json()
    assert result["entrypoints"] == ["/assets/app-a.css", "/assets/app-a.js"]
    assert result["files"] == {
        "/assets/app-a.css": hashlib.sha256(b"body { color: black; }").hexdigest(),
        "/assets/app-a.js": hashlib.sha256(b"export const ready = true;").hexdigest(),
    }
    assert len(result["identity"]) == 64
    assert result["version"] == __version__


@pytest.mark.parametrize("unsafe", ["remote", "missing", "symlink"])
def test_unsafe_or_missing_frontend_cannot_enable_one_click(make_kernel, tmp_path, unsafe):
    app = client(make_kernel, tmp_path, unsafe=unsafe)
    assert app.get("/api/frontend", headers=AUTH).status_code == 409
    status = app.get("/api/update-status", headers=AUTH).json()
    assert not status["supported"]
    assert "Frontend assets are incomplete" in status["reason"]
    assert "uv tool upgrade heinzel" in status["reason"]


def test_installation_date_uses_uv_core_marker_not_release_or_receipt(make_kernel, tmp_path, monkeypatch):
    import os
    from importlib.metadata import PackagePath

    prefix = tmp_path / "tool"
    prefix.mkdir()
    (prefix / "uv-receipt.toml").write_text("receipt")
    marker = prefix / f"heinzel-{__version__}.dist-info" / "INSTALLER"
    marker.parent.mkdir()
    marker.write_text("uv\n")
    timestamp = datetime(2026, 1, 2, 12, tzinfo=UTC).timestamp()
    os.utime(marker, (timestamp, timestamp))

    class Distribution:
        version = __version__

        def __init__(self):
            self.files = [PackagePath(marker.relative_to(prefix).as_posix())]

        def locate_file(self, path):
            return prefix / path

    dist = Distribution()
    dist.files[0].dist = dist
    monkeypatch.setattr(_updates.metadata, "distribution", lambda _: dist)
    monkeypatch.setattr(_updates, "_now", lambda: datetime(2026, 1, 3, tzinfo=UTC))
    app = client(make_kernel, tmp_path, prefix=prefix)
    assert app.get("/api/update-status", headers=AUTH).json()["installed_at"] == "2026-01-02T12:00:00Z"
    installation = Receipt(CorePin("release", "heinzel", ref="v0.1.0"), prefix)
    dist.version = "999.0.0"
    assert _updates._installed_at(installation) is None
    dist.version = __version__
    outside = tmp_path / "outside" / f"heinzel-{__version__}.dist-info" / "INSTALLER"
    outside.parent.mkdir(parents=True)
    outside.write_text("uv\n")
    dist.files = [PackagePath(f"../outside/{outside.parent.name}/INSTALLER")]
    dist.files[0].dist = dist
    assert _updates._installed_at(installation) is None
    dist.files = [PackagePath(marker.relative_to(prefix).as_posix())]
    dist.files[0].dist = dist
    os.utime(marker, (timestamp + 172800, timestamp + 172800))
    assert _updates._installed_at(installation) is None
    marker.write_text("pip\n")
    os.utime(marker, (timestamp, timestamp))
    assert _updates._installed_at(installation) is None
    marker.unlink()
    assert _updates._installed_at(installation) is None


def test_update_status_follows_a_saved_setting_without_a_restart(make_kernel, tmp_path, monkeypatch):
    """update_check and update_channel are saved live in Settings: the running server reads them again."""
    from heinzel import Config
    from heinzel.kernel import ConfigFile

    monkeypatch.delenv("HZ_UPDATE_CHECK")  # the test isolation turns it off; the file is what is tested
    path = tmp_path / "hz.toml"
    path.write_text("[hz]\nupdate_check = true\n")
    settings = Settings(cache_dir=tmp_path / "cache")
    kernel = make_kernel(builtins=True, settings_=settings, config=Config._read((ConfigFile("user", path),)))
    kernel.bind(Installation, Receipt(CorePin("release", "heinzel", ref="v0.1.0"), tmp_path))
    ReleaseCache(settings.cache_dir).remember("99.0.0", checked_at=ANSWERED)
    app = TestClient(
        web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: None),
        base_url="http://127.0.0.1:8000",
    )
    assert app.get("/api/update-status", headers=AUTH).json()["latest"] == "99.0.0"
    path.write_text("[hz]\nupdate_check = false\n")
    off = app.get("/api/update-status", headers=AUTH).json()
    assert (off["latest"], off["available"], off["checked_at"]) == (None, False, None)
    path.write_text("[hz]\nupdate_check = true\n")
    assert app.get("/api/update-status", headers=AUTH).json()["latest"] == "99.0.0"


class Upgraded(Receipt):
    """A uv tool whose installed core metadata answers `installed` (or raises it) without starting any code."""

    def __init__(self, prefix, installed):
        super().__init__(CorePin("release", "heinzel", ref="v0.1.0"), prefix)
        self.installed = installed

    @property
    def is_tool(self):
        return True

    def polled_core_version(self):
        return self.installed_core_version()

    def installed_core_version(self):
        if isinstance(self.installed, Exception):
            raise self.installed
        return self.installed


def _installed(make_kernel, tmp_path, installed, *, restart=True):
    app = client(make_kernel, tmp_path, restart=restart, installation=Upgraded(tmp_path, installed))
    return app.get("/api/update-status", headers=AUTH).json()["installed"]


@pytest.mark.parametrize(
    ("installed", "expected"),
    [
        ("999.0.0", "999.0.0"),
        (__version__, None),
        (HeinzelError("The installed tool changed during version inspection"), None),
        ("not a version", None),
    ],
)
def test_a_newer_installed_core_is_reported_only_when_verified(make_kernel, tmp_path, installed, expected):
    assert _installed(make_kernel, tmp_path, installed) == expected


def test_a_server_that_cannot_restart_reports_no_installed_core(make_kernel, tmp_path):
    assert _installed(make_kernel, tmp_path, "999.0.0", restart=False) is None


def test_the_status_says_when_server_work_holds_an_automatic_restart(make_kernel, tmp_path):
    app = client(make_kernel, tmp_path, installation=Upgraded(tmp_path, "999.0.0"))
    activity = app.app.state.auto_update._activity
    activity.enter("POST /api/chat")
    try:
        held = app.get("/api/update-status", headers=AUTH).json()
    finally:
        activity.leave("POST /api/chat")
    assert (held["installed"], held["idle"]) == ("999.0.0", False)
    assert app.get("/api/update-status", headers=AUTH).json()["idle"] is True


def test_a_meeting_countdown_holds_the_restart_a_window_asks_for_by_itself(make_kernel, tmp_path, monkeypatch):
    """An idle server that runs an older hz than is installed is restarted by the open window (`autoLoad.ts`)."""
    on_screen = [True]
    monkeypatch.setattr(web, "meeting_hold", lambda _kernel: lambda _wait: on_screen[0])
    app = client(make_kernel, tmp_path, installation=Upgraded(tmp_path, "999.0.0"))
    held = app.get("/api/update-status", headers=AUTH).json()
    assert (held["installed"], held["idle"]) == ("999.0.0", False)
    on_screen[0] = False
    assert app.get("/api/update-status", headers=AUTH).json()["idle"] is True


@pytest.mark.parametrize("step", ["applying", "restarting_to"])
def test_an_automatic_update_in_progress_holds_an_automatic_restart(make_kernel, tmp_path, step):
    app = client(make_kernel, tmp_path, installation=Upgraded(tmp_path, "999.0.0"))
    plan = app.app.state.auto_update.plan
    setattr(plan, step, True if step == "applying" else "999.0.0")
    held = app.get("/api/update-status", headers=AUTH).json()
    assert (held["installed"], held["idle"]) == ("999.0.0", False)
    setattr(plan, step, False if step == "applying" else None)
    assert app.get("/api/update-status", headers=AUTH).json()["idle"] is True


def _app_here(monkeypatch, version, variant="electron"):
    found = DesktopApp(path="/Applications/Heinzelmaennchen.app", variant=variant, bundle_id=None, version=version)
    monkeypatch.setattr(_updates, "desktop_app_here", lambda: found)


def test_beside_a_build_of_dev_the_page_starts_no_app_update(make_kernel, tmp_path, monkeypatch):
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_updates, "__version__", "0.9.100.dev31")
    monkeypatch.setattr(_updates, "_start_desktop_update", lambda: pytest.fail("a build has no app"))
    app = client(make_kernel, tmp_path)
    assert app.get("/api/update-status", headers=AUTH).json()["desktop"]["behind"] is False
    response = app.post("/api/update-status/desktop?automatic=true", headers=AUTH)
    assert response.status_code == 409
    assert "The Mac app stays at 0.0.1; Dev builds have none." in response.text


@pytest.mark.parametrize(
    ("version", "behind"), [("0.0.1", True), (__version__, False), ("999.0.0", False), ("not-a-version", False)]
)
def test_the_status_says_when_the_desktop_app_is_older_than_this_server(
    make_kernel, tmp_path, monkeypatch, version, behind
):
    _app_here(monkeypatch, version)
    desktop = client(make_kernel, tmp_path).get("/api/update-status", headers=AUTH).json()["desktop"]
    unfailed = {"held": False, "failures": 0, "waits_for": None, "next_try_at": None, "may_restart": False}
    assert desktop == {"version": version, "variant": "electron", "behind": behind} | unfailed


def test_update_desktop_app_starts_the_restart_install_in_its_own_session(make_kernel, tmp_path, monkeypatch):
    _app_here(monkeypatch, "0.0.1", "native")
    started = []
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **kwargs: started.append((command, kwargs)))
    app = client(make_kernel, tmp_path)
    assert app.post("/api/update-status/desktop").status_code == 401
    response = app.post("/api/update-status/desktop", headers=AUTH)
    assert response.status_code == 202
    assert response.json() == {"started": True, "command": "hz app install --restart"}
    [(command, kwargs)] = started
    assert command[-4:] == ["heinzel", "app", "install", "--restart"]
    assert kwargs["detached"] is True  # it outlives the app it quits and the server that app may stop


def test_automatic_desktop_restart_checks_enabled_local_policy_and_coalesces_requests(
    make_kernel, tmp_path, monkeypatch
):
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    started = []
    process = SimpleNamespace(poll=lambda: None)

    def spawn(*args, **kwargs):
        started.append((args, kwargs))
        return process

    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", spawn)
    route = "/api/update-status/desktop?automatic=true"
    disabled = client(make_kernel, tmp_path)
    assert disabled.post(route, headers=AUTH).status_code == 409
    enabled = client(make_kernel, tmp_path, automatic=True)
    remote = enabled.post(f"http://remote.example{route}", headers=AUTH)
    assert remote.status_code >= 400
    assert not started
    assert enabled.post(route, headers=AUTH).status_code == 202
    assert enabled.post(route, headers=AUTH).status_code == 202
    assert len(started) == 1


@pytest.mark.parametrize(("channel", "status"), [("stable", 202), ("dev", 202), ("main", 409)])
def test_automatic_desktop_restart_follows_the_channels_automatic_updates_follow(
    make_kernel, tmp_path, monkeypatch, channel, status
):
    """The open app's countdown ends here: on Dev hz moved to rc18 and the app stayed on rc16 (bead bc8p1)."""
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    started = []
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **_kwargs: started.append(command))
    app = client(make_kernel, tmp_path, automatic=True, channel=channel)
    assert app.post("/api/update-status/desktop?automatic=true", headers=AUTH).status_code == status
    assert len(started) == (status == 202)


def test_a_meeting_countdown_holds_the_apps_restart_until_it_is_answered(make_kernel, tmp_path, monkeypatch):
    """The countdown, its pop-up and its Join button belong to the app that would quit."""
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    started, on_screen = [], [True]
    monkeypatch.setattr(web, "meeting_hold", lambda _kernel: lambda _wait: on_screen[0])
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **_kwargs: started.append(command))
    app = client(make_kernel, tmp_path, automatic=True, channel="dev")
    route = "/api/update-status/desktop"

    status = app.get("/api/update-status", headers=AUTH).json()
    assert (status["idle"], status["app_idle"]) == (True, False)
    refused = app.post(f"{route}?automatic=true", headers=AUTH)
    assert refused.status_code == 409
    assert "meeting" in refused.text
    assert not started

    on_screen[0] = False
    assert app.get("/api/update-status", headers=AUTH).json()["app_idle"] is True
    assert app.post(f"{route}?automatic=true", headers=AUTH).status_code == 202
    on_screen[0] = True
    assert app.post(route, headers=AUTH).status_code == 202  # a person who asks for it always gets it


def test_the_countdown_the_app_shows_is_the_one_that_holds_it(make_kernel, monkeypatch):
    """Read through the kernel's own operation, and never while the countdown is switched off."""
    kernel = make_kernel(builtins=True)
    asked = []
    operation = _attention._operation(kernel, "attention")
    assert operation is not None
    monkeypatch.setattr(type(kernel), "invoke", lambda _self, op, **_: asked.append(op.name) or AttentionRead())
    monkeypatch.setattr(_attention, "_enabled", lambda: False)
    assert not _meeting_hold.meeting_hold(kernel)(scaled(5))
    assert asked == []
    monkeypatch.setattr(_attention, "_enabled", lambda: True)
    assert not _meeting_hold.meeting_hold(kernel)(scaled(5))
    assert asked == ["attention"]


def test_the_app_hears_whether_it_may_restart_itself(make_kernel, tmp_path, monkeypatch):
    """It asks by itself while its window shows another computer, and no page of this Mac is there to know."""
    _app_here(monkeypatch, "0.0.1", "native")
    on_screen, off, busy, waits = [False], [None], [False], [None]
    monkeypatch.setattr(web, "meeting_hold", lambda _kernel: lambda _wait: on_screen[0])
    monkeypatch.setattr(web.AutoUpdater, "reason", lambda _self: off[0])
    monkeypatch.setattr(web.AutoUpdater, "app_waits", lambda _self: waits[0])
    monkeypatch.setattr(web.AutoUpdater, "serving", lambda _self: busy[0])
    app = client(make_kernel, tmp_path, automatic=True)

    def may(word="free"):
        return app.get(f"/api/update-status?app={word}", headers=AUTH).json()["desktop"]["may_restart"]

    assert may()
    not_here = ("Its replacement is still downloaded.", None)
    for held, value in ((on_screen, True), (off, "Automatic updates are off."), (busy, True), (waits, not_here)):
        before, held[0] = held[0], value
        assert not may()
        held[0] = before
        assert may()
    _app_here(monkeypatch, __version__, "native")
    assert not may()  # it is as new as hz
    _app_here(monkeypatch, "0.0.1", "native")
    assert may()
    assert not may("cancelled")
    assert not may()  # said once in this Mac's page: it holds when the window shows another computer
    assert app.get("/api/update-status?app=whatever", headers=AUTH).status_code == 422


@pytest.mark.parametrize("background", [True, False])
def test_an_app_nobody_saw_opens_again_without_coming_to_the_front(make_kernel, tmp_path, monkeypatch, background):
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    started = []
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda _command, **kwargs: started.append(kwargs["env"]))
    app = client(make_kernel, tmp_path, automatic=True)
    asked = "/api/update-status/desktop?automatic=true" + ("&background=true" if background else "")
    assert app.post(asked, headers=AUTH).status_code == 202
    assert [env.get(REOPEN_BEHIND) for env in started] == ["1" if background else None]


def test_a_daemon_job_every_minute_never_holds_off_the_apps_own_restart(make_kernel, tmp_path, monkeypatch):
    """22 Dec: a job ran in every minute. The app's restart leaves the daemon alone: only the server's work counts."""
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    monkeypatch.setattr(web.AutoUpdater, "waiting_for", lambda _self: ["a daemon job"])
    started = []
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **_kwargs: started.append(command))
    app = client(make_kernel, tmp_path, automatic=True, channel="dev")
    status = app.get("/api/update-status", headers=AUTH).json()
    assert (status["idle"], status["app_idle"]) == (False, True)
    monkeypatch.setattr(web.AutoUpdater, "serving", lambda _self: True)
    assert app.get("/api/update-status", headers=AUTH).json()["app_idle"] is False
    assert app.post("/api/update-status/desktop?automatic=true", headers=AUTH).status_code == 409
    monkeypatch.setattr(web.AutoUpdater, "serving", lambda _self: False)
    assert app.post("/api/update-status/desktop?automatic=true", headers=AUTH).status_code == 202
    assert len(started) == 1


def test_a_failed_app_update_is_tried_again_after_hours_and_then_once_a_day(make_kernel, tmp_path, monkeypatch):
    """22 Dec 10:10: the app restarted and was the old one. Without a limit it would have done so again and again.

    It is not given up either: three tries that only took too long on a busy Mac left the app behind for good.
    """
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    clock = SimpleNamespace(now=1_000_000.0)
    monkeypatch.setattr(_updates.time, "time", lambda: clock.now)
    started = []
    # Each installer dies at once and says nothing.
    process = SimpleNamespace(poll=lambda: -9)
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **_kwargs: started.append(command) or process)
    app = client(make_kernel, tmp_path, automatic=True, channel="dev")
    route = "/api/update-status/desktop?automatic=true"

    def desktop():
        found = app.get("/api/update-status", headers=AUTH).json()["desktop"]
        return found["held"], found["failures"]

    assert desktop() == (False, 0)
    for attempt, hours in ((1, 1), (2, 6), (3, 24), (4, 24), (5, 24)):
        assert app.post(route, headers=AUTH).status_code == 202
        assert desktop() == (True, attempt)
        clock.now += hours * 3600 - 1
        assert app.post(route, headers=AUTH).status_code == 409
        clock.now += 1
        assert desktop() == (False, attempt)
    assert app.post(route, headers=AUTH).status_code == 202
    assert desktop() == (True, 6)
    assert len(started) == 6
    assert app.post("/api/update-status/desktop", headers=AUTH).status_code == 202  # a person always can


def test_failed_downloads_never_end_the_automatic_updates(make_kernel, tmp_path, monkeypatch):
    """No restart happened, so nothing is used up: a Mac that is offline for weeks still follows."""
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    clock = SimpleNamespace(now=1_000_000.0)
    monkeypatch.setattr(_updates.time, "time", lambda: clock.now)
    process = SimpleNamespace(poll=lambda: 1)

    def offline(_command, **_kwargs):
        desktop_update_failed(Path.home(), __version__, "GitHub did not answer.", clock.now, touched=False)
        return process

    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", offline)
    app = client(make_kernel, tmp_path, automatic=True)
    route = "/api/update-status/desktop?automatic=true"
    for attempt in range(1, 121):  # 30 days
        assert app.post(route, headers=AUTH).status_code == 202
        desktop = app.get("/api/update-status", headers=AUTH).json()["desktop"]
        assert (desktop["held"], desktop["failures"]) == (True, attempt)  # a new number: the page counts down again
        assert app.post(route, headers=AUTH).status_code == 409
        clock.now += 6 * 3600


def test_an_app_this_account_may_not_replace_is_never_restarted_on_its_own(make_kernel, tmp_path, monkeypatch):
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    monkeypatch.setattr(_updates, "may_replace_app", lambda _app: False)
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda *_args, **_kwargs: pytest.fail("restarted"))
    app = client(make_kernel, tmp_path, automatic=True)
    assert app.get("/api/update-status", headers=AUTH).json()["desktop"]["held"] is True
    assert app.post("/api/update-status/desktop?automatic=true", headers=AUTH).status_code == 409


@pytest.mark.parametrize("macos", [None, "15.0"], ids=["it did not start", "macOS is too old"])
def test_an_app_that_cannot_run_here_is_never_restarted_on_its_own(make_kernel, tmp_path, monkeypatch, macos):
    """The page offers the button only where it can help; the page of an older hz still asks, and hears why not."""
    _app_here(monkeypatch, "0.0.1", "native")
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_updates.platform, "mac_ver", lambda: ("14.7.1", ("", "", ""), "arm64"))
    monkeypatch.setattr(Kernel, "fresh_settings", lambda self: self.settings)
    started = []
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **_kwargs: started.append(command))
    app = client(make_kernel, tmp_path, automatic=True)
    settle_desktop_update(Path.home(), __version__, "Here is why.", macos=macos)
    desktop = app.get("/api/update-status", headers=AUTH).json()["desktop"]
    assert (desktop["behind"], desktop["held"], desktop["waits_for"]) == (macos is None, macos is None, "Here is why.")
    assert app.post("/api/update-status/desktop?automatic=true", headers=AUTH).status_code == 409
    assert started == []
    asked = app.post("/api/update-status/desktop", headers=AUTH)
    assert asked.status_code == (202 if macos is None else 409)
    assert len(started) == (macos is None)
    assert macos is None or "Here is why." in asked.text


@pytest.mark.parametrize(("code", "outcome"), [(0, "ok"), (1, "error")])
def test_the_updaters_log_says_how_the_detached_installer_ended(caplog, code, outcome):
    if code:
        desktop_update_failed(Path.home(), __version__, "The download stopped.", 1.0, touched=False)
    waited = threading.Event()
    with caplog.at_level("INFO", logger="heinzel.heads.web._auto_update"):
        REPORT_END(SimpleNamespace(wait=lambda: waited.set() or code))
        assert waited.wait(scaled(2))
        for thread in [t for t in threading.enumerate() if t.name == "hz-desktop-installer"]:
            thread.join(scaled(2))
    said = [vars(record) for record in caplog.records if record.getMessage() == "update.auto.desktop_installer"]
    assert len(said) == 1
    assert outcome in str(said[0])
    assert ("The download stopped." in str(said[0])) is bool(code)


@pytest.mark.parametrize("version", [__version__, None])
def test_update_desktop_app_refuses_without_an_out_of_date_app(make_kernel, tmp_path, monkeypatch, version):
    if version is not None:
        _app_here(monkeypatch, version)
    started = []
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_updates.SYSTEM_RUNNER, "spawn", lambda command, **kwargs: started.append(command))
    response = client(make_kernel, tmp_path).post("/api/update-status/desktop", headers=AUTH)
    assert response.status_code == 409
    assert started == []
