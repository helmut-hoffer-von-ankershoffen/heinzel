"""Automatic updates: the server's schedule, postpone, idle wait, apply and failure (ADR 0116)."""

import errno
import json
import logging
import random
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from packaging.version import Version

from heinzel import Settings
from heinzel.heads import web
from heinzel.heads.web import _auto_update as routes
from heinzel.heads.web._auto_update import Activity, AutoUpdater
from heinzel.heads.web._meeting_hold import MeetingHold
from heinzel.kernel import (
    CorePin,
    Installation,
    NotifierHeadRefresh,
    OperationLet,
    PluginNews,
    PluginRelease,
    PluginReleases,
    ReleaseCache,
    ReleaseFacts,
    ReleaseSource,
    discover,
)
from heinzel.modules.system.updater import _busy as busy_rules
from heinzel.modules.system.updater import _schedule as auto
from heinzel.modules.system.updater import _schedule_early, _schedule_policy, _schedule_release, _update_core
from heinzel.modules.system.updater import _schedule_plan as auto_plan
from heinzel.modules.system.updater._plugin_releases import UnreachedError
from heinzel.modules.system.updater._room import NoRoomError
from heinzel.modules.system.updater._schedule import Plan
from heinzel.modules.system.updater._schedule_plugins import ScheduledPlugins
from heinzel.services.install import _replaced_files, _start_check
from heinzel.services.install._receipt_pins import RELEASE_WHEEL_PREFIX
from heinzel.services.install._replaced_files import RestartingError
from heinzel.services.install._start_check import StillStartingError
from heinzel.testing import scaled
from tests._local_time import local

pytestmark = pytest.mark.unit
START = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)
TOKEN = "t" * 43
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# The first kernel built in a process imports every built-in module (about half a second warm, several seconds on a
# loaded runner with cold bytecode). Importing them while the file is collected keeps that out of the 5 s test limit.
discover(plugins=False)


# The plan alone -------------------------------------------------------------------------------------------------------


def pending(now=START):
    plan = Plan()
    auto.found(plan, "9.9.9", {"heinzel-example": "2.0.0"}, now)
    return plan


def test_news_opens_a_30_second_countdown_once_idle_and_applies_when_it_ends():
    plan = pending()
    assert plan.window_at == START
    assert auto.step(plan, START, busy=False) is False
    assert plan.apply_at == START + timedelta(seconds=30)
    assert auto.step(plan, START + timedelta(seconds=29), busy=False) is False
    assert auto.step(plan, START + timedelta(seconds=30), busy=False) is True


def test_no_countdown_starts_while_busy_and_work_during_one_cancels_it_until_idle():
    plan = pending()
    assert auto.step(plan, START, busy=True) is False
    assert plan.apply_at is None
    auto.step(plan, START + timedelta(seconds=5), busy=False)
    assert plan.apply_at == START + timedelta(seconds=35)
    assert auto.step(plan, START + timedelta(seconds=40), busy=True) is False  # a chat answer started: no update
    assert plan.apply_at is None
    assert auto.step(plan, START + timedelta(minutes=10), busy=True) is False
    auto.step(plan, START + timedelta(minutes=11), busy=False)  # idle again: a fresh countdown warns every window
    assert plan.apply_at == START + timedelta(minutes=11, seconds=30)


def test_postpone_moves_the_apply_time_an_hour_and_can_be_repeated():
    plan = pending()
    auto.step(plan, START, busy=False)
    due = plan.apply_at
    auto.postpone(plan, START + timedelta(seconds=10))
    assert plan.apply_at is None
    assert plan.postponements == 1
    assert plan.window_at == due + timedelta(hours=1) - timedelta(seconds=30)
    assert auto.step(plan, due + timedelta(minutes=59), busy=False) is False
    assert plan.apply_at is None
    auto.step(plan, plan.window_at, busy=False)  # the popup returns for the next window
    assert plan.apply_at == due + timedelta(hours=1)
    auto.postpone(plan, plan.window_at)
    assert plan.postponements == 2
    auto.step(plan, plan.window_at, busy=False)
    assert plan.apply_at == due + timedelta(hours=2)


def test_the_same_news_keeps_its_times_and_nothing_newer_clears_the_plan():
    plan = pending()
    auto.step(plan, START, busy=False)
    auto.postpone(plan, START)
    window = plan.window_at
    auto.found(plan, "9.9.9", {"heinzel-example": "2.0.0"}, START + timedelta(minutes=30))
    assert (plan.window_at, plan.postponements) == (window, 1)
    auto.found(plan, None, {}, START + timedelta(hours=2))
    assert not plan.pending
    assert (plan.window_at, plan.apply_at, plan.postponements) == (None, None, 0)
    assert auto.step(plan, START + timedelta(hours=3), busy=False) is False


def test_a_failure_waits_six_hours_before_the_next_countdown_and_says_so_once():
    plan = pending()
    auto.failed(plan, auto.failure_message("1.0.0"), START)
    assert "keeps running" in (plan.message or "")
    assert auto.step(plan, START + timedelta(hours=5, minutes=59), busy=False) is False
    assert plan.apply_at is None
    auto.step(plan, START + timedelta(hours=6), busy=False)
    assert plan.apply_at == START + timedelta(hours=6, seconds=30)


def test_news_after_a_failure_waits_for_the_retry_time():
    plan = Plan()
    auto.failed(plan, "no", START)
    auto.found(plan, "9.9.9", {}, START + timedelta(hours=1))
    assert plan.window_at == START + timedelta(hours=6)


def test_the_plan_survives_the_state_file_but_a_countdown_does_not():
    plan = pending()
    auto.step(plan, START, busy=False)
    auto.postpone(plan, START)
    auto.step(plan, plan.window_at, busy=False)
    loaded = Plan.from_json(json.loads(json.dumps(plan.to_json())), fresh=True)  # as a server starts
    assert (loaded.core, loaded.plugins, loaded.postponements) == ("9.9.9", {"heinzel-example": "2.0.0"}, 1)
    assert loaded.window_at == plan.window_at
    assert loaded.apply_at is None
    assert Plan.from_json(plan.to_json()).apply_at == plan.apply_at  # another server's countdown is kept
    assert Plan.from_json("garbage") == Plan()
    assert Plan.from_json({"postponements": -3, "window_at": "not a time"}) == Plan()


def test_opening_updates_does_not_restart_the_countdown_but_an_install_still_holds_it():
    path = "/api/stream/system/update"
    plan = pending()
    auto.step(plan, START, busy=False)
    due = plan.apply_at
    assert due is not None
    preview = routes.counts_as_work("POST", path, "preview=true")
    assert auto.step(plan, START + timedelta(seconds=5), busy=preview) is False
    assert plan.apply_at == due
    for query in ("", "preview=false", "preview=true&preview=false", "preview=true&yes=true"):
        assert routes.counts_as_work("POST", path, query)
    assert routes.counts_as_work("POST", "/api/stream/other/action", "preview=true")
    assert routes.counts_as_work("DELETE", path, "preview=true")
    assert auto.step(plan, due, busy=routes.counts_as_work("POST", path)) is False
    assert plan.apply_at is None


@pytest.mark.parametrize(
    ("method", "path", "changes"),
    [
        ("PUT", "/api/_web/device", [("POST", ""), ("DELETE", ""), ("DELETE", "whole=true"), ("PUT", "whole=true")]),
        ("POST", "/api/system/channel", [("POST", "to=dev"), ("POST", "to=dev&yes=true"), ("POST", "yes=true")]),
        ("POST", "/api/system/plugin/look", [("DELETE", ""), ("POST", "any=thing")]),
    ],
)
def test_what_a_page_says_as_it_opens_is_no_work_and_a_change_of_the_same_thing_is(method, path, changes):
    assert not routes.counts_as_work(method, path)
    for how, query in changes:
        assert routes.counts_as_work(how, path, query), (how, query)
    assert routes.counts_as_work(method, f"{path}/other")


def test_the_look_at_one_plugin_is_no_work_and_updating_it_is():
    path = "/api/system/plugin/refresh"
    assert not routes.counts_as_work("POST", path, "distribution=heinzel-acme&preview=true")
    for query in ("distribution=heinzel-acme&preview=false", "distribution=heinzel-acme", "preview=true", ""):
        assert routes.counts_as_work("POST", path, query), query
    assert routes.counts_as_work("POST", "/api/stream/system/plugin/refresh", "distribution=a&preview=true")


def test_only_requests_that_change_state_count_as_work():
    assert routes.counts_as_work("POST", "/api/heinzel/answer-chat")
    assert routes.counts_as_work("POST", "/mcp")  # an outside agent's write holds off an update like the app's own
    assert not routes.counts_as_work("GET", "/api/heinzel/sessions")
    assert not routes.counts_as_work("POST", "/api/auto-update/postpone")
    activity = Activity()
    activity.enter()
    assert activity.busy
    activity.leave()
    activity.leave()
    assert not activity.busy


# The server's updater -------------------------------------------------------------------------------------------------


COMMIT = "c" * 40


class Releases(ReleaseSource):
    def __init__(self, latest="9.9.9", published=START - timedelta(days=7), prerelease=False, accepted=True):
        self.latest, self.published, self.prerelease, self.is_accepted = latest, published, prerelease, accepted

    def latest_version(self, timeout):
        return self.latest

    def accepted(self, version, timeout):
        if isinstance(self.is_accepted, Exception):
            raise self.is_accepted
        return self.is_accepted

    def release_facts(self, version, timeout):
        return ReleaseFacts(version, self.published, COMMIT, prerelease=self.prerelease)


class Plugins(PluginReleases):
    def __init__(self, uploaded=START - timedelta(days=7), core_uploaded=START - timedelta(days=7)):
        self.uploaded, self.core_uploaded = uploaded, core_uploaded

    def newer_releases(self, timeout):
        return {"heinzel-example": PluginRelease("2.0.0", self.uploaded)}

    def release(self, name, version, timeout):
        return PluginRelease(version, self.core_uploaded) if name == "heinzel" else None


class Receipt(Installation):
    def __init__(self, pin, prefix):
        self.pin = pin
        self.prefix = prefix

    def core_pin(self):
        return self.pin


@pytest.fixture(autouse=True)
def _isolate_desktop_installation(monkeypatch, tmp_path):
    monkeypatch.setattr(auto.Path, "home", classmethod(lambda _cls: tmp_path))


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


class Result:
    """What `system.apply_announced` answers."""

    def __init__(self, updated, after, *, refused=False, message=None, blocked=False):
        self.updated, self.after, self.refused, self.message = updated, after, refused, message
        self.blocked = blocked


def updater(  # noqa: PLR0913 - one option per condition
    make_kernel,
    tmp_path,
    *,
    on=True,
    channel="stable",
    outcome=None,
    restart=True,
    pin="release",
    checks=True,
    hours: int | None = 6,
):
    aged = {} if hours is None else {"auto_update_min_age_hours": hours}  # None: the default, as nobody set it
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache", **aged)
    kernel = make_kernel(builtins=True, settings_=settings)
    kernel.bind(
        Installation, Receipt(CorePin(pin, "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path)
    )
    kernel.bind(ReleaseSource, Releases())
    kernel.bind(PluginReleases, Plugins())
    clock, calls = Clock(), {"restart": 0, "update": 0}
    applied: list[dict] = []

    def update(news):
        calls["update"] += 1
        applied.append(news)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome or Result(updated=True, after="9.9.9")

    def restarted():
        calls["restart"] += 1

    made = AutoUpdater(
        kernel,
        restart=restarted if restart else None,
        clock=clock,
        rng=random.Random(1),  # noqa: S311 - jitter in a test, not a secret
        version="1.0.0",
        settings=lambda: settings.model_copy(
            update={"auto_update": on, "update_channel": channel, "update_check": checks}
        ),
        update=update,
        development=None,  # an installed hz; the development facts have their own tests
    )
    made.applied = applied
    return made, clock, calls, kernel


def advance(made, clock, seconds):
    clock.now += timedelta(seconds=seconds)
    made.tick()


class Engine(ScheduledPlugins):
    """The update engine's say about plugins, as these tests give it."""

    def __init__(self, *, blocker=lambda: None, held=frozenset()):
        self.why, self.held = blocker, held

    def release_readable(self):
        return []

    def blocker(self, core, current):
        return self.why()

    def held_names(self, plugins):
        return self.held

    def kept_names(self, plugins):
        return self.held

    def original_pins(self, plugins):
        return list(plugins)


def test_news_that_waits_for_the_person_is_said_once_and_resumes_when_the_cause_is_gone(make_kernel, tmp_path):
    why = ["heinzel-example can't be read: keep it or remove it."]
    made, clock, calls, kernel = updater(
        make_kernel, tmp_path, outcome=Result(updated=False, after="1.0.0", blocked=True, message=why[0])
    )
    kernel.bind(ScheduledPlugins, Engine(blocker=lambda: why[0]))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 1}
    assert made.status().message == why[0]
    assert made.status().blocked == why[0]
    # Reading the message away does not unblock anything: the status keeps saying why nothing installs.
    assert made.dismiss().message is None
    assert made.status().blocked == why[0]
    for _ in range(4):  # days of checks: no countdown, no retry
        advance(made, clock, 24 * 60 * 60)
        advance(made, clock, 60)
    assert calls == {"restart": 0, "update": 1}
    assert Plan.from_json(made.plan.to_json()).blocked == why[0]  # a restarted server stays quiet too
    why[0] = None
    advance(made, clock, 24 * 60 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 2


def test_news_about_a_held_plugin_alone_installs_and_restarts_nothing(make_kernel, tmp_path, monkeypatch):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, Releases(latest="1.0.0"))
    monkeypatch.setattr(Receipt, "plugin_pins", lambda _self: [], raising=False)
    monkeypatch.setattr(Receipt, "installed_versions", lambda _self, _names: {}, raising=False)
    kernel.bind(ScheduledPlugins, Engine(held=frozenset({"heinzel-example"})))
    for _ in range(3):
        advance(made, clock, 24 * 60 * 60)
        advance(made, clock, 60)
    assert calls == {"restart": 0, "update": 0}, (made.applied, made.plan)
    assert not made.plan.pending


def test_the_server_checks_within_minutes_of_start_then_counts_down_and_applies(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    assert made.status().phase == "idle"
    advance(made, clock, 5 * 60)  # the first check: one to five minutes after start
    status = made.status()
    assert (status.phase, status.core, status.plugins, status.seconds_left) == (
        "countdown",
        "9.9.9",
        {"heinzel-example": "2.0.0"},
        30,
    )
    advance(made, clock, 29)
    assert calls == {"restart": 0, "update": 0}
    advance(made, clock, 1)
    assert calls == {"restart": 1, "update": 1}
    assert made.status().phase == "applying"
    saved = json.loads((tmp_path / "state" / "web" / "auto-update.json").read_text())
    assert saved["restarting_to"] == "9.9.9"


def test_a_postpone_from_any_window_holds_for_every_window_and_a_reload(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)
    due = made.status().apply_at
    status = made.postpone()
    assert (status.phase, status.postponements, status.seconds_left) == ("waiting", 1, None)
    assert status.next_window_at == due + timedelta(minutes=59, seconds=30)
    advance(made, clock, 60)
    assert calls["update"] == 0
    # A second server object, as after a reload of the plan from the state file, sees the same postponement.
    again = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert again.plan.postponements == 1
    assert again.plan.window_at == status.next_window_at


def test_nothing_happens_while_off_or_on_another_channel_or_pinned(make_kernel, tmp_path):
    for options, words in [
        ({"on": False}, "off"),
        ({"channel": "main"}, "follow Stable, Beta and Dev only"),
        ({"restart": False}, "can't restart"),
        ({"pin": "commit"}, "pinned"),
    ]:
        made, clock, calls, _ = updater(make_kernel, tmp_path / str(len(words)), **options)
        advance(made, clock, 10 * 60)
        status = made.status()
        assert status.phase == "off"
        assert words in (status.reason or "")
        assert calls["update"] == 0


class DevPlugins(Plugins):
    """A first-party plugin release minutes old; the gate decides whether it moves."""

    def __init__(self):
        super().__init__(uploaded=START - timedelta(minutes=3))
        self.gates = []
        self.released = self.uploaded

    def announceable(self, timeout, old_enough):
        self.gates.append(old_enough)
        at_once = getattr(old_enough, "dev", False)
        release = PluginRelease("2.0.0", self.uploaded, attested_until=self.uploaded if at_once else None)
        return PluginNews({"heinzel-example": release} if at_once or old_enough(release) else {})

    def released_until(self, name, version, timeout):
        """Asked again just before installing: the checked upload while the files are still those of the Release."""
        if isinstance(self.released, Exception):
            raise self.released
        return self.released


@pytest.mark.parametrize("pin", ["release", "dev"])
def test_on_dev_plugins_update_by_themselves_every_few_minutes_even_when_hz_cant_be_asked(make_kernel, tmp_path, pin):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, channel="dev")
    if pin == "dev":
        wheel = f"{RELEASE_WHEEL_PREFIX}0.9.90rc1/heinzel-0.9.90rc1-py3-none-any.whl"
        kernel.bind(Installation, Receipt(CorePin("url", f"heinzel @ {wheel}", ref=wheel), tmp_path))
    plugins = DevPlugins()
    kernel.bind(PluginReleases, plugins)
    advance(made, clock, 5 * 60)
    assert made.status().phase != "off"
    checked = clock.now
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert made.applied[0]["core"] is None  # this release source names no Dev release: hz waits, the plugins don't
    assert made.applied[0]["plugins"] == {"heinzel-example": "2.0.0"}
    assert made.applied[0]["plugin_cutoffs"] == {
        "heinzel-example": plugins.uploaded.isoformat()
    }  # the checked upload, not the apply time
    assert [gate.dev for gate in plugins.gates] == [True]
    assert made._next_check - checked <= auto_plan.DEV_CHECK_EVERY + auto_plan.DEV_JITTER


def test_on_stable_the_gate_never_asks_for_attestations_and_checks_stay_half_hourly(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    plugins = DevPlugins()
    kernel.bind(PluginReleases, plugins)
    advance(made, clock, 5 * 60)
    checked = clock.now
    assert [gate.dev for gate in plugins.gates] == [False]
    assert made._next_check - checked >= auto_plan.CHECK_EVERY


def test_the_check_cadence_is_read_from_the_schedule_module_so_the_end_to_end_fake_can_speed_it_up(
    make_kernel, tmp_path, monkeypatch
):
    monkeypatch.setattr(auto, "CHECK_EVERY", timedelta(seconds=2))
    monkeypatch.setattr(auto, "JITTER", timedelta(0))
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins())
    advance(made, clock, 5 * 60)
    assert made._next_check - clock.now <= timedelta(seconds=2)


def test_a_daemon_job_or_a_running_request_holds_off_the_countdown(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    made._activity.enter()
    advance(made, clock, 5 * 60)
    assert made.status().phase == "waiting"
    advance(made, clock, 120)
    assert calls["update"] == 0
    made._activity.leave()
    advance(made, clock, 1)
    assert made.status().phase == "countdown"


def test_a_failed_update_keeps_the_version_says_so_once_and_retries_after_six_hours(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    status = made.status()
    assert calls == {"restart": 0, "update": 1}
    assert status.phase == "waiting"
    assert status.message == f"{auto.failure_message('1.0.0')} Reason: uv failed"
    assert status.error == "uv failed"
    assert made.dismiss().message is None
    for _ in range(11):  # checks keep coming every half hour; none opens a countdown before six hours
        advance(made, clock, 30 * 60)
        assert made.status().phase == "waiting"
    advance(made, clock, 30 * 60)
    assert made.status().phase == "countdown"


def test_without_space_for_the_copy_the_person_reads_one_sentence_and_the_log_has_it_once(
    make_kernel, tmp_path, caplog
):
    full = NoRoomError(124_100_000, 60_900_000)
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=full)
    caplog.set_level(logging.INFO)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.status().message == (
        "The disk has too little space for the copy of hz that an update keeps to go back to: 125 MB are needed and "
        "60 MB are free, so nothing was changed; hz tries again in 6 hours."
    )
    told = [record for record in caplog.records if str(full) in str(vars(record))]
    assert [record.getMessage() for record in told] == ["update.auto.failed"]
    advance(made, clock, 6 * 60 * 60)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 2}  # and it does


def test_a_failure_is_kept_across_restarts_without_paths_and_cleared_by_the_next_success(make_kernel, tmp_path):
    made, clock, _, kernel = updater(
        make_kernel, tmp_path, outcome=RuntimeError("uv failed: /Users/someone/.local/bin/uv exited 2")
    )
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    failure = made.status().last_failure
    assert failure is not None
    assert (failure.at, failure.reason) == (clock.now, "uv failed: a file exited 2")
    stored = json.loads((tmp_path / "state" / "web" / "auto-update.json").read_text())
    assert stored["failed_reason"] == "uv failed: a file exited 2"
    settings = made._read_settings
    again = AutoUpdater(kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=settings)
    assert again.status().last_failure == failure
    again.plan.restarting_to = "9.9.9"
    again._save()
    updated = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9", settings=settings
    )
    assert updated.status().last_failure is None


def test_a_failure_without_an_exception_keeps_its_message_as_the_reason(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=Result(updated=False, after="1.0.0"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    failure = made.status().last_failure
    assert failure is not None
    assert failure.reason.startswith("The automatic update didn't work")
    assert len(failure.reason) <= auto_plan.REASON_LENGTH


def test_failure_reasons_are_one_short_line_without_paths():
    assert auto_plan.failure_reason("cannot open ~/x/y.json\nor ./a/b") == "cannot open a file or a file"
    assert len(auto_plan.failure_reason("x" * 500)) == auto_plan.REASON_LENGTH


def test_the_updater_logs_at_info_to_a_private_rotating_file(make_kernel, tmp_path):
    import logging.handlers

    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    path = tmp_path / "state" / "web" / routes.AUTO_UPDATE_LOG
    assert path.stat().st_mode & 0o777 == 0o600
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert any(line.get("event") == "update.auto.found" for line in lines)
    assert any(line.get("event") == "update.auto.failed" and line.get("reason") == "uv failed" for line in lines)
    handlers = [
        h for h in logging.getLogger(routes.__name__).handlers if isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    assert [(h.maxBytes, h.backupCount) for h in handlers] == [(1024 * 1024, 2)]


def test_an_update_that_changes_nothing_is_reported_and_not_repeated_at_once(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=Result(updated=False, after="1.0.0"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 1}
    assert made.status().message == auto.failure_message("1.0.0")


def test_after_the_restart_the_new_version_reports_success_or_the_old_one_reports_failure(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    refreshed = []
    kernel.bind(NotifierHeadRefresh, NotifierHeadRefresh(refreshed.append))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    settings = made._read_settings
    after = AutoUpdater(kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9", settings=settings)
    assert after.status().message == "hz is up to date: 9.9.9, updated automatically."
    assert not after.plan.pending
    assert refreshed == [None]  # the restarted updater uses the bundle from its own installation
    made.plan.restarting_to = "9.9.9"
    made._save()
    still_old = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=settings
    )
    assert still_old.status().message == auto.failure_message("1.0.0")
    assert still_old.plan.retry_at == clock.now + timedelta(hours=6)
    assert refreshed == [None]


def test_the_schedule_tells_its_real_jittered_deadline_and_never_a_held_time(make_kernel, tmp_path):
    """What `hz system update` reads over the private control socket: the actual deadline, or why there is none."""
    made, clock, _, _ = updater(make_kernel, tmp_path)
    deadline = made._next_check
    assert clock.now < deadline <= clock.now + auto_plan.FIRST_CHECK[1]
    assert made.check_schedule() == {
        "next_update_check": deadline.isoformat(),
        "update_check_hold": None,
        "update_holds": [],
    }
    original = made._read_settings
    made._read_settings = lambda: original().model_copy(update={"auto_update": False})
    made.tick()
    off = made.check_schedule()
    assert off["next_update_check"] is None
    assert isinstance(off["update_check_hold"], str)
    made._read_settings = original
    assert made.check_schedule()["next_update_check"] is None  # switched back on: the next tick looks first
    made.tick()
    assert made.check_schedule()["next_update_check"] == made._next_check.isoformat()
    made.stop()
    assert made.check_schedule()["next_update_check"] is None


def test_a_plugin_release_too_new_is_kept_in_the_plan_with_when_it_is_accepted(make_kernel, tmp_path):
    """The age gate's wait is in the plan, so the web pane and `hz system update` can name it (0ttc.1)."""
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(uploaded=START - timedelta(hours=1)))
    made.check(clock.now)
    line = (
        f"heinzel-example 2.0.0 waits: it is under 24 hours old; it installs itself from {local('2026-11-03 08:00')}."
    )
    assert made.plan.plugins == {}
    assert made.plan.held_plugins == [line]
    assert made.status().plugins_held == [line]
    assert made.check_schedule()["update_holds"] == [line]


def test_the_endpoints_are_behind_the_token_and_share_one_plan(make_kernel, tmp_path):
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache")
    kernel = make_kernel(builtins=True, settings_=settings)
    app = web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    assert client.get("/api/auto-update").status_code == 401
    answer = client.get("/api/auto-update", headers=AUTH)
    assert answer.status_code == 200
    assert answer.headers["Cache-Control"] == "no-store"
    assert answer.json()["phase"] == "off"
    assert answer.json()["development"] == auto.SOURCE_CHECKOUT  # these tests run from a checkout
    made: AutoUpdater = app.state.auto_update
    auto.found(made.plan, "9.9.9", {}, datetime.now(UTC))
    auto.step(made.plan, datetime.now(UTC), busy=False)
    postponed = client.post("/api/auto-update/postpone", headers=AUTH).json()
    assert postponed["postponements"] == 1
    assert client.get("/api/auto-update", headers=AUTH).json()["postponements"] == 1


def test_the_logs_route_shows_the_updater_log_tail_behind_the_token(make_kernel, tmp_path):
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache")
    kernel = make_kernel(builtins=True, settings_=settings)
    app = web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    path = tmp_path / "state" / "web" / routes.AUTO_UPDATE_LOG
    old = {"at": "2026-11-28T10:00:00+00:00", "level": "INFO", "logger": "x", "event": "old"}
    rows = [json.dumps(old)] * 5000
    rows.append(json.dumps({**old, "level": "WARNING", "event": "update.auto.failed", "reason": "uv failed"}))
    rows.append("not json")
    path.write_text("\n".join(rows) + "\n")
    assert client.get("/api/auto-update/log").status_code == 401
    answer = client.get("/api/auto-update/log", headers=AUTH)
    assert answer.status_code == 200
    assert answer.headers["Cache-Control"] == "no-store"
    assert answer.headers["content-type"].startswith("text/plain")
    lines = answer.text.splitlines()
    assert lines[-2:] == ["2026-11-28T10:00:00+00:00 WARNING update.auto.failed reason=uv failed", "not json"]
    assert len(lines) == routes.LOG_TAIL_LINES
    assert len(answer.content) <= routes.LOG_TAIL_BYTES


def test_the_logs_route_says_so_when_there_is_no_log_and_never_follows_a_link(make_kernel, tmp_path):
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache")
    kernel = make_kernel(builtins=True, settings_=settings)
    app = web.build(kernel, port=8000, token=TOKEN, static=None, restart=lambda: None)
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    path = tmp_path / "state" / "web" / routes.AUTO_UPDATE_LOG
    path.unlink(missing_ok=True)
    empty = client.get("/api/auto-update/log", headers=AUTH)
    assert (empty.status_code, empty.text) == (200, "")
    secret = tmp_path / "secret.txt"
    secret.write_text("do not show\n")
    path.symlink_to(secret)
    refused = client.get("/api/auto-update/log", headers=AUTH)
    assert refused.status_code == 409
    assert "do not show" not in refused.text


def test_automatic_updates_are_on_by_default_for_new_and_existing_installations():
    assert Settings().auto_update is True
    assert Settings.model_fields["auto_update"].title == "Automatic updates"


# Development: judged by facts, never by a setting ---------------------------------------------------------------------

INSTALLED = {
    "package": Path("/tools/heinzel/lib/python3.13/site-packages/heinzel"),
    "prefix": Path("/tools/heinzel"),
    "editable": lambda: False,
}


def installed_state(tmp_path, monkeypatch):
    """A state folder that is the user's default, as for an installed hz started by its person."""
    state = tmp_path / "home-state"
    monkeypatch.setattr(_schedule_policy, "_default_state_dir", lambda: state)
    return state


def test_an_installed_hz_with_the_users_state_folder_is_not_development(tmp_path, monkeypatch):
    state = installed_state(tmp_path, monkeypatch)
    assert auto.development_reason(state, environ={"HOME": "/home/x"}, **INSTALLED) is None


@pytest.mark.parametrize(
    "variable",
    ["HZ_DEV", "HZ_TEST", "CI", "PYTEST_CURRENT_TEST", "TEST_WORKER_INDEX", "MAKELEVEL", "npm_lifecycle_event"],
)
def test_a_development_test_ci_or_dev_server_variable_means_development(tmp_path, monkeypatch, variable):
    state = installed_state(tmp_path, monkeypatch)
    assert auto.development_reason(state, environ={variable: "1"}, **INSTALLED) == auto.DEVELOPMENT


def test_a_state_folder_other_than_the_users_default_means_development(tmp_path, monkeypatch):
    installed_state(tmp_path, monkeypatch)
    assert auto.development_reason(tmp_path / "other", environ={}, **INSTALLED) == auto.DEVELOPMENT


def test_a_source_tree_an_editable_install_or_a_checkouts_environment_means_development(tmp_path, monkeypatch):
    state = installed_state(tmp_path, monkeypatch)
    source = {**INSTALLED, "package": tmp_path / "src" / "heinzel"}
    assert auto.development_reason(state, environ={}, **source) == auto.SOURCE_CHECKOUT
    editable = {**INSTALLED, "editable": lambda: True}
    assert auto.development_reason(state, environ={}, **editable) == auto.SOURCE_CHECKOUT
    (tmp_path / "checkout" / ".git").mkdir(parents=True)
    in_checkout = {**INSTALLED, "prefix": tmp_path / "checkout" / ".venv"}
    assert auto.development_reason(state, environ={}, **in_checkout) == auto.SOURCE_CHECKOUT


def test_the_test_override_counts_none_of_the_facts(tmp_path):
    environ = {"HEINZEL_AUTO_UPDATE_TEST": "1", "CI": "true", "PYTEST_CURRENT_TEST": "x"}
    assert auto.development_reason(tmp_path, environ=environ, package=tmp_path / "src" / "heinzel") is None


def test_this_test_run_counts_as_development():
    assert auto.development_reason(_schedule_policy._default_state_dir()) is not None


def test_while_developing_nothing_is_checked_scheduled_or_shown_and_the_switches_say_why(
    make_kernel, tmp_path, monkeypatch
):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    made.development = auto.SOURCE_CHECKOUT
    made.plan.message = "an earlier message"
    advance(made, clock, 10 * 60)
    advance(made, clock, 60)
    status = made.status()
    assert calls == {"restart": 0, "update": 0}
    assert not made.plan.pending  # never checked
    assert (status.phase, status.enabled, status.message) == ("off", False, None)
    assert status.development == status.reason == "Updates are managed by your source checkout."
    started = []
    monkeypatch.setattr("threading.Thread", lambda *_, **named: started.append(named))
    made.start()
    assert started == []  # no background loop at all


def test_with_update_checks_off_nothing_is_asked_or_installed_and_the_switches_say_why(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, checks=False)
    asked = []
    kernel.bind(
        ReleaseSource, type("Asked", (Releases,), {"latest_version": lambda _, t: asked.append(t) or "9.9.9"})()
    )
    advance(made, clock, 10 * 60)
    status = made.status()
    assert (asked, calls["update"], status.phase) == ([], 0, "off")
    assert status.held == status.reason == auto.CHECKS_OFF
    assert status.development is None


# Only what was announced, once old enough -----------------------------------------------------------------------------


def test_a_release_counts_only_once_old_enough_hz_after_6_hours_plugins_after_24(make_kernel, tmp_path):
    assert (Settings().auto_update_min_age_hours, Settings().auto_update_plugin_min_age_hours) == (6, 24)
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(uploaded=START, core_uploaded=START))
    advance(made, clock, 5 * 60)
    assert made.status().phase == "idle"  # both brand new
    clock.now = START + timedelta(hours=6, minutes=1)
    made.check(clock.now)
    assert (made.plan.core, made.plan.plugins) == ("9.9.9", {})  # hz is old enough, the plugin is not
    clock.now = START + timedelta(hours=24, minutes=1)
    made.check(clock.now)
    assert made.plan.plugins == {"heinzel-example": "2.0.0"}
    assert calls["update"] == 0


@pytest.mark.parametrize("releases", [Releases(prerelease=True), Releases(latest="10.0.0rc1")])
def test_a_pre_release_or_one_of_unknown_age_is_never_announced(make_kernel, tmp_path, releases):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, releases)
    advance(made, clock, 5 * 60)
    assert made.plan.core is None


# Two servers on one state folder --------------------------------------------------------------------------------------


def twin(made, kernel, clock, calls):
    """A second `hz ui` on the same state folder, as after starting it twice."""

    def update(news):
        calls["update"] += 1
        return Result(updated=True, after="9.9.9")

    return AutoUpdater(
        kernel,
        restart=lambda: None,
        clock=clock,
        version="1.0.0",
        settings=made._read_settings,
        update=update,
        development=None,
    )


def test_two_servers_change_the_same_plan_and_neither_undoes_the_other(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)  # news, and a countdown, on disk
    with made._editing() as plan:
        plan.message = "hz is up to date: 1.0.0, updated automatically."
    other = twin(made, kernel, clock, {"update": 0})
    stale = other.plan.to_json()
    made.postpone()  # in one window of the first server
    assert other.plan.to_json() == stale  # the second still holds the plan from before
    other.dismiss()  # in a window of the second
    saved = Plan.from_json(json.loads((tmp_path / "state" / "web" / "auto-update.json").read_text()))
    assert (saved.postponements, saved.message) == (1, None)  # both changes, neither lost
    assert made.status().postponements == other.status().postponements == 1


def test_only_one_server_applies_while_the_other_waits(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    other_calls = {"update": 0}
    other = twin(made, kernel, clock, other_calls)
    # the first server applies now
    holder = auto._try_lock(tmp_path / "state" / "web" / "auto-update-apply.lock", routes.STATE_FILES)
    assert holder is not None
    try:
        other._next_check = clock.now
        advance(other, clock, 1)
        advance(other, clock, 30)
        assert other_calls["update"] == 0
        assert other.plan.window_at == clock.now + timedelta(hours=1)  # it looks again later, after the restart
    finally:
        auto._unlock(holder)
    assert calls["update"] == 0


# What the server asks the system module to install --------------------------------------------------------------------


def test_the_server_asks_for_exactly_the_announced_versions_and_the_commit(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.applied == [{"core": "9.9.9", "plugins": {"heinzel-example": "2.0.0"}, "commit": COMMIT}]
    assert calls["restart"] == 1


def test_an_update_that_did_not_start_is_put_back_and_never_tried_again(make_kernel, tmp_path):
    message = "hz 9.9.9 was installed but didn't start, so hz 1.0.0 and its plugins were put back."
    outcome = Result(updated=False, after="1.0.0", refused=True, message=message)
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=outcome)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert (calls, made.status().message) == ({"restart": 0, "update": 1}, message)
    for _ in range(40):  # the same news is never applied again, however often it is announced
        advance(made, clock, 30 * 60)
        advance(made, clock, 31)
    # Its hz not with other plugins either; the plugin beside it goes alone, once, for it doesn't start here either.
    assert [(news["core"], news["plugins"]) for news in made.applied] == [
        ("9.9.9", {"heinzel-example": "2.0.0"}),
        (None, {"heinzel-example": "2.0.0"}),
    ]
    assert made.status().phase == "idle"


def test_a_tag_moved_since_it_was_announced_installs_nothing(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)
    moved = Releases()
    moved.release_facts = lambda version, timeout: ReleaseFacts(version, START, "d" * 40)
    kernel.bind(ReleaseSource, moved)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 0}
    assert "names another commit than when it was announced" in (made.status().message or "")


def test_the_age_of_hz_is_its_last_upload_to_pypi_not_its_github_release(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(core_uploaded=START))  # on GitHub a week ago, on PyPI just now
    advance(made, clock, 5 * 60)
    assert made.plan.core is None


class Train(Plugins):
    """hz releases a few hours apart on PyPI, as the release train publishes them: the newest is always too new."""

    def __init__(self, uploads):
        super().__init__()
        self.uploads = uploads

    def release(self, name, version, timeout):
        return PluginRelease(version, self.uploads[version]) if version in self.uploads else None

    def releases(self, name, timeout):
        found = sorted(self.uploads, key=Version, reverse=True)
        return [PluginRelease(v, self.uploads[v]) for v in found] if name == "heinzel" else []


class Accepting(Releases):
    def __init__(self, latest, accepted):
        super().__init__(latest=latest)
        self.verdicts, self.asked = accepted, []

    def accepted(self, version, timeout):
        self.asked.append(version)
        return version in self.verdicts


def test_a_newer_release_too_new_never_holds_back_an_older_one_old_enough(make_kernel, tmp_path):
    # 10 Dec: 0.9.81 was the newest at 09:51 and 21 minutes old, 0.9.80 almost six hours, 0.9.79 ten; 0.9.78 ran.
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    uploads = {
        "9.9.9": START - timedelta(minutes=21),
        "9.9.8": START - timedelta(hours=5, minutes=56),
        "9.9.7": START - timedelta(hours=10),
        "9.9.6": START - timedelta(hours=20),
        "1.0.0": START - timedelta(days=2),  # the running hz
        "0.9.0": START - timedelta(days=9),
    }
    kernel.bind(PluginReleases, Train(uploads))
    kernel.bind(ReleaseSource, releases := Accepting("9.9.9", {"9.9.9", "9.9.8", "9.9.7", "9.9.6"}))
    made.check(clock.now)
    assert (made.plan.core, made.plan.commit, made.plan.core_held) == ("9.9.7", COMMIT, "9.9.9")
    assert made.status().core_held_reason == (
        f"Release 9.9.9 waits: it is under 6 hours old; it installs itself from {local('2026-11-02 14:39')}. "
        f"Before it, 9.9.8 installs itself from {local('2026-11-02 09:04')}."
    )
    assert releases.asked == ["9.9.7"]  # the too-new ones are never asked for acceptance
    clock.now = START + timedelta(hours=1)
    made.check(clock.now)
    assert made.plan.core == "9.9.8"  # once old enough, the next one moves the plan forward


def test_an_older_release_counts_only_when_accepted_and_no_more_than_three_are_asked(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    uploads = {f"9.9.{n}": START - timedelta(hours=10 + n) for n in range(10)}
    kernel.bind(PluginReleases, Train(uploads))
    kernel.bind(ReleaseSource, releases := Accepting("9.9.9", {"9.9.7", "9.9.1"}))
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held) == ("9.9.7", None)
    assert releases.asked == ["9.9.9", "9.9.8", "9.9.7"]
    kernel.bind(ReleaseSource, releases := Accepting("9.9.9", {"9.9.1"}))
    made.check(clock.now)
    assert (made.plan.core, made.plan.core_held) == (None, "9.9.9")  # the newest held one is named
    assert releases.asked == ["9.9.9", "9.9.8", "9.9.7"]


def test_hz_missing_or_yanked_on_pypi_is_never_announced(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(core_uploaded=None))
    advance(made, clock, 5 * 60)
    assert made.plan.core is None


def test_the_server_finds_the_system_operations_it_calls(make_kernel):
    found = {(record.qualname, operation.name) for record, operation in make_kernel(builtins=True).lets(OperationLet)}
    assert (auto.UPDATE_MODULE, auto.UPDATE_OPERATION) in found
    assert (auto.UPDATE_MODULE, auto.RECOVER_OPERATION) in found


def test_a_plugin_from_git_or_a_folder_is_named_to_update_by_hand_while_the_rest_updates(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    receipt = Receipt(CorePin("release", "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path)
    receipt.plugin_pins = lambda: [
        CorePin("index", "heinzel-clock"),
        CorePin("ref", "heinzel-crm @ git+https://example.test/crm@main", ref="main", name="heinzel-crm"),
    ]
    kernel.bind(Installation, receipt)
    advance(made, clock, 5 * 60)
    assert made.status().by_hand == ["heinzel-crm"]
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 1}  # hz and the plugins from PyPI update all the same
    assert made.applied[0]["plugins"] == {"heinzel-example": "2.0.0"}


def test_holds_name_pinned_and_source_plugins_but_not_those_that_follow_updates(make_kernel, tmp_path):
    made, _clock, _calls, kernel = updater(make_kernel, tmp_path)
    receipt = Receipt(CorePin("release", "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path)
    receipt.plugin_pins = lambda: [
        CorePin("index", "heinzel-google==0.9.1", ref="==0.9.1", name="heinzel-google"),
        CorePin("index", "heinzel-clock>=1", ref=">=1", name="heinzel-clock"),
        CorePin("index", "heinzel-bare", name="heinzel-bare"),
        CorePin(
            "ref",
            "heinzel-acme @ git+https://example.test/a@main",
            ref="main",
            name="heinzel-acme",
            git="https://example.test/a",
        ),
        CorePin("local", "heinzel-dev @ file:///x", ref="/x", name="heinzel-dev"),
    ]
    kernel.bind(Installation, receipt)
    holds = [(hold.name, hold.why, hold.version, hold.how) for hold in made.status().holds]
    assert holds == [
        ("heinzel-acme", "source", None, "git"),
        ("heinzel-dev", "source", None, "folder"),
        ("heinzel-google", "pinned", "0.9.1", None),
    ]


def test_only_a_repository_that_was_read_says_a_commit_has_nothing_to_update(make_kernel, tmp_path):
    made, clock, _calls, kernel = updater(make_kernel, tmp_path)
    repository = "https://github.com/org/plugins"
    receipt = Receipt(CorePin("release", "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path)
    receipt.plugin_pins = lambda: [
        CorePin(
            "commit",
            f"heinzel-anthropic @ git+{repository}@{'a' * 40}#subdirectory=plugins/heinzel-anthropic",
            ref="a" * 40,
            name="heinzel-anthropic",
            git=repository,
            subdirectory="plugins/heinzel-anthropic",
        ),
        CorePin("commit", "heinzel-here", ref="b" * 40, name="heinzel-here", git="file:///work/here"),
    ]
    kernel.bind(Installation, receipt)

    class Read(Plugins):
        def __init__(self):
            super().__init__()
            self.unread: dict[str, str] = {}
            self.away = True
            self.fails: Exception | None = None

        def announceable(self, timeout, old_enough):
            if self.fails is not None:
                raise self.fails
            if self.away:
                raise UnreachedError(OSError("timed out"), {"heinzel-anthropic": "Its repository couldn't be reached."})
            return PluginNews({}, bare=[] if self.unread else ["heinzel-anthropic"], unread=self.unread)

    found = Read()
    kernel.bind(PluginReleases, found)
    assert [(hold.name, hold.how) for hold in made.status().holds] == [
        ("heinzel-anthropic", "git"),
        ("heinzel-here", "git"),
    ]
    assert made.status().by_hand == ["heinzel-anthropic", "heinzel-here"]  # before any look
    advance(made, clock, 5 * 60)
    assert [(hold.name, hold.how) for hold in made.status().holds] == [
        ("heinzel-anthropic", "unread"),  # without a network nobody can say that a person has to update it
        ("heinzel-here", "git"),
    ]
    found.away = False
    clock.now += timedelta(minutes=31)
    made.check(clock.now)
    assert made.status().holds[0].how == "commit"
    assert made.status().by_hand == ["heinzel-here"]
    found.away = True
    clock.now += timedelta(minutes=31)
    made.check(clock.now)
    assert made.status().holds[0].how == "commit"  # it was read before
    found.away = False
    found.unread = {"heinzel-anthropic": "Its repository can't be read."}
    clock.now += timedelta(minutes=31)
    made.check(clock.now)
    hold = made.status().holds[0]
    assert (hold.how, hold.reason) == ("unread", "Its repository can't be read.")
    assert made.status().by_hand == ["heinzel-anthropic", "heinzel-here"]
    for fails in (OSError("HTTP Error 403: rate limit exceeded"), ValueError("no JSON")):
        found.fails = fails  # it says nothing of any repository, so what was read before stays
        clock.now += timedelta(minutes=31)
        made.check(clock.now)
        assert made.status().plugins_checked is False
        assert made.status().holds[0] == hold
    found.fails = UnreachedError(OSError("rate limit exceeded"), {}, ["heinzel-anthropic"])
    clock.now += timedelta(minutes=31)
    made.check(clock.now)
    assert made.status().holds[0].how == "commit"  # read by a look that ended early


def test_the_status_says_whether_hz_and_the_plugins_each_answered_at_the_last_look(make_kernel, tmp_path):
    made, clock, _calls, kernel = updater(make_kernel, tmp_path)
    assert made.status().checked_at is None
    assert made.status().plugins_checked is None
    advance(made, clock, 5 * 60)
    assert (made.status().core_checked, made.status().plugins_checked) == (True, True)
    assert made.status().checked_at is not None

    class Down(Plugins):
        def newer_releases(self, timeout):
            raise OSError(errno.ECONNREFUSED, "offline")

    kernel.bind(PluginReleases, Down())
    clock.now += timedelta(minutes=31)
    made.check(clock.now)
    assert (made.status().core_checked, made.status().plugins_checked) == (True, False)


def test_a_left_copy_is_put_back_at_start_only_while_no_other_server_applies(make_kernel, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(AutoUpdater, "_recover_with_lock", lambda self: asked.append(True))
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache")
    kernel = make_kernel(builtins=True, settings_=settings)
    AutoUpdater(kernel, restart=lambda: None, development=None)
    assert asked == [True]
    holder = auto._try_lock(tmp_path / "state" / "web" / "auto-update-apply.lock", routes.STATE_FILES)
    try:
        AutoUpdater(kernel, restart=lambda: None, development=None)
    finally:
        auto._unlock(holder)
    assert asked == [True]  # the other server's copy is in use


class GitHubDown(Releases):
    def latest_version(self, timeout):
        raise OSError(errno.ECONNREFUSED, "rate-limited")

    def release_facts(self, version, timeout):
        raise OSError(errno.ECONNREFUSED, "rate-limited")


def test_github_failing_for_hz_keeps_the_plugins_news(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, GitHubDown())
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.plugins) == (None, {"heinzel-example": "2.0.0"})
    status = made.status()
    assert status.core_checked is False
    assert (status.error or "").startswith("hz: ")  # the reason is shown, never "up to date"


def test_hz_from_pypi_never_asks_github_for_its_tag(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, pin="index")
    kernel.bind(Installation, Receipt(CorePin("index", "heinzel"), tmp_path))
    facts_down = Releases()
    facts_down.release_facts = GitHubDown().release_facts
    kernel.bind(ReleaseSource, facts_down)
    advance(made, clock, 5 * 60)
    assert (made.plan.core, made.plan.commit) == ("9.9.9", None)
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 1}  # a GitHub rate limit doesn't stop it at apply time either


def test_a_restart_that_fails_stops_showing_applying_and_says_what_to_do(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)

    def broken():
        raise OSError(errno.EADDRINUSE, "port taken")

    made._restart = broken
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    status = made.status()
    assert status.phase == "waiting"
    assert status.message == (
        "hz 9.9.9 is installed, but this server couldn't restart into it, so hz 1.0.0 keeps running. "
        "Restart hz ui to finish the update."
    )


def test_the_log_says_what_holds_the_countdown_off_and_when_it_opens(make_kernel, tmp_path, caplog):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    made._activity.enter("POST /api/system/config/set")
    with caplog.at_level("INFO", logger=routes.__name__):
        advance(made, clock, 5 * 60)
        made._activity.leave("POST /api/system/config/set")
        advance(made, clock, 1)
    lines = [_event(record) for record in caplog.records]
    assert ("update.auto.found", {"update": "hz 9.9.9, heinzel-example 2.0.0"}) in lines
    assert ("update.auto.waiting", {"waits_for": "POST /api/system/config/set"}) in lines
    assert lines.index(("update.auto.waiting", {"waits_for": "nothing"})) < lines.index(
        ("update.auto.countdown", {"state": "opened"})
    )


_FIELDS = ("update", "waits_for", "state", "decision", "reason")


def _event(record):
    """A log record as its event name and the fields these tests read."""
    return getattr(record, "event", None), {key: getattr(record, key) for key in _FIELDS if hasattr(record, key)}


def _skips(caplog):
    """What the skipped and resumed events said, in order."""
    events = {"update.auto.skipped", "update.auto.resumed"}
    return [r.reason for r in caplog.records if r.levelname == "WARNING" and getattr(r, "event", None) in events]


@pytest.mark.parametrize(
    ("options", "words"),
    [
        ({"on": False}, "Automatic updates are off."),
        ({"checks": False}, "check"),
        ({"channel": "main"}, "follow Stable, Beta and Dev only"),
        ({"restart": False}, "can't restart"),
        ({"pin": "commit"}, "pinned"),
    ],
)
def test_every_reason_to_skip_is_kept_in_the_log_once(make_kernel, tmp_path, caplog, options, words):
    made, clock, _, _ = updater(make_kernel, tmp_path, **options)
    with caplog.at_level("WARNING", logger=routes.__name__):
        for _ in range(3):
            advance(made, clock, 10 * 60)
    lines = _skips(caplog)
    assert len(lines) == 1, lines
    assert lines[0].startswith("automatic update skipped: ")
    assert words in lines[0]


def test_a_skip_that_ends_says_so_once(make_kernel, tmp_path, caplog):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    on = [False]
    made._read_settings = lambda: Settings(
        state_dir=tmp_path / "state", cache_dir=tmp_path / "cache", auto_update=on[0], update_check=True
    )
    with caplog.at_level("WARNING", logger=routes.__name__):
        advance(made, clock, 60)
        on[0] = True
        advance(made, clock, 60)
        advance(made, clock, 60)
    lines = _skips(caplog)
    assert lines[0].startswith("automatic update skipped: Automatic updates are off.")
    assert lines[1:] == ["automatic updates run again"]


def test_a_failed_check_and_a_held_release_are_kept_in_the_log_once(make_kernel, tmp_path, caplog):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, GitHubDown())
    with caplog.at_level("WARNING", logger=routes.__name__):
        advance(made, clock, 5 * 60)
        advance(made, clock, 31 * 60)
    failed = [line for line in _skips(caplog) if line.startswith("automatic update check failed: hz: ")]
    assert len(failed) == 1, _skips(caplog)

    made, clock, _, kernel = updater(make_kernel, tmp_path / "held")
    kernel.bind(ReleaseSource, Releases(accepted=False))
    caplog.clear()
    with caplog.at_level("WARNING", logger=routes.__name__):
        advance(made, clock, 5 * 60)
        advance(made, clock, 31 * 60)
    held = [line for line in _skips(caplog) if "holds hz" in line]
    assert held == ["automatic update holds hz 9.9.9 back: its release is not accepted yet"]


def test_turning_automatic_updates_on_checks_at_once_not_at_the_next_half_hour(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)  # the first check: nothing announced yet would wait half an hour for the next
    made.plan.core = None
    made._save()
    on = [False]
    made._read_settings = lambda: Settings(
        state_dir=tmp_path / "state", cache_dir=tmp_path / "cache", auto_update=on[0], update_check=True
    )
    advance(made, clock, 60)  # off
    assert made.status().phase == "off"
    checked = []
    real = made.check
    made.check = lambda now: checked.append(now) or real(now)
    on[0] = True
    assert made.reason() is None
    advance(made, clock, 1)  # turned on, a minute after the last check
    assert checked == [clock.now]


# A later update by other means: the old failure is history ------------------------------------------------------------


def test_a_failure_another_version_reported_is_history_once_the_server_runs_a_later_version(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.status().message == f"{auto.failure_message('1.0.0')} Reason: uv failed"
    assert made.plan.failed_on == "1.0.0"
    # `hz system update` (or the footer) installed 9.9.9 and restarted the web server: no stale failure, no news.
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9", settings=made._read_settings
    )
    status = after.status()
    assert (status.message, status.core) == (None, None)
    assert after.plan.retry_at is None
    assert status.plugins == {"heinzel-example": "2.0.0"}  # the next check says whether the plugin is current too
    assert after.plan.window_at == clock.now  # it waits for nothing but its own countdown, not for six hours


def test_a_failure_from_an_older_state_file_is_history_once_its_news_is_installed(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, "9.9.9", {}, clock.now)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now)  # as 0.9.26 and older wrote it: no version
    made._save()
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9", settings=made._read_settings
    )
    assert (after.status().message, after.plan.core, after.plan.retry_at) == (None, None, None)


def test_the_same_version_keeps_its_failure_and_plugin_news_keeps_waiting(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, "9.9.9", {"heinzel-example": "2.0.0"}, clock.now)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now, "1.0.0")
    made._save()
    same = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert same.status().message == auto.failure_message("1.0.0")
    assert same.plan.retry_at == clock.now + timedelta(hours=6)
    later = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9", settings=made._read_settings
    )
    assert (later.plan.core, later.plan.plugins) == (None, {"heinzel-example": "2.0.0"})
    assert (later.plan.message, later.plan.retry_at, later.plan.window_at) == (None, None, clock.now)


def test_plugin_news_the_installation_already_has_is_forgotten_at_start(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, None, {"heinzel-example": "2.0.0"}, clock.now)
    made._save()
    kernel.resolve(Installation).installed_versions = lambda names: {"heinzel-example": "2.0.0"}
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert (after.plan.plugins, after.plan.window_at, after.status().phase) == ({}, None, "idle")


def test_forgotten_plugin_news_is_saved_while_core_news_still_waits(make_kernel, tmp_path):
    """b7d3: dropping one plugin in place must still change what `_editing` saves to the state file."""
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, "9.9.9", {"heinzel-example": "2.0.0"}, clock.now)
    made._save()
    kernel.resolve(Installation).installed_versions = lambda names: {"heinzel-example": "2.0.0"}
    AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    kernel.resolve(Installation).installed_versions = lambda names: {"heinzel-example": "1.0.0"}
    again = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert (again.plan.core, again.plan.plugins) == ("9.9.9", {})


def test_an_older_files_plugin_failure_is_history_once_a_manual_update_installed_the_plugin(make_kernel, tmp_path):
    """The Mini, 0.9.26 to 0.9.27: a backoff written without a version survived a successful update by hand."""
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, None, {"heinzel-example": "2.0.0"}, clock.now)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now)  # no `failed_on`: as 0.9.26 wrote it
    made._save()
    kernel.resolve(Installation).installed_versions = lambda names: {"heinzel-example": "2.0.0"}
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert (after.plan.plugins, after.plan.retry_at, after.status().message) == ({}, None, None)


def test_an_older_files_failure_with_news_still_pending_keeps_its_backoff(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.found(made.plan, None, {"heinzel-example": "2.0.0"}, clock.now)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now)
    made._save()
    kernel.resolve(Installation).installed_versions = lambda names: {"heinzel-example": "1.0.0"}
    after = AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0", settings=made._read_settings
    )
    assert after.plan.retry_at == clock.now + timedelta(hours=6)


def _restarted(made, clock, kernel, version="1.0.0"):
    return AutoUpdater(
        kernel, restart=lambda: None, development=None, clock=clock, version=version, settings=made._read_settings
    )


def test_a_failure_whose_retry_time_passed_on_the_running_version_is_cleared_at_start_and_on_each_read(
    make_kernel, tmp_path
):
    """The Mini, 0.9.92: failed_on is the running version, retry_at in the past, message already read."""
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now, "1.0.0")
    made.plan.message = None
    made._save()
    clock.now += timedelta(hours=7)
    after = _restarted(made, clock, kernel)
    assert (after.plan.failed_on, after.plan.retry_at, after.status().message) == (None, None, None)
    # a server already running when the time passes drops it on the next status read, and saves that
    made, clock, _, kernel = updater(make_kernel, tmp_path / "running")
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now, "1.0.0")
    made._save()
    assert made.status().message == auto.failure_message("1.0.0")
    clock.now += timedelta(hours=7)
    assert made.status().message is None
    assert (made.plan.failed_on, made.plan.retry_at) == (None, None)
    assert made._read().retry_at is None


def test_a_recent_failure_keeps_showing_even_when_it_names_a_newer_version_than_running(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    auto.failed(made.plan, auto.failure_message("1.0.0"), clock.now, "2.0.0")
    made._save()
    clock.now += timedelta(hours=1)
    after = _restarted(made, clock, kernel)
    assert after.status().message == auto.failure_message("1.0.0")
    assert after.plan.retry_at is not None
    clock.now += timedelta(hours=1)
    assert after.status().message == auto.failure_message("1.0.0")


# Plugins pinned to a tagged GitHub commit, and plugins that need plugins (ADR 0137) -----------------------------------

MAPS, WEATHER = "d" * 40, "b" * 40
PLUGIN_REPO = "https://github.com/acme-example/heinzel-plugins"


class TaggedPlugins(PluginReleases):
    """Tagged releases as `PyPIPluginReleases.announceable` answers: dependencies first, one line per held one."""

    def __init__(self, *, tags=None, held=(), offline=False, needs=None):
        self.tags = {"heinzel-maps": MAPS, "heinzel-weather": WEATHER} if tags is None else tags
        self.held, self.offline, self.needs = list(held), offline, needs or {}

    def release_requires(self, name, release, timeout):
        return self.needs.get(name, [])

    def announceable(self, timeout, old_enough):
        releases = {
            "heinzel-maps": PluginRelease("0.3.0", START - timedelta(days=7), commit=MAPS),
            "heinzel-weather": PluginRelease("0.4.1", START - timedelta(days=7), commit=WEATHER),
            "heinzel-clock": PluginRelease("1.1.0", START - timedelta(hours=1)),  # too new for the minimum age
        }
        moving = {name: release for name, release in releases.items() if old_enough(release)}
        return PluginNews(moving, self.held, ["heinzel-maps", "heinzel-weather"])

    def tag_commit(self, name, version, timeout):
        if self.offline:
            msg = "offline"
            raise OSError(msg)
        return self.tags.get(name)

    def release(self, name, version, timeout):
        return PluginRelease(version, START - timedelta(days=7)) if name == "heinzel" else None


def tagged_pin(name):
    return CorePin("commit", f"{name} @ git+{PLUGIN_REPO}@{'a' * 40}", ref="a" * 40, name=name, git=PLUGIN_REPO)


def tagged_updater(make_kernel, tmp_path, plugins, core="9.9.9"):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, Releases(latest=core))
    receipt = Receipt(CorePin("release", "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path)
    receipt.plugin_pins = lambda: [
        tagged_pin("heinzel-maps"),
        tagged_pin("heinzel-weather"),
        CorePin("ref", "heinzel-crm @ git+https://example.test/crm@main", ref="main", name="heinzel-crm"),
    ]
    receipt.installed_versions = lambda names: {"heinzel-maps": "0.2.0", "heinzel-weather": "0.4.0"}
    kernel.bind(Installation, receipt)
    kernel.bind(PluginReleases, plugins)
    return made, clock, calls


def test_tagged_plugins_are_announced_with_their_commits_dependencies_first_and_are_no_longer_by_hand(
    make_kernel, tmp_path
):
    line = "heinzel-route 2.0.0 waits for heinzel-maps: it needs heinzel-maps>=0.4, and no release of it ..."
    made, clock, calls = tagged_updater(make_kernel, tmp_path, TaggedPlugins(held=[line]))
    assert made.status().by_hand == ["heinzel-crm", "heinzel-maps", "heinzel-weather"]  # before any check
    advance(made, clock, 5 * 60)
    status = made.status()
    assert status.by_hand == ["heinzel-crm"]  # only what is still updated by hand
    assert status.plugins == {"heinzel-maps": "0.3.0", "heinzel-weather": "0.4.1"}  # heinzel-clock is too new
    assert status.plugins_held == [line]
    # The Updates pane's facts sit beside the held plugins: both answered at this look, and the git-ref plugin
    # (installed from a source) is listed among the holds the pane names.
    assert (status.core_checked, status.plugins_checked) == (True, True)
    assert status.checked_at is not None
    assert [(hold.name, hold.why) for hold in status.holds] == [("heinzel-crm", "source")]
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 1}  # hz and the plugins in one update
    news = made.applied[0]
    assert list(news["plugins"]) == ["heinzel-maps", "heinzel-weather"]  # the dependency first
    assert news["plugin_commits"] == {"heinzel-maps": MAPS, "heinzel-weather": WEATHER}
    assert news["core"] == "9.9.9"  # a held plugin never holds hz


def test_a_plugin_tag_that_moved_holds_only_that_plugin_while_hz_and_the_others_apply(make_kernel, tmp_path):
    made, clock, calls = tagged_updater(make_kernel, tmp_path, TaggedPlugins(tags={"heinzel-maps": MAPS}))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 1
    news = made.applied[0]
    assert (news["core"], news["plugins"], news["plugin_commits"]) == (
        "9.9.9",
        {"heinzel-maps": "0.3.0"},
        {"heinzel-maps": MAPS},
    )
    assert made.status().plugins_held == [
        "heinzel-weather 0.4.1 waits: its tag names another commit than when it was announced."
    ]


def test_a_plugin_tag_that_cant_be_asked_holds_those_plugins_and_hz_still_applies(make_kernel, tmp_path):
    made, clock, calls = tagged_updater(make_kernel, tmp_path, TaggedPlugins(offline=True))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert (made.applied[0]["core"], made.applied[0]["plugins"]) == ("9.9.9", {})
    assert "plugin_commits" not in made.applied[0]
    assert made.status().plugins_held == [
        "heinzel-maps 0.3.0 waits: its tag couldn't be asked (offline).",
        "heinzel-weather 0.4.1 waits: its tag couldn't be asked (offline).",
    ]


def test_a_plugin_that_needs_one_whose_tag_moved_waits_with_it(make_kernel, tmp_path):
    plugins = TaggedPlugins(tags={"heinzel-weather": WEATHER}, needs={"heinzel-weather": ["heinzel-maps>=0.3"]})
    made, clock, _calls = tagged_updater(make_kernel, tmp_path, plugins)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert (made.applied[0]["core"], made.applied[0]["plugins"]) == ("9.9.9", {})
    assert made.status().plugins_held == [
        "heinzel-maps 0.3.0 waits: its tag names another commit than when it was announced.",
        (
            "heinzel-weather 0.4.1 waits for heinzel-maps: it needs heinzel-maps>=0.3, whose update to 0.3.0 can't "
            "be installed yet."
        ),
    ]


def test_a_moved_plugin_tag_with_nothing_else_to_apply_installs_nothing_and_says_so(make_kernel, tmp_path):
    made, clock, calls = tagged_updater(make_kernel, tmp_path, TaggedPlugins(tags={}), core="1.0.0")  # hz is newest
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 0
    assert (made.status().message or "").startswith(
        "The tag of heinzel-maps 0.3.0 names another commit than when it was announced"
    )


def test_the_plan_keeps_plugin_commits_what_it_follows_and_what_waits_across_a_restart():
    plan = Plan(
        plugins={"heinzel-maps": "0.3.0"},
        plugin_commits={"heinzel-maps": MAPS},
        followed=["heinzel-maps"],
        held_plugins=["heinzel-weather 0.4.1 waits for heinzel-maps: ..."],
    )
    again = Plan.from_json(json.loads(json.dumps(plan.to_json())), fresh=True)
    assert (again.plugin_commits, again.followed, again.held_plugins) == (
        plan.plugin_commits,
        plan.followed,
        plan.held_plugins,
    )
    auto.done(again, "Updated.")
    assert (again.plugins, again.plugin_commits, again.followed) == ({}, {}, ["heinzel-maps"])


# Acceptance (bead m3kj): a release installs itself only once the release train published its acceptance verdict ---


def _acceptance_events(caplog):
    return [
        (r.__dict__.get("phase"), r.__dict__.get("outcome"), r.__dict__.get("version"), r.__dict__.get("reason"))
        for r in caplog.records
        if r.getMessage() == auto.ACCEPTANCE_EVENT
    ]


def test_an_unaccepted_release_is_held_with_a_status_line_and_an_event(make_kernel, tmp_path, caplog):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, Releases(accepted=False))
    with caplog.at_level("INFO", logger="heinzel.web.auto_update"):
        advance(made, clock, 5 * 60)
    status = made.status()
    assert (status.core, status.core_held, status.core_checked) == (None, "9.9.9", True)
    assert status.plugins == {"heinzel-example": "2.0.0"}, "plugins move on; only hz waits for its verdict"
    assert _acceptance_events(caplog) == [("start", None, "9.9.9", None), ("end", "skipped", "9.9.9", "not accepted")]
    saved = json.loads((tmp_path / "state" / "web" / "auto-update.json").read_text())
    assert saved["core_held"] == "9.9.9"
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert made.applied[0]["core"] is None, "hz itself is never installed while unaccepted"


def test_an_accepted_release_installs_and_clears_the_hold(make_kernel, tmp_path, caplog):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    releases = Releases(accepted=False)
    kernel.bind(ReleaseSource, releases)
    made.plan.core_held = "9.9.9"
    releases.is_accepted = True
    with caplog.at_level("INFO", logger="heinzel.web.auto_update"):
        advance(made, clock, 5 * 60)
    status = made.status()
    assert (status.core, status.core_held, status.phase) == ("9.9.9", None, "countdown")
    assert _acceptance_events(caplog) == [("start", None, "9.9.9", None), ("end", "ok", "9.9.9", None)]
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert made.applied[0]["core"] == "9.9.9"


def test_an_unreadable_verdict_is_a_failed_check_never_an_install(make_kernel, tmp_path, caplog):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, Releases(accepted=OSError("github down")))
    with caplog.at_level("INFO", logger="heinzel.web.auto_update"):
        advance(made, clock, 5 * 60)
    status = made.status()
    assert (status.core, status.core_checked) == (None, False)
    [(_, failed)] = [(p, o) for p, o, _, _ in _acceptance_events(caplog) if p == "end"]
    assert failed == "error"


def test_a_young_release_is_not_asked_for_its_verdict(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(ReleaseSource, Releases(accepted=AssertionError("asked too early")))
    kernel.bind(PluginReleases, Plugins(core_uploaded=START))
    advance(made, clock, 5 * 60)
    assert (made.status().core, made.status().core_held, made.status().core_checked) == (None, "9.9.9", True)
    assert f"it installs itself from {local('2026-11-02 15:00')}" in made.status().core_held_reason


def test_the_hold_survives_a_restart_in_the_saved_plan():
    plan = Plan(core_held="9.9.9")
    assert Plan.from_json(plan.to_json(), fresh=True).core_held == "9.9.9"
    assert Plan.from_json({}).core_held is None


def test_desktop_refresh_only_updates_an_existing_installation(make_kernel, tmp_path, monkeypatch):

    from heinzel.heads import _desktop_installation

    made, _, _, kernel = updater(make_kernel, tmp_path)
    calls = []
    receipt = kernel.resolve(Installation)
    monkeypatch.setattr(routes.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(routes.os.path, "lexists", lambda _: True)
    monkeypatch.setattr(receipt, "tool_entrypoints", lambda: [Path("/isolated/bin/hz")], raising=False)
    monkeypatch.setattr(_desktop_installation, "install_desktop", lambda *a, **kw: calls.append((a, kw)) or "updated")
    made._refresh_desktop()
    assert calls == [(("1.0.0", Path("/isolated/bin/hz")), {"update_only": True})]
    monkeypatch.setattr(routes.os.path, "lexists", lambda _: False)
    made._refresh_desktop()
    assert len(calls) == 1
    monkeypatch.setattr(routes.platform, "system", lambda: "Linux")
    made._refresh_desktop()
    assert len(calls) == 1

    # An installed tool without an hz entry point must not create an app.
    monkeypatch.setattr(routes.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(routes.os.path, "lexists", lambda _: True)
    monkeypatch.setattr(receipt, "tool_entrypoints", lambda: [SimpleNamespace(name="other")], raising=False)
    made._refresh_desktop()
    assert len(calls) == 1


def test_an_update_that_stays_pending_never_keeps_the_app_from_following(make_kernel, tmp_path, monkeypatch):
    """After one failed try the app was fetched again only while nothing else waited: for days, or for good."""
    from heinzel import HeinzelError
    from heinzel.heads import _desktop_ahead, _desktop_installation

    class Nothing(Plugins):
        def newer_releases(self, timeout):
            return {}

    made, clock, calls, kernel = updater(make_kernel, tmp_path, outcome=HeinzelError("it does not install"))
    monkeypatch.setattr(kernel.resolve(Installation), "tool_entrypoints", lambda: [Path("/isolated/hz")], raising=False)
    monkeypatch.setattr(routes.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(routes, "desktop_isolated", lambda: False)
    monkeypatch.setattr(routes.os.path, "lexists", lambda _: True)
    monkeypatch.setattr(
        routes, "desktop_app_here", lambda: SimpleNamespace(path="/x.app", version="0.9.0", variant="native")
    )
    monkeypatch.setattr(_desktop_installation, "install_desktop", lambda *_a, **_kw: "deferred")
    network, here, tries = [False], [False], []

    def fetch(_self, _version, _now):
        tries.append(clock.now)
        if not network[0]:
            raise HeinzelError("no network")  # noqa: EM101, TRY003 - a stand-in
        here[0] = True

    monkeypatch.setattr(_desktop_ahead.AppAhead, "fetch", fetch)
    monkeypatch.setattr(_desktop_ahead._desktop_kept, "ready", lambda *_: here[0])
    kernel.bind(ReleaseSource, Releases("1.0.0"))
    kernel.bind(PluginReleases, Nothing())
    made._next_check = clock.now
    made.tick()
    assert len(tries) == 1
    kernel.bind(PluginReleases, Plugins())
    for _ in range(2 * 24 * 3):  # three days of half hours
        advance(made, clock, 30 * 60)
    assert calls["update"] >= 1
    assert made.plan.plugins  # it is still pending
    assert made.app_waits()[0] == "no network"
    assert 24 <= len(tries) <= 1 + 2 * 24 * 3  # it goes on, at most every half hour
    network[0] = True
    for _ in range(12):
        advance(made, clock, 30 * 60)
    assert here[0]
    assert made.app_waits() is None


def test_disposable_web_refresh_skips_the_desktop_receipt(make_kernel, tmp_path, monkeypatch):
    made, _, _, _ = updater(make_kernel, tmp_path)
    monkeypatch.setattr(routes.platform, "system", lambda: "Darwin")
    monkeypatch.setenv("HZ_DESKTOP_ISOLATED", "1")
    monkeypatch.setattr(routes.os.path, "lexists", lambda _: pytest.fail("desktop receipt must not be checked"))

    made._refresh_desktop()


def test_plugin_repair_restarts_only_after_success_and_contains_restart_errors(caplog):
    from contextlib import nullcontext

    from heinzel import HeinzelError

    operation = SimpleNamespace(name=auto.REPAIR_OPERATION[1], func=lambda: None)
    record = SimpleNamespace(qualname=auto.REPAIR_OPERATION[0])

    class Kernel:
        available_now = True
        result = SimpleNamespace(needs=["missing"], message="installed", restart_required=True)

        def lets(self, _kind):
            return [(record, operation)]

        def available(self, _func):
            return self.available_now

        def resolve(self, _kind):
            return SimpleNamespace(local=lambda _name: nullcontext())

        def invoke(self, _operation, **kwargs):
            assert kwargs == {"automatic": True}
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

    kernel = Kernel()
    made = AutoUpdater.__new__(AutoUpdater)
    made._kernel = kernel
    calls = []
    made._restart = lambda: calls.append("restart")
    made._repair_plugins()
    assert calls == ["restart"]
    kernel.result = HeinzelError("busy")
    made._repair_plugins()
    assert calls == ["restart"]
    kernel.available_now = False
    made._repair_plugins()
    assert calls == ["restart"]
    kernel.available_now = True
    kernel.result = SimpleNamespace(needs=[], restart_required=True)

    def failed_restart():
        message = "restart failed"
        raise RuntimeError(message)

    made._restart = failed_restart
    made._repair_plugins()
    assert any(str(getattr(record, "error", "")).startswith("RuntimeError at ") for record in caplog.records)


def test_announced_update_forwards_exact_versions_and_recovery_handles_failure(caplog):
    from contextlib import nullcontext

    operation = SimpleNamespace(name=auto.UPDATE_OPERATION)
    record = SimpleNamespace(qualname=auto.UPDATE_MODULE)

    class Kernel:
        def __init__(self):
            self.calls = []
            self.broken = False

        def lets(self, _kind):
            return [(record, operation)]

        def resolve(self, _kind):
            return SimpleNamespace(local=lambda _name: nullcontext())

        def invoke(self, _operation, **kwargs):
            self.calls.append(kwargs)
            if self.broken:
                message = "recovery failed"
                raise RuntimeError(message)
            return "installed"

    kernel = Kernel()
    made = AutoUpdater.__new__(AutoUpdater)
    made._kernel = kernel
    news = {
        "core": "2.0",
        "plugins": {"heinzel-example": "3.0"},
        "commit": "abc",
        "plugin_commits": {"heinzel-example": "def"},
        "plugin_cutoffs": {"heinzel-example": "2026-12-13T09:00:00+00:00"},
    }
    assert made._update(news) == "installed"
    assert kernel.calls == [
        {
            "core": "2.0",
            "plugins": ["heinzel-example==3.0"],
            "commit": "abc",
            "plugin_commits": ["heinzel-example@def"],
            "plugin_cutoffs": ["heinzel-example@2026-12-13T09:00:00+00:00"],
        }
    ]
    operation.name = auto.RECOVER_OPERATION
    kernel.broken = True
    made._recover_with_lock()
    assert "finishing an interrupted automatic update failed" in caplog.text
    operation.name = "unrelated"
    with pytest.raises(RuntimeError, match="system module is off"):
        made._update(news)


def test_unreadable_plugin_receipt_is_reported_and_not_interpreted_as_safe(make_kernel, tmp_path):
    made, _, _, kernel = updater(make_kernel, tmp_path)
    receipt = kernel.resolve(Installation)

    def unreadable():
        message = "receipt unavailable"
        raise OSError(message)

    receipt.plugin_pins = unreadable
    assert made.by_hand() == ["the plugins (the uv receipt can't be read)"]
    assert made.holds() == []


def test_update_loop_logs_failed_tick_and_continues_without_starting_a_thread(make_kernel, tmp_path, caplog):
    made, _, _, _ = updater(make_kernel, tmp_path)

    class Stop:
        calls = 0

        def wait(self, seconds):
            assert seconds == auto.STEP_SECONDS
            self.calls += 1
            return self.calls > 1

    def broken_tick():
        message = "tick failed"
        raise RuntimeError(message)

    made._stop = Stop()
    made.tick = broken_tick
    made._run()
    assert made._stop.calls == 2
    assert "automatic update step failed" in caplog.text


def test_manual_recheck_when_auto_updates_are_off_still_checks_core_but_is_throttled(
    make_kernel, tmp_path, monkeypatch
):
    made, clock, _, _ = updater(make_kernel, tmp_path, on=False)
    calls = []

    class Cache:
        error = None

        def __init__(self, _path):
            pass

        def refresh(self, source, timeout):
            calls.append((source, timeout))

    monkeypatch.setattr(auto, "ReleaseCache", Cache)
    first = made.recheck()
    assert first.core_checked is True
    assert first.plugins_checked is False
    assert len(calls) == 1
    made.recheck()
    assert len(calls) == 1
    clock.now += timedelta(seconds=59)
    made.recheck()
    assert len(calls) == 1
    clock.now += timedelta(seconds=1)
    made.recheck()
    assert len(calls) == 2


def test_check_now_endpoint_looks_at_most_once_a_minute_even_when_asked_at_once(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    assert timedelta(seconds=60) <= auto.RECHECK_GAP
    looks: list[datetime] = []
    inside, release = threading.Event(), threading.Event()

    def check(now):
        looks.append(now)
        inside.set()
        assert release.wait(scaled(5))
        made._looked = (now, True, True)
        return True

    made.check = check
    app = FastAPI()
    routes.add_auto_update(app, made)
    client = TestClient(app)
    answers: list[int] = []
    first = threading.Thread(target=lambda: answers.append(client.post("/auto-update/check").status_code))
    first.start()
    assert inside.wait(scaled(5))
    # A second press while the first look runs waits for it and shares it; it never starts its own.
    second = threading.Thread(target=lambda: answers.append(client.post("/auto-update/check").status_code))
    second.start()
    second.join(scaled(0.2))
    release.set()
    first.join(scaled(5))
    second.join(scaled(5))
    assert answers == [200, 200]
    assert len(looks) == 1
    clock.now += timedelta(seconds=30)
    assert client.post("/auto-update/check").status_code == 200
    assert len(looks) == 1
    clock.now += timedelta(seconds=30)
    assert client.post("/auto-update/check").status_code == 200
    assert len(looks) == 2


# A release installed under a running server (bead: the 0.9.52 auto-update that never applied) ------------------------


class Installed(Receipt):
    """A receipt whose installed hz is `version`, as `hz system update` or another server left it."""

    def __init__(self, pin, prefix, version):
        super().__init__(pin, prefix)
        self.version = version

    def installed_core_version(self):
        if isinstance(self.version, Exception):
            raise self.version
        return self.version


def installed_under(kernel, tmp_path, version):
    kernel.bind(
        Installation,
        Installed(CorePin("release", "heinzel", ref="v0.1.0", git="https://github.com/org/heinzel"), tmp_path, version),
    )


def test_a_server_outdated_by_another_update_restarts_into_it_instead_of_failing(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    installed_under(kernel, tmp_path, "9.9.9")
    advance(made, clock, 5 * 60)
    assert calls == {"restart": 1, "update": 0}
    status = made.status()
    assert (status.message, status.core, status.phase) == (None, None, "idle")  # no failure holds other servers off
    advance(made, clock, 60 * 60)
    assert calls == {"restart": 1, "update": 0}  # asked once; the restart replaces this process


def test_a_check_verifies_the_installed_hz_anew_only_to_restart_into_it(make_kernel, tmp_path, monkeypatch):
    """The verification reads thousands of files, and on Dev there is a check every minute."""
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    installed_under(kernel, tmp_path, "9.9.9")
    asked, verified = [], []
    monkeypatch.setattr(Installed, "checked_core_version", lambda _self: asked.append(1) or found[0])
    monkeypatch.setattr(Installed, "installed_core_version", lambda _self: verified.append(1) or found[1])
    found = ("1.0.0", "9.9.9")
    assert not made._load_installed(clock.now)
    assert (len(asked), len(verified)) == (1, 0)
    found = ("9.9.9", "1.0.0")
    assert not made._load_installed(clock.now)  # what the verification says counts
    assert (len(asked), len(verified), calls["restart"]) == (2, 1, 0)
    found = ("9.9.9", "9.9.9")
    assert made._load_installed(clock.now)
    assert (len(asked), len(verified), calls["restart"]) == (3, 2, 1)


def test_the_restart_into_the_installed_hz_waits_for_work_and_retries_a_failed_restart(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    installed_under(kernel, tmp_path, "9.9.9")
    made._activity.enter()
    advance(made, clock, 5 * 60)
    assert calls == {"restart": 0, "update": 0}
    made._activity.leave()
    attempts: list[int] = []

    def refused():
        attempts.append(1)
        if len(attempts) == 1:
            msg = "An installation change requires completion"
            raise auto.HeinzelError(msg)

    made._restart = refused
    advance(made, clock, 60)
    assert attempts == [1]
    assert made.status().message is None
    advance(made, clock, 60)
    assert attempts == [1, 1]
    assert calls["update"] == 0


@pytest.fixture
def replaced(make_kernel, tmp_path, monkeypatch):
    """A server with automatic updates off, whose files another process just replaced by 9.9.9; one that has failed
    on them. It comes with the background thread's own loop, a step each second."""
    made, clock, calls, kernel = updater(make_kernel, tmp_path, on=False)
    installed_under(kernel, tmp_path, "9.9.9")
    another = _replaced_files.Files(None, ("heinzel-1.0.0.dist-info",))
    monkeypatch.setattr(_replaced_files, "_started_with", another)
    monkeypatch.setattr(_replaced_files, "_noticed", threading.Event())
    monkeypatch.setattr(_replaced_files, "_words", _replaced_files.UPDATING)

    def run(seconds):
        steps = iter(range(seconds + 1))

        def wait(_seconds):
            clock.now += timedelta(seconds=1)
            return next(steps) == seconds

        monkeypatch.setattr(made, "_stop", SimpleNamespace(wait=wait, is_set=lambda: False))
        made._run()

    return SimpleNamespace(made=made, calls=calls, kernel=kernel, run=run, answer=lambda: str(RestartingError()))


def test_a_server_that_failed_on_replaced_files_restarts_at_once(replaced):
    """Not at the next check, half an hour away, and with automatic updates off too: nothing is installed."""
    replaced.run(2)
    assert replaced.calls["restart"] == 0
    _replaced_files._noticed.set()
    replaced.made._activity.enter()
    replaced.run(2)
    assert replaced.calls["restart"] == 0  # work comes first
    replaced.made._activity.leave()
    replaced.run(60)
    assert replaced.calls == {"restart": 1, "update": 0}


def test_a_step_of_the_updater_that_needs_a_missing_file_leads_to_the_restart_too(replaced, monkeypatch):
    """Nobody has asked for anything. The updater's thread went on once a second, or ended with the log's own error."""
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    steps = []

    def tick():
        steps.append(1)
        raise ImportError(name="heinzel.modules.system.updater._later")

    monkeypatch.setattr(replaced.made, "tick", tick)
    replaced.run(3)
    assert (steps, replaced.calls["restart"]) == ([1], 1)


def test_a_server_stays_while_the_installed_hz_does_not_start_and_says_what_to_run(replaced, caplog):
    tries = []

    def refused():
        tries.append(1)
        raise RestartingError

    replaced.made._restart = refused
    _replaced_files._noticed.set()
    replaced.run(9 * 60)
    assert len(tries) == 13 + 7  # every five seconds for a minute, then every minute
    assert replaced.answer() == "Heinzelmännchen is being updated. Try again in a moment."
    assert replaced.made.status().message is None
    replaced.run(2 * 60)
    status = replaced.made.status()
    assert status.message == status.last_failure.reason == replaced.answer()
    assert "did not finish. Run this in a terminal: uvx --from heinzel@latest hz-install" in status.message
    assert [r.levelname for r in caplog.records if getattr(r, "outcome", "") == "stuck"] == ["ERROR"]  # once
    replaced.made.dismiss()
    assert replaced.made.status().message is None  # read in every window; Settings goes on saying it
    assert "Run this" in replaced.made.status().last_failure.reason

    replaced.made._restart = lambda: replaced.calls.update(restart=1)  # repaired: it restarts by itself
    replaced.run(60)
    assert replaced.calls == {"restart": 1, "update": 0}


def test_an_hz_that_is_only_slow_to_start_is_tried_again_and_nobody_is_told_to_repair_it(replaced):
    tries = []

    def slow():
        tries.append(1)
        raise StillStartingError

    replaced.made._restart = slow
    _replaced_files._noticed.set()
    replaced.run(15 * 60)
    assert 20 < len(tries) < 30  # every few seconds, then once a minute; each takes its time itself
    assert (replaced.made.status().message, replaced.made.status().last_failure) == (None, None)
    assert replaced.answer() == _replaced_files.UPDATING


@pytest.mark.parametrize("checks", [True, False])
def test_an_hz_that_hangs_at_its_start_is_reported_with_what_is_newer(replaced, monkeypatch, checks):
    """Three days in the planner: never taken, nobody told, and no other release was looked for (S13)."""
    given, settings = [], replaced.made._read_settings()
    source = SimpleNamespace(asked=0, latest="9.9.9")

    def latest_version(_timeout):
        source.asked += 1
        return source.latest

    def hangs(command, **options):
        given.append(options["timeout"])
        replaced.made._clock.now += timedelta(seconds=options["timeout"])
        raise subprocess.TimeoutExpired(command, options["timeout"])

    source.latest_version = latest_version
    replaced.kernel.bind(ReleaseSource, source)
    monkeypatch.setattr(replaced.made, "_read_settings", lambda: settings.model_copy(update={"update_check": checks}))
    monkeypatch.setattr(subprocess, "run", hangs)
    monkeypatch.setattr(_start_check, "_limit", _start_check.TIME_LIMIT)
    monkeypatch.setattr(_start_check, "_full", (None, 0), raising=False)
    replaced.made._restart = _start_check.require
    _replaced_files._noticed.set()
    while len(given) < 6:
        assert replaced.made.status().message is None
        replaced.run(1)
    assert given == [60, 120, 240, 480, 900, 900]
    while len(given) < 7:
        replaced.run(1)
    assert replaced.made.status().message.startswith("An update of Heinzelmännchen did not finish. Run this")
    replaced.made.dismiss()
    ReleaseCache(replaced.kernel.settings.cache_dir).path.unlink(missing_ok=True)  # half an hour later
    source.latest = "9.9.10"
    replaced.run(3 * 60)
    status = replaced.made.status()
    assert ("hz 9.9.10 is out, which is newer. Run this in a terminal: uvx" in (status.message or "")) is checks
    assert source.asked == (2 if checks else 0)


FOREIGN = "https://mira@example.com/private?token=s3cret refused it"


def test_the_updaters_log_never_quotes_somebody_elses_error(make_kernel, tmp_path, caplog, monkeypatch):
    """An error of a library or a server carries its words: an address, a title, a token (S26)."""
    caplog.set_level(logging.INFO)
    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=ValueError(FOREIGN))
    advance(made, clock, 10 * 60)  # it finds news and counts down
    advance(made, clock, 60)  # it fails to install

    def fails(*_args):
        raise ValueError(FOREIGN)

    monkeypatch.setattr(made, "_core_news", fails)
    monkeypatch.setattr(made, "_check_plugins", fails)
    made.check(clock.now)
    core = object.__new__(_update_core.UpdateCore)
    core._releases = SimpleNamespace(requires_python=fails)
    core.needed_python("9.9.9")
    named = {"update.auto.apply_failed", "update.auto.check", "update.python.unknown"}
    said = [(r.event, r.error) for r in caplog.records if getattr(r, "event", None) in named and hasattr(r, "error")]
    assert {event for event, _ in said} == named
    assert all(error.startswith("ValueError at ") or error == "ValueError" for _, error in said), said


def test_the_release_side_of_the_log_never_quotes_somebody_elses_error_either(tmp_path, caplog):
    """The four lines that S26 left (S30)."""
    caplog.set_level(logging.DEBUG)
    now = datetime(2026, 12, 23, 9, tzinfo=UTC)

    def fails(*_args, **_kwargs):
        raise ValueError(FOREIGN)

    young = SimpleNamespace(version="9.9.9rc2", sha256="a" * 64, published_at=now)
    source = SimpleNamespace(release_facts=fails, release_wheel=fails, tag_commit=fails, older_release=fails)
    source.dev_release = lambda _timeout: young
    settings = Settings(cache_dir=tmp_path, update_channel="dev", auto_update_min_age_hours=6)
    kernel = SimpleNamespace(resolve=lambda _port: source, settings=settings)
    news = {"core": "9.9.9", "commit": "b" * 40, "plugins": {"heinzel-clock": "2.0.0"}}
    _schedule_release.core_tag_moved(kernel, news, "1.0.0", lambda: True)
    _schedule_release.core_wheel_changed(kernel, news | {"digest": "a" * 64}, "1.0.0", early=True)
    _schedule_release.plugin_tag_moved(kernel, news | {"plugin_commits": {"heinzel-clock": "c" * 40}})
    _schedule_early.check_early_core(kernel, settings, now, "1.0.0", Plan(), logging.getLogger("heinzel.web"))
    names = ("updater.schedule.tag_unknown", "updater.schedule.wheel_unknown", "update.auto.older")
    said = [(r.event, r.error) for r in caplog.records if getattr(r, "event", None) in names]
    assert [event for event, _ in said] == [names[0], names[1], names[0], names[2]]
    assert all(error.startswith("ValueError at ") for _, error in said), said


def test_the_updaters_log_keeps_hzs_own_words(make_kernel, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=auto.HeinzelError("The tool changed meanwhile."))
    advance(made, clock, 10 * 60)
    advance(made, clock, 60)
    [failed] = [r for r in caplog.records if getattr(r, "event", None) == "update.auto.apply_failed"]
    assert failed.error == "The tool changed meanwhile."


def test_a_clock_that_was_ahead_does_not_keep_the_server_from_trying_again(replaced):
    def refused():
        raise RestartingError

    replaced.made._restart = refused
    _replaced_files._noticed.set()
    replaced.made._clock.now += timedelta(hours=3)
    replaced.run(5)
    replaced.made._clock.now -= timedelta(hours=3)
    replaced.made._restart = lambda: replaced.calls.update(restart=1)
    replaced.run(5)
    assert replaced.calls["restart"] == 1


def test_an_unreadable_installation_counts_as_one_that_does_not_start(replaced, tmp_path):
    installed_under(replaced.kernel, tmp_path, auto.HeinzelError("no metadata"))  # uv was stopped halfway
    _replaced_files._noticed.set()
    replaced.run(11 * 60)
    assert replaced.calls["restart"] == 0
    assert "Run this in a terminal" in replaced.made.status().last_failure.reason


def test_the_earlier_files_coming_back_end_it_without_a_restart(replaced, tmp_path, monkeypatch):
    installed_under(replaced.kernel, tmp_path, auto.HeinzelError("no metadata"))
    _replaced_files._noticed.set()
    replaced.run(11 * 60)
    installed_under(replaced.kernel, tmp_path, "1.0.0")
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.files())
    replaced.run(60)
    assert replaced.made.status().last_failure is None
    assert (replaced.calls["restart"], _replaced_files.noticed()) == (0, False)


def test_no_restart_in_front_of_a_meeting_countdown(replaced):
    asked = []
    replaced.made.meeting = lambda wait: asked.append(wait) or True
    replaced.run(120)
    assert asked == []  # nothing waits for a restart: the calendar is not read for it
    _replaced_files._noticed.set()
    replaced.run(300)
    assert replaced.calls["restart"] == 0
    assert len(asked) <= 17  # every few seconds in the first minute, then once a minute
    assert "restarts after the meeting countdown" in replaced.answer()
    replaced.made.meeting = lambda _wait: False
    replaced.run(60)
    assert replaced.calls["restart"] == 1


def test_a_calendar_that_is_slow_to_answer_first_costs_seconds_not_a_minute(replaced):
    """Until its first answer nobody knows whether a meeting is on, so the restart waits (`MeetingHold`)."""
    answers = iter([True, True])
    replaced.made.meeting = lambda _wait: next(answers, False)
    _replaced_files._noticed.set()
    replaced.run(15)
    assert replaced.calls["restart"] == 1


def test_an_automatic_update_which_ends_in_a_restart_waits_for_a_meeting_countdown_too(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    made.meeting = lambda _wait: True
    advance(made, clock, 5 * 60)
    assert made.status().phase == "waiting"
    made.meeting = lambda _wait: False
    advance(made, clock, 1)
    assert made.status().phase == "countdown"
    made.meeting = lambda _wait: True  # one came up meanwhile
    advance(made, clock, 60)
    assert (made.status().phase, calls["update"]) == ("waiting", 0)


def test_the_calendar_is_read_only_when_a_countdown_could_open(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    asked = []
    made.meeting = lambda wait: asked.append(wait) or False
    advance(made, clock, 5 * 60)
    assert asked
    made.postpone()  # it waits, for hours maybe
    asked.clear()
    advance(made, clock, 5 * 60)
    assert (made.status().phase, asked) == ("waiting", [])


def test_a_server_that_cannot_restart_itself_says_nothing_about_a_stuck_update(replaced):
    replaced.made._restart = None
    _replaced_files._noticed.set()
    replaced.run(11 * 60)
    assert replaced.made.status().last_failure is None


def test_an_update_that_took_until_a_meeting_countdown_restarts_after_it(make_kernel, tmp_path, monkeypatch):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    seen = []

    def meeting(_wait):
        """None as the countdown opens and runs; one from the moment the update has installed, for two looks."""
        if calls["update"]:
            seen.append(calls["restart"])
        return 0 < len(seen) <= 2

    made.meeting = meeting
    monkeypatch.setattr(made, "_stop", SimpleNamespace(wait=lambda _seconds: False, is_set=lambda: False))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert (seen[:3], calls) == ([0, 0, 0], {"restart": 1, "update": 1})


def test_a_server_that_ends_during_a_meeting_countdown_does_not_restart(make_kernel, tmp_path, monkeypatch):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    made.meeting = lambda _wait: calls["update"] > 0
    monkeypatch.setattr(made, "_stop", SimpleNamespace(wait=lambda _seconds: True, is_set=lambda: True))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 1}


def test_the_web_app_gives_its_updater_the_hold_of_the_mac_apps_update(make_kernel, tmp_path):
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache")
    app = web.build(make_kernel(builtins=True, settings_=settings), port=8000, token=TOKEN, static=None)
    assert isinstance(app.state.auto_update.meeting, MeetingHold)


def test_an_install_under_the_server_during_the_countdown_restarts_instead_of_applying(make_kernel, tmp_path):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)
    assert made.status().phase == "countdown"
    installed_under(kernel, tmp_path, "9.9.9")  # the footer of another window installed it meanwhile
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 0}
    assert made.status().message is None


def test_the_same_or_an_unreadable_installed_version_keeps_the_normal_update(make_kernel, tmp_path):
    for version in ["1.0.0", auto.HeinzelError("unreadable metadata")]:
        made, clock, calls, kernel = updater(make_kernel, tmp_path / type(version).__name__)
        installed_under(kernel, tmp_path, version)
        advance(made, clock, 5 * 60)
        advance(made, clock, 30)
        assert calls == {"restart": 1, "update": 1}


@pytest.mark.parametrize(
    ("message", "kept"),
    [
        ("hz is up to date: 0.9.66, updated automatically.", None),
        ("hz is up to date: 0.9.67, updated automatically.", "hz is up to date: 0.9.67, updated automatically."),
        ("A plugin needs your choice.", "A plugin needs your choice."),
    ],
)
def test_a_server_start_drops_a_success_notice_that_names_another_version(message, kept):
    plan = Plan(message=message)
    auto_plan.settle(plan, "0.9.67", datetime(2026, 12, 5, tzinfo=UTC))
    assert plan.message == kept


def test_the_success_notice_is_the_one_settling_recognises():
    plan = Plan(message=auto_plan.success_message("1.0.0"))
    auto_plan.settle(plan, "1.0.1", datetime(2026, 12, 5, tzinfo=UTC))
    assert plan.message is None


# Another installation change holds the tool ---------------------------------------------------------------------------


def test_an_update_another_change_met_tries_again_in_minutes_without_a_failure(make_kernel, tmp_path):
    outcomes: list[object] = [busy_rules.InstallationBusyError("Another installation change requires recovery.")]
    made, clock, calls, _ = updater(make_kernel, tmp_path)

    def update(news):
        calls["update"] += 1
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    made._run_update = update
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 1}
    status = made.status()
    assert (status.message, status.last_failure) == (None, None)  # nothing for the person: it was not a failure
    assert (made.plan.retry_at, made.plan.failed_at) == (None, None)
    assert made.plan.window_at == clock.now + timedelta(minutes=5)
    outcomes.append(Result(updated=True, after="9.9.9"))
    advance(made, clock, 4 * 60)
    assert calls["update"] == 1
    advance(made, clock, 60)  # the window is back: a fresh countdown
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 2}


def test_a_gate_of_another_change_holds_the_countdown_until_it_is_gone(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    gate = tmp_path / "state" / "daemon" / "mutation-pending.json"
    gate.parent.mkdir(parents=True)
    gate.write_text("{}")
    advance(made, clock, 5 * 60)
    for _ in range(10):
        advance(made, clock, 60)
    assert calls == {"restart": 0, "update": 0}
    assert busy_rules.BUSY in made.waiting_for()
    assert made.status().message is None
    gate.unlink()
    advance(made, clock, 1)
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 1}


def test_a_gate_older_than_the_limit_no_longer_holds_and_its_refusal_is_reported(make_kernel, tmp_path):
    busy = busy_rules.InstallationBusyError("Another installation change requires recovery before an automatic update.")
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=busy)
    gate = tmp_path / "state" / "daemon" / "mutation-pending.json"
    gate.parent.mkdir(parents=True)
    gate.write_text("{}")
    advance(made, clock, 5 * 60)
    assert calls["update"] == 0
    clock.now += busy_rules.BUSY_LIMIT
    advance(made, clock, 1)
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert made.plan.retry_at == made.plan.failed_at + timedelta(hours=6)
    assert "requires recovery" in (made.status().message or "")


def test_an_update_met_by_changes_for_longer_than_the_limit_is_a_failure(make_kernel, tmp_path):
    busy = busy_rules.InstallationBusyError(
        "This update couldn't start within 15 minutes because another update was running."
    )
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=busy)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.plan.failed_at is None
    while made.plan.failed_at is None and calls["update"] < 100:
        advance(made, clock, 5 * 60)
        advance(made, clock, 30)
    assert made.plan.failed_at is not None
    assert calls["update"] > 2  # minutes apart, not six hours apart, until the limit
    assert made.plan.retry_at == made.plan.failed_at + timedelta(hours=6)


@pytest.mark.parametrize(
    ("now", "words"),
    [
        (None, "its files are no longer the ones of its GitHub Release"),
        (START + timedelta(minutes=1), "its files are no longer the ones of its GitHub Release"),
        (OSError("offline"), "The automatic update didn't work"),  # as an unreadable tag: tried again later
    ],
)
def test_an_at_once_plugin_whose_release_files_changed_before_installing_installs_nothing(
    make_kernel, tmp_path, now, words
):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, channel="dev")
    plugins = DevPlugins()
    kernel.bind(PluginReleases, plugins)
    advance(made, clock, 5 * 60)
    assert made.plan.plugins == {"heinzel-example": "2.0.0"}
    plugins.released = now  # a file added or a Release asset replaced after the check
    advance(made, clock, 30)
    assert calls["update"] == 0
    said = [*made.plan.held_plugins, made.status().message or ""]
    assert any(words in line for line in said), said


def test_the_plan_keeps_the_cutoff_of_an_at_once_plugin_across_a_restart():
    plan = Plan(plugins={"heinzel-maps": "0.3.0"}, plugin_cutoffs={"heinzel-maps": "2026-12-13T09:00:00+00:00"})
    again = Plan.from_json(json.loads(json.dumps(plan.to_json())), fresh=True)
    assert again.plugin_cutoffs == plan.plugin_cutoffs
