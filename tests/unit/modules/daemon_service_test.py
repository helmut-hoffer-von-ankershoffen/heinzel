"""DaemonService with a fake clock, a fake runner and temporary directories: never the real launchd, systemd or home."""

import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import (
    Check,
    CompiledJobs,
    HeinzelError,
    JobLet,
    Kernel,
    Module,
    Notifications,
    Progress,
    Status,
    __version__,
)
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._idle import Idle
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.daemon._models import Disposition, Wake, unit_dir
from heinzel.modules.system.daemon._runtime import Outcome, lock, within
from heinzel.modules.system.daemon._units import LABEL, launchd_plist
from heinzel.services.install import _installation_continuity
from heinzel.testing import process_hang, scaled
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.fixtures.daemon_manager import record_tool as _record_quiescent_tool

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FIVE_MINUTES = timedelta(minutes=5)
TEN_MINUTES = timedelta(minutes=10)
BERLIN = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 10, 5, 10, 2, tzinfo=BERLIN)


class Clock:
    """Like production's `datetime.now().astimezone()`: a fixed UTC offset, not the zone's rules."""

    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        local = self.now.astimezone(BERLIN)
        offset = local.utcoffset()
        assert offset is not None
        return local.replace(tzinfo=timezone(offset))

    def set(self, hour: int, minute: int = 0, day: int | None = None, month: int | None = None) -> None:
        local = self.now.astimezone(BERLIN)
        self.now = local.replace(
            month=month or local.month, day=day or local.day, hour=hour, minute=minute, tzinfo=BERLIN
        )


class Refuses:
    def __call__(self, command):
        msg = f"ran {command}"
        raise AssertionError(msg)


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def jobs(calls) -> Module:
    module = Module("example", "Jobs for tests.")

    @module.job(schedule="0 * * * *")
    def hourly(kernel: Kernel) -> str:
        """Run every hour."""
        calls.append(f"hourly with {type(kernel).__name__}")
        return "done"

    @module.job(schedule="0 * * * *", catch_up="all", name="every-slot")
    def every_slot() -> None:
        """Run once per hourly slot."""
        calls.append("every-slot")

    @module.job(schedule="0 * * * *", catch_up="skip", name="on-time")
    def on_time() -> None:
        """Run only on time."""
        calls.append("on-time")

    return module


@pytest.fixture
def bin_dir(tmp_path) -> Path:
    path = tmp_path / "bin"
    path.mkdir()
    (path / "hz").touch()
    return path


@pytest.fixture
def make(make_kernel, settings, tmp_path, bin_dir):
    def build(  # noqa: PLR0913 - the seams a test turns, all by keyword
        *modules: Module,
        platform="darwin",
        runner=None,
        clock=None,
        time_limit=within,
        notifier=True,
        session="Aqua",
        install_notifier=None,
        settings_=None,
        profile_config=None,
        mode="tick",
    ) -> DaemonService:
        from heinzel import Progress
        from heinzel.kernel import Installation

        prefix = tmp_path / "tool-store/heinzel"
        installation = (
            _record_quiescent_tool(prefix, bin_dir)
            if not prefix.exists()
            else Installation(Progress(), prefix=prefix, uv="uv")
        )
        selected_runner = runner or Runner(bin_dir)
        service = DaemonService(
            make_kernel(**{m.name: m for m in modules}),
            settings_ or settings,
            # These tests cover the tick (ADR 0020); the resident default has its own (ADR 0169).
            DaemonSettings(unit_dir=tmp_path / "units", mode=mode),
            runner=selected_runner,
            platform=platform,
            uid=lambda: 501,
            clock=clock or Clock(),
            which=lambda name: f"/bin/{name}",
            time_limit=time_limit,
            zone=BERLIN,
            notifier_installed=lambda: notifier,
            desktop_session=lambda: session,
            install_notifier=install_notifier,
            birth_fence=lambda: None,
            process_birth=lambda: None,
            quiescence_installation=installation,
            quiescence_probe=selected_runner.probe
            if isinstance(selected_runner, Runner)
            else lambda cmd: pytest.fail(str(cmd)),
            linux_manager_identity=lambda: (1, 2, 3),
            profile_config=profile_config,
        )
        if isinstance(selected_runner, Runner):
            selected_runner.attach(service)
        return service

    return build


# Installing


@pytest.mark.macos_specific
def test_install_on_macos_writes_and_bootstraps_the_launch_agent(make, bin_dir, tmp_path):
    runner = Runner(bin_dir)
    result = make(runner=runner).install(timedelta(minutes=10))
    plist = tmp_path / "units" / f"{LABEL}.plist"
    assert result.files == {plist: plist.read_text(encoding="utf-8")}
    assert f"<string>{bin_dir / 'hz'}</string>" in plist.read_text(encoding="utf-8")
    assert runner.verbs() == [f"bootstrap gui/501 {plist}"]
    assert result.commands == [["/bin/launchctl", "bootstrap", "gui/501", str(plist)]]
    assert (result.interval_minutes, result.dry_run) == (10, False)


@pytest.mark.parametrize(("platform", "notifier"), [("darwin", False), ("darwin", True), ("linux", False)])
def test_install_hints_at_the_notifier_for_login_items_while_it_is_missing(make, platform, notifier):
    expected = (
        "Install the notifier to show Heinzelmännchen with its icon in Login Items: hz system notify install"
        if platform == "darwin" and not notifier
        else None
    )
    assert make(platform=platform, notifier=notifier).install(timedelta(minutes=10)).hint == expected


def test_install_on_linux_writes_and_enables_the_timer(make, bin_dir, tmp_path):
    runner = Runner(bin_dir)
    make(platform="linux", runner=runner).install(timedelta(minutes=5))
    assert (tmp_path / "units" / "hz-daemon.service").is_file()
    assert "OnCalendar=*:0/5" in (tmp_path / "units" / "hz-daemon.timer").read_text(encoding="utf-8")
    assert runner.verbs() == [
        "--user daemon-reload",
        "--user enable hz-daemon.timer",
        "--user restart hz-daemon.timer",
    ]


def test_install_dry_run_writes_and_loads_nothing(make, bin_dir, tmp_path):
    runner = Runner(bin_dir)
    result = make(runner=runner).install(timedelta(minutes=5), dry_run=True)
    assert result.dry_run
    assert result.commands == []
    assert runner.verbs() == []
    assert not (tmp_path / "units").exists()
    assert "StartCalendarInterval" in next(iter(result.files.values()))


def test_install_refuses_intervals_that_do_not_divide_an_hour(make):
    with pytest.raises(HeinzelError, match="divide an hour"):
        make().install(timedelta(minutes=7))
    with pytest.raises(HeinzelError, match="whole minutes"):
        make().install(timedelta(seconds=90))


def test_install_needs_the_uv_tool_shim(make, bin_dir):
    service = make()
    (bin_dir / "hz").unlink()
    with pytest.raises(HeinzelError, match="selected uv tool cannot be verified"):
        service.install(timedelta(minutes=5))


@pytest.mark.macos_specific
def test_install_reports_failures_of_uv_and_launchctl(make, bin_dir):
    # The selected owned receipt replaces the PATH-resolved uv query.
    assert make(runner=Runner(bin_dir, {"uv": 2})).install(timedelta(minutes=5))
    with pytest.raises(HeinzelError, match="did not complete"):
        make(runner=Runner(bin_dir, {"bootstrap": 5})).install(timedelta(minutes=5))


class Phased:
    """A `Progress` that remembers the steps a head would show, as (id, state) pairs."""

    def __init__(self):
        self.events: list[dict] = []

    def emitter(self):
        return lambda kind, data: self.events.append(dict(data)) if kind == "phase" else None

    @contextmanager
    def task(self, description, total=None):
        yield lambda _amount: None


def progress_of(service) -> Phased:
    phased = Phased()
    service._kernel.bind(Progress, phased)
    return phased


def steps(phased: Phased) -> list[tuple[str, str]]:
    return [(event["id"], event["state"]) for event in phased.events if event["state"] != "pending"]


def test_the_plan_is_told_first_so_a_head_can_count_steps(make, bin_dir):
    service = make(runner=Runner(bin_dir), install_notifier=lambda: None)
    phased = progress_of(service)
    service.install(timedelta(minutes=5))
    assert [event["id"] for event in phased.events[:5]] == ["session", "unit", "load", "verify", "notifier"]
    assert {event["state"] for event in phased.events[:5]} == {"pending"}


def test_restart_tells_its_steps_and_logs_them_as_the_restart(make, bin_dir, caplog):
    service = make(runner=Runner(bin_dir), install_notifier=lambda: None)
    service.install(timedelta(minutes=5))
    phased = progress_of(service)
    caplog.set_level("INFO", logger="heinzel.operation")
    assert service.restart().restarted is True
    assert [event["id"] for event in phased.events[:4]] == ["session", "unit", "load", "verify"]
    assert ("verify", "done") in steps(phased)
    outcomes = [
        r
        for r in caplog.records
        if r.name == "heinzel.operation"
        and r.getMessage() == "operation.step.outcome"
        and r.operation == "system.daemon.restart"
    ]
    assert "verify" in [r.step for r in outcomes if r.outcome == "done"]


def test_restarting_a_daemon_that_is_not_installed_tells_no_steps(make):
    service = make(runner=Refuses())
    phased = progress_of(service)
    assert service.restart().restarted is False
    assert phased.events == []


def test_install_tells_each_real_step_in_order(make, bin_dir):
    service = make(runner=Runner(bin_dir), install_notifier=lambda: None)
    phased = progress_of(service)
    service.install(timedelta(minutes=5))
    assert steps(phased) == [
        ("session", "running"),
        ("session", "done"),
        ("unit", "running"),
        ("unit", "done"),
        ("load", "running"),
        ("load", "done"),
        ("verify", "running"),
        ("verify", "done"),
        ("notifier", "running"),
        ("notifier", "done"),
    ]


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_install_leaves_out_the_notifier_step_without_one_and_off_macos(make, bin_dir, platform):
    service = make(platform=platform, runner=Runner(bin_dir))
    phased = progress_of(service)
    service.install(timedelta(minutes=5))
    assert "notifier" not in {event["id"] for event in phased.events}


@pytest.mark.macos_specific
def test_a_notifier_problem_is_a_warning_and_the_daemon_stays_installed(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir), install_notifier=lambda: "Xcode tools are missing")
    phased = progress_of(service)
    service.install(timedelta(minutes=5))
    assert steps(phased)[-1] == ("notifier", "warn")
    assert phased.events[-1]["detail"] == "Xcode tools are missing"
    assert (tmp_path / "units" / f"{LABEL}.plist").exists()


@pytest.mark.macos_specific
def test_a_notifier_that_raises_is_a_warning_and_the_daemon_stays_installed(make, bin_dir, tmp_path):
    def refuses() -> str | None:
        msg = "The notifier build was refused"
        raise HeinzelError(msg)

    service = make(runner=Runner(bin_dir), install_notifier=refuses)
    phased = progress_of(service)
    service.install(timedelta(minutes=5))
    assert steps(phased)[-1] == ("notifier", "warn")
    assert phased.events[-1]["detail"] == "The notifier build was refused"
    assert (tmp_path / "units" / f"{LABEL}.plist").exists()


def test_install_outside_the_desktop_session_changes_nothing_and_says_why(make, bin_dir, tmp_path):
    runner = Runner(bin_dir)
    service = make(runner=runner, session="Background")
    phased = progress_of(service)
    with pytest.raises(HeinzelError, match=r"desktop session.*'Background'.*Nothing was changed"):
        service.install(FIVE_MINUTES)
    assert steps(phased) == [("session", "running"), ("session", "failed")]
    assert runner.verbs() == []
    assert not (tmp_path / "units").exists()
    unknown = make(runner=runner, session=None)
    with pytest.raises(HeinzelError, match="doesn't say"):
        unknown.install(FIVE_MINUTES)


def test_a_failed_load_removes_the_unit_again_so_nothing_starts_at_login(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir, {"bootstrap": 5}))
    phased = progress_of(service)
    with pytest.raises(HeinzelError, match="previous files and activation were verified restored"):
        service.install(FIVE_MINUTES)
    assert not (tmp_path / "units" / f"{LABEL}.plist").exists()
    assert steps(phased)[-1] == ("load", "failed")


def test_a_unit_the_manager_does_not_list_as_loaded_is_a_failure(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir, {"print": 113}))
    phased = progress_of(service)
    with pytest.raises(HeinzelError, match="did not complete"):
        service.install(FIVE_MINUTES)
    assert steps(phased)[-1] == ("verify", "failed")
    assert not (tmp_path / "units" / f"{LABEL}.plist").exists()


def test_a_failed_reinstall_puts_back_the_unit_that_was_there(make, bin_dir, tmp_path):
    make(runner=Runner(bin_dir)).install(FIVE_MINUTES)
    plist = tmp_path / "units" / f"{LABEL}.plist"
    before = plist.read_text(encoding="utf-8")
    failing = make(runner=Runner(bin_dir, {"bootstrap": 5}))
    with pytest.raises(HeinzelError, match="Recovery is uncertain"):
        failing.install(TEN_MINUTES)
    assert plist.read_text(encoding="utf-8") == before


def test_uninstall_tells_its_steps(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    phased = progress_of(service)
    service.uninstall()
    assert steps(phased) == [("unload", "running"), ("unload", "done"), ("remove", "running"), ("remove", "done")]


def test_install_needs_a_supported_platform_and_its_tools(make, make_kernel, settings, tmp_path, bin_dir):
    with pytest.raises(HeinzelError, match="not win32"):
        make(platform="win32").install(timedelta(minutes=5))
    service = DaemonService(
        make_kernel(), settings, DaemonSettings(unit_dir=tmp_path), runner=Runner(bin_dir), which=lambda _: None
    )
    with pytest.raises(HeinzelError, match="verified uv tool installation"):
        service.install(timedelta(minutes=5))


def test_uninstall_without_an_installation_does_nothing(make):
    result = make(runner=Refuses()).uninstall()
    assert (result.removed, result.commands) == ([], [])


@pytest.mark.parametrize(
    ("platform", "verbs"),
    [
        ("darwin", [f"bootout gui/501/{LABEL}"]),
        ("linux", ["--user disable --now hz-daemon.timer", "--user daemon-reload"]),
    ],
)
def test_uninstall_unloads_and_removes_the_unit(make, bin_dir, tmp_path, platform, verbs):
    make(platform=platform).install(timedelta(minutes=5))
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    result = service.uninstall()
    assert runner.verbs() == verbs
    assert result.removed
    assert not any((tmp_path / "units").iterdir())
    assert service.status().interval_minutes is None


# Inspecting


def test_status_of_an_uninstalled_daemon_runs_no_command(make):
    service = make(runner=Refuses())
    status = service.status()
    assert (status.installed, status.loaded, status.paused, status.last_tick, status.failing) == (
        False,
        False,
        False,
        None,
        [],
    )
    assert service.health() == [Check(name="daemon", status=Status.UP, detail=status_detail(service))]


def status_detail(service: DaemonService) -> str:
    return service.health()[0].detail


def test_health_of_a_loaded_daemon_that_ticks(make, jobs):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.install(timedelta(minutes=5))
    service.tick()
    status = service.status()
    assert (status.installed, status.loaded, status.interval_minutes, status.jobs) == (True, True, 5, 3)
    assert status.last_tick == T0
    assert [(c.name, c.status) for c in service.health()] == [("daemon", Status.UP), ("last tick", Status.UP)]


def test_a_paused_service_is_not_called_one_that_runs_no_jobs(make, jobs, monkeypatch):
    """On purpose no job runs: the restart, which the page offers for a service that stands still, changes nothing."""
    monkeypatch.setattr(
        "heinzel.modules.system.daemon._service.idle", lambda *_a, **_k: Idle(9, "it stands", "restart")
    )
    service = make(jobs)
    service.install(timedelta(minutes=5))
    assert service.status().idle == "no job has run for 9 minutes: it stands"
    service.pause()
    assert (service.status().idle, service.status().idle_fix) == (None, None)


def test_a_freshly_installed_daemon_is_healthy_until_it_misses_ticks(make):
    clock = Clock()
    service = make(clock=clock)
    service.install(timedelta(minutes=5))
    assert {c.name: c.status for c in service.health()}["last tick"] is Status.UP
    clock.set(10, 30)
    checks = {c.name: c for c in service.health()}
    assert checks["last tick"].status is Status.DEGRADED
    assert checks["last tick"].detail == "no tick since installation"
    assert service.status().stalled is True  # so the settings offer the restart the finding asks for
    service.pause()
    assert service.status().stalled is False


def test_health_flags_a_unit_that_is_not_loaded(make, bin_dir):
    make().install(timedelta(minutes=5))
    [check] = make(runner=Runner(bin_dir, {"print": 113})).health()
    assert (check.name, check.status) == ("daemon", Status.DEGRADED)


def test_health_explains_a_registered_daemon_whose_program_is_gone(make, bin_dir):
    service = make()
    service.install(timedelta(minutes=5))
    (bin_dir / "hz").unlink()
    (service.state_dir / "install.json").unlink()
    [check, *_] = service.health()
    assert (check.name, check.status) == ("daemon", Status.DEGRADED)
    assert check.fix == "Run `hz system doctor fix`; `--dry-run` shows its plan first"


def test_health_flags_a_daemon_that_stopped_ticking(make, jobs):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.install(timedelta(minutes=5))
    service.tick()
    assert service.status().stalled is False
    clock.set(11)
    assert service.status().stalled is True
    checks = {c.name: c for c in service.health()}
    assert checks["last tick"].status is Status.DEGRADED
    assert "no tick since" in checks["last tick"].detail


def test_health_flags_pause_and_failing_jobs(make, calls):
    broken = Module("broken", "Broken jobs.")

    @broken.job(schedule="0 0 31 2 *")
    def invalid() -> None:
        """Never runs."""

    service = make(broken)
    service.pause()
    checks = {c.name: c.status for c in service.health()}
    assert checks == {"daemon": Status.UP, "paused": Status.DEGRADED, "jobs": Status.DEGRADED}
    paused = next(c for c in service.health() if c.name == "paused")
    assert paused.detail == "paused: no job starts and no reminder comes until you resume it"
    assert service.status().failing == ["broken:invalid"]


def test_one_failed_run_after_a_good_one_does_not_degrade_the_doctor(make):
    """A feed that is unreachable once is a hiccup; the doctor waits for the second failed run in a row."""
    feed = Module("feed", "A feed that is sometimes unreachable.")
    reachable = [True, False, False, True]

    @feed.job(schedule="0 * * * *")
    def watch() -> None:
        """Read the feed."""
        if not reachable.pop(0):
            msg = "feed unreachable"
            raise HeinzelError(msg)

    clock = Clock()
    service = make(feed, clock=clock)
    seen = []
    for hour in (11, 12, 13, 14):
        clock.set(hour, 1)
        assert [run.job for run in service.tick().runs] == ["feed:watch"]
        seen.append((service.status().failing, [c.name for c in service.health() if c.name == "jobs"]))
    assert seen == [([], []), (["feed:watch"], []), (["feed:watch"], ["jobs"]), ([], [])]


def test_status_names_the_jobs_the_doctor_alarms_on(make):
    """`alarming` is the doctor's list: one failure after a good run is calm, the second in a row is not (t3d2)."""
    feed = Module("feed", "A feed that is sometimes unreachable.")
    reachable = [True, False, False]

    @feed.job(schedule="0 * * * *")
    def watch() -> None:
        """Read the feed."""
        if not reachable.pop(0):
            msg = "feed unreachable"
            raise HeinzelError(msg)

    clock = Clock()
    service = make(feed, clock=clock)
    seen = []
    for hour in (11, 12, 13):
        clock.set(hour, 1)
        service.tick()
        seen.append(service.status().alarming)
    assert seen == [[], [], ["feed:watch"]]


def test_one_failed_run_older_than_two_periods_alarms(make):
    """A daily job that failed once is not calm for two days: past two of its periods the failure counts (t3d2)."""
    feed = Module("feed", "A feed that is sometimes unreachable.")
    reachable = [True, False]

    @feed.job(schedule="0 * * * *")
    def watch() -> None:
        """Read the feed."""
        if not reachable.pop(0):
            msg = "feed unreachable"
            raise HeinzelError(msg)

    clock = Clock()
    service = make(feed, clock=clock)
    for hour in (11, 12):
        clock.set(hour, 1)
        service.tick()
    clock.set(13, 30)
    assert service.status().alarming == []
    clock.set(14, 30)
    assert service.status().alarming == ["feed:watch"]
    assert [c.name for c in service.health() if c.name == "jobs"] == ["jobs"]


def test_a_job_whose_first_run_fails_degrades_the_doctor(make):
    broken = Module("broken", "Broken jobs.")

    @broken.job(schedule="0 * * * *")
    def never() -> None:
        """Always fail."""
        msg = "no key"
        raise HeinzelError(msg)

    service = make(broken)
    service.tick()
    [check] = [c for c in service.health() if c.name == "jobs"]
    assert (check.status, check.detail) == (Status.DEGRADED, "failing: broken:never")


def test_a_failed_run_is_reported_when_its_chain_cannot_be_read(make, monkeypatch):
    """If the ledger can't show the run before the failure, the doctor reports the job rather than hiding it."""
    feed = Module("feed", "A feed that is sometimes unreachable.")
    reachable = [True, False]

    @feed.job(schedule="0 * * * *")
    def watch() -> None:
        """Read the feed."""
        if not reachable.pop(0):
            msg = "feed unreachable"
            raise HeinzelError(msg)

    clock = Clock()
    service = make(feed, clock=clock)
    for hour in (11, 12):
        clock.set(hour, 1)
        service.tick()
    assert [c.name for c in service.health() if c.name == "jobs"] == []

    def damaged(self, job):
        msg = "ledger chain is damaged"
        raise HeinzelError(msg)

    monkeypatch.setattr(Ledger, "newest_first", damaged)
    [check] = [c for c in service.health() if c.name == "jobs"]
    assert (check.status, check.detail) == (Status.DEGRADED, "failing: feed:watch")


def test_a_job_with_a_damaged_ledger_is_a_problem_for_the_doctor(make, monkeypatch):
    feed = Module("feed", "A feed.")

    @feed.job(schedule="0 * * * *")
    def watch() -> None:
        """Read the feed."""

    service = make(feed)

    def damaged(self, job):
        msg = "ledger is damaged"
        raise HeinzelError(msg)

    monkeypatch.setattr(Ledger, "last", damaged)
    [job] = service.jobs()
    assert job.problem == "ledger is damaged"
    [check] = [c for c in service.health() if c.name == "jobs"]
    assert (check.status, check.detail) == (Status.DEGRADED, "failing: feed:watch")


def test_status_on_an_unsupported_platform(make):
    assert make(platform="win32", runner=Refuses()).status().installed is False


def test_jobs_lists_schedules_next_slots_and_last_runs(make, jobs):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.tick()
    by_id = {job.job: job for job in service.jobs()}
    assert set(by_id) == {"example:hourly", "example:every-slot", "example:on-time"}
    hourly = by_id["example:hourly"]
    assert (hourly.summary, hourly.schedule, hourly.scope, hourly.timeout_seconds) == (
        "Run every hour.",
        "0 * * * *",
        "personal",
        900.0,
    )
    assert hourly.next_run == T0.replace(hour=11, minute=0)
    assert (hourly.last_disposition, hourly.last_as_of) == (Disposition.RENDERED, T0.replace(minute=0))


def test_compiled_jobs_run_beside_declared_ones_under_their_modules_name(make, calls):
    module = Module("contracts", "Compiles jobs from data.")

    def compiled() -> str:
        calls.append("compiled")
        return "drafted"

    module.service(
        CompiledJobs,
        lambda: CompiledJobs(jobs=(JobLet(name="digest", func=compiled, summary="Digest.", schedule="0 * * * *"),)),
    )
    service = make(module)
    report = service.tick()
    assert [(run.job, run.disposition) for run in report.runs] == [("contracts:digest", Disposition.RENDERED)]
    assert calls == ["compiled"]
    assert [job.job for job in service.jobs()] == ["contracts:digest"]


def test_a_failing_compiler_doesnt_stop_the_declared_jobs(make, jobs, calls):
    module = Module("contracts", "Compiles jobs from data, badly.")

    def broken() -> CompiledJobs:
        msg = "a contract broke the compiler"
        raise RuntimeError(msg)

    module.service(CompiledJobs, broken)
    service = make(jobs, module)
    report = service.tick()
    assert sorted(calls) == ["every-slot", "hourly with Kernel", "on-time"]
    assert {run.disposition for run in report.runs} == {Disposition.RENDERED}
    check = next(c for c in service.health() if c.name == "compiled jobs")
    assert check.status is Status.DEGRADED
    assert "RuntimeError at heinzel." in check.detail


def test_logs_show_what_ticks_did(make, jobs):
    service = make(jobs)
    service.tick()
    messages = [line.message for line in service.logs(10)]
    assert messages[-1] == "tick done: 3 run(s)"
    assert "example:hourly rendered" in messages


# Ticking


def test_the_first_tick_runs_the_slot_that_just_fell_due(make, jobs, calls):
    report = make(jobs).tick()
    assert sorted(calls) == ["every-slot", "hourly with Kernel", "on-time"]
    assert {(run.job, run.as_of, run.wake, run.disposition) for run in report.runs} == {
        (job, T0.replace(minute=0), Wake.SCHEDULE, Disposition.RENDERED)
        for job in ("example:hourly", "example:every-slot", "example:on-time")
    }


def test_a_new_job_never_replays_its_history(make, jobs, calls):
    clock = Clock()
    clock.set(10, 30)
    assert make(jobs, clock=clock).tick().runs == []
    assert calls == []


def test_nothing_is_due_twice(make, jobs, calls):
    service = make(jobs)
    service.tick()
    calls.clear()
    assert service.tick().runs == []
    assert calls == []


def test_after_sleep_latest_runs_once_all_runs_every_slot_and_skip_runs_none(make, jobs, calls):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.tick()
    calls.clear()
    clock.set(13, 30)
    report = service.tick()
    outcome = [(run.job, run.as_of.hour, run.disposition) for run in report.runs]
    assert outcome == [
        ("example:hourly", 13, Disposition.RENDERED),
        ("example:every-slot", 11, Disposition.RENDERED),
        ("example:every-slot", 12, Disposition.RENDERED),
        ("example:every-slot", 13, Disposition.RENDERED),
        ("example:on-time", 13, Disposition.SKIPPED),
    ]
    assert report.runs[-1].error == "missed slot; catch_up is skip"
    assert calls.count("every-slot") == 3
    assert "on-time" not in calls


def test_a_job_without_receipts_starts_at_the_previous_tick(make, jobs, calls):
    clock = Clock()
    service = make(clock=clock)
    service.tick()  # leaves a heartbeat at 10:02
    clock.set(10, 6)
    report = make(jobs, clock=clock).tick()
    assert [run.job for run in report.runs] == []  # 10:00 fell before the previous tick


def test_a_new_job_after_a_long_pause_runs_only_the_latest_interval(make, jobs, calls):
    clock = Clock()
    make(clock=clock).tick()  # a heartbeat at 10:02, then the machine is off for hours
    clock.set(15, 3)
    report = make(jobs, clock=clock).tick()
    assert {(run.job, run.as_of.hour) for run in report.runs} == {
        ("example:hourly", 15),
        ("example:every-slot", 15),
        ("example:on-time", 15),
    }


def test_a_last_run_in_the_future_means_the_clock_went_back(make, jobs, calls):
    clock = Clock()
    clock.set(15, 1)
    service = make(jobs, clock=clock)
    service.tick()
    clock.set(11, 1)
    assert {run.as_of.hour for run in service.tick(dry_run=True).runs} == {11}
    report = service.tick()
    assert {(run.job, run.as_of.hour) for run in report.runs} == {
        ("example:hourly", 11),
        ("example:every-slot", 11),
        ("example:on-time", 11),
    }
    assert any("the clock went back" in line.message and line.level == "WARNING" for line in service.logs(20))


def test_receipts_chain_and_record_the_slot(make, jobs, settings):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.tick()
    clock.set(12, 1)
    service.tick()
    chain = Ledger(settings.data_dir / "receipts").chain("example:every-slot")
    assert [r.as_of.hour for r in chain] == [10, 11, 12]
    assert [r.prev for r in chain[1:]] == [r.id for r in chain[:-1]]
    assert chain[0].idempotency_key == f"example:every-slot@{T0.replace(minute=0).isoformat()}"


def test_failures_are_retried_within_the_tick(make, calls):
    flaky = Module("flaky", "Flaky jobs.")
    attempts = iter([RuntimeError("first"), None])

    @flaky.job(schedule="0 * * * *", retries=1)
    def sometimes() -> None:
        """Fail once."""
        calls.append("try")
        if error := next(attempts):
            raise error

    @flaky.job(schedule="0 * * * *", retries=2)
    def never() -> None:
        """Always fail."""
        calls.append("never")
        msg = "feed unreachable"
        raise HeinzelError(msg)

    report = make(flaky).tick()
    outcome = {run.job: (run.disposition, run.error) for run in report.runs}
    assert outcome == {
        "flaky:sometimes": (Disposition.RENDERED, None),
        "flaky:never": (Disposition.FAILED, "feed unreachable"),
    }
    assert (calls.count("try"), calls.count("never")) == (2, 3)


def test_a_job_that_times_out_keeps_lifecycle_locked_while_it_still_runs(make, calls):
    slow = Module("slow", "Slow jobs.")

    @slow.job(schedule="0 * * * *", retries=3)
    def stuck() -> None:
        """Overruns."""

    still_running = threading.Event()
    thread = threading.Thread(target=still_running.wait, daemon=True)
    thread.start()
    seen = []

    def time_limit(func, seconds):
        seen.append(seconds)
        return Outcome(error="timed out after 900s and was abandoned; it may still have side effects", abandoned=thread)

    clock = Clock()
    service = make(slow, clock=clock, time_limit=time_limit)
    [first] = service.tick().runs
    assert (first.disposition, seen) == (Disposition.FAILED, [900.0])  # no retry after a timeout
    assert "abandoned" in (first.error or "")
    try:
        clock.set(11, 1)
        assert service.tick().locked
        import sys

        script = "import fcntl,sys; f=open(sys.argv[1], 'a'); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)"
        child = subprocess.run(
            [sys.executable, "-c", script, str(service.state_dir / "lifecycle.lock")],
            capture_output=True,
            check=False,
            timeout=process_hang(),
        )
        assert child.returncode != 0
        assert b"BlockingIOError" in child.stderr
        with (
            pytest.raises(HeinzelError, match="lifecycle is changing"),
            service.mutation_guard(lambda: False, lambda: "a" * 64),
        ):
            pytest.fail("mutation started while abandoned work was live")
        assert seen == [900.0]
    finally:
        still_running.set()
        thread.join(timeout=scaled(5))
    deadline = time.monotonic() + process_hang()
    while time.monotonic() < deadline:
        with lock(service.state_dir / "lifecycle.lock") as acquired:
            if acquired:
                break
        time.sleep(scaled(0.01))
    else:
        pytest.fail("lifecycle lock remained held after abandoned work ended")
    clock.set(12, 1)
    assert service.tick().runs[0].disposition is Disposition.FAILED
    assert seen == [900.0, 900.0]


def test_a_slot_whose_idempotency_key_was_rendered_is_skipped(make, calls):
    daily = Module("daily", "Once a day.")

    @daily.job(schedule="0 * * * *", catch_up="all", idempotency=lambda slot: slot.date().isoformat())
    def digest() -> None:
        """At most once a day."""
        calls.append("digest")

    clock = Clock()
    service = make(daily, clock=clock)
    service.tick()
    clock.set(11, 1)
    [run] = service.tick().runs
    assert (run.disposition, run.error) == (Disposition.SKIPPED, "already rendered as 2026-10-05")
    assert calls == ["digest"]


def test_tick_job_runs_one_job_now_without_moving_its_schedule(make, jobs, calls):
    clock = Clock()
    clock.set(10, 30)
    service = make(jobs, clock=clock)
    [run] = service.tick(job="example:hourly").runs
    assert (run.job, run.as_of, run.wake, run.disposition) == (
        "example:hourly",
        clock.now,
        Wake.MANUAL,
        Disposition.RENDERED,
    )
    clock.set(11, 1)
    assert [r.as_of.hour for r in service.tick().runs if r.job == "example:hourly"] == [11]


def test_tick_job_needs_a_registered_job(make, jobs):
    with pytest.raises(HeinzelError, match="No job 'example:nope'"):
        make(jobs).tick(job="example:nope")


def test_a_dry_run_shows_what_is_due_and_writes_nothing(make, jobs, calls, settings):
    service = make(jobs)
    report = service.tick(dry_run=True)
    assert report.dry_run
    assert {(run.job, run.disposition) for run in report.runs} == {
        ("example:hourly", None),
        ("example:every-slot", None),
        ("example:on-time", None),
    }
    assert calls == []
    assert not (settings.data_dir / "receipts").exists()
    assert service.status().last_tick is None


def test_a_paused_daemon_runs_nothing(make, jobs, calls):
    service = make(jobs)
    assert service.pause().paused
    report = service.tick()
    assert (report.paused, report.runs, calls) == (True, [], [])
    assert service.tick(dry_run=True).paused
    assert not service.resume().paused
    assert service.tick().runs


def test_a_pause_during_a_tick_starts_no_further_job_and_shows_no_notice(make):
    module, ran, fake = Module("example", "Jobs for tests."), [], FakeNotifications()

    @module.job(schedule="* * * * *")
    def first() -> None:
        """Somebody pauses while it runs."""
        ran.append("first")
        service.pause()

    @module.job(schedule="* * * * *")
    def second() -> None:
        """Come after it."""
        ran.append("second")

    clock = Clock()
    service = make(module, notifying(fake), clock=clock)
    assert len(service.tick().runs) == 1
    assert (ran, fake.posts) == (["first"], 0)
    service.resume()
    ran.clear()
    clock.set(11)
    service.tick(job="example:second")
    assert (ran, fake.posts) == (["second"], 1)


def test_a_resume_gathers_what_came_since_the_first_pause(make, jobs):
    fake, clock = FakeNotifications(), Clock()
    service = make(jobs, notifying(fake), clock=clock)
    service.resume()
    assert fake.gathered == []
    service.pause()
    clock.set(11)
    service.pause()
    clock.set(12)
    service.resume()
    assert fake.gathered == [T0]


@pytest.mark.parametrize("since", ["", "yesterday"])
def test_a_pause_that_does_not_say_when_it_began_still_ends(make, jobs, since, caplog):
    """An hz from before wrote an empty file, which is nothing to warn of."""
    fake = FakeNotifications()
    service = make(jobs, notifying(fake))
    service.pause()
    (service.state_dir / "paused").write_text(since)
    assert not service.resume().paused
    assert (service.paused, fake.gathered) == (False, [])
    assert ("daemon.pause.notices_not_gathered" in caplog.text) == bool(since)


def test_notices_that_cannot_be_gathered_never_keep_the_service_paused(make, jobs):
    service = make(jobs, notifying(FakeNotifications(OSError("disk full"))))
    service.pause()
    assert not service.resume().paused
    assert not service.paused


def test_a_tick_while_another_holds_the_lock_runs_nothing(make, jobs, calls, settings):
    service = make(jobs)
    with lock(settings.state_dir / "daemon" / "tick.lock"):
        report = service.tick()
    assert (report.locked, report.runs, calls) == (True, [], [])


def test_a_job_with_an_invalid_schedule_fails_without_a_receipt(make, calls):
    broken = Module("broken", "Broken jobs.")

    @broken.job(schedule="61 * * * *")
    def invalid() -> None:
        """Runs only by hand."""
        calls.append("invalid")

    service = make(broken)
    [run] = service.tick().runs
    assert (run.disposition, run.receipt) == (Disposition.FAILED, None)
    assert "invalid schedule" in (run.error or "")
    assert service.tick(dry_run=True).runs == []
    assert service.tick(job="broken:invalid").runs[0].disposition is Disposition.RENDERED
    assert calls == ["invalid"]


def test_corrupt_state_files_are_ignored(make, settings):
    state = settings.state_dir / "daemon"
    state.mkdir(parents=True)
    (state / "heartbeat.json").write_text(json.dumps({"last_tick": "yesterday"}), encoding="utf-8")
    (state / "install.json").write_text("[1, 2]", encoding="utf-8")
    status = make().status()
    assert (status.last_tick, status.interval_minutes) == (None, None)


def test_status_asks_the_owned_systemd_manager_whether_the_timer_is_active(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(platform="linux", runner=runner)
    service.install(FIVE_MINUTES)
    runner.active = False
    runner.commands.clear()
    status = service.status()
    assert (status.installed, status.loaded, status.owned) == (True, False, True)
    assert all(command[0] == "/usr/bin/systemctl" for command in runner.commands)


@pytest.mark.parametrize(
    ("platform", "tail"), [("darwin", ("Library", "LaunchAgents")), ("linux", ("systemd", "user"))]
)
def test_units_go_where_the_service_manager_looks(platform, tail):
    assert unit_dir(platform).parts[-2:] == tail


# Containment


def test_a_damaged_receipt_chain_fails_only_its_job(make, jobs, calls, settings):
    clock = Clock()
    service = make(jobs, clock=clock)
    service.tick()
    receipts = settings.data_dir / "receipts"
    hourly = next(p for p in receipts.glob("*.json") if '"example:hourly"' in p.read_text(encoding="utf-8"))
    hourly.write_text(hourly.read_text(encoding="utf-8").replace("rendered", "failed"), encoding="utf-8")
    (receipts / "garbage.json").write_text("{", encoding="utf-8")
    calls.clear()
    clock.set(11, 1)
    outcome = {run.job: (run.disposition, run.error or "") for run in service.tick().runs}
    assert outcome["example:hourly"][0] is Disposition.FAILED
    assert "changed after it was written" in outcome["example:hourly"][1]
    assert outcome["example:every-slot"][0] is Disposition.RENDERED
    assert sorted(calls) == ["every-slot", "on-time"]
    assert "example:hourly" in service.status().failing
    assert any("garbage.json is unreadable" in line.message for line in service.logs(20))
    plan = {run.job: run.disposition for run in service.tick(dry_run=True).runs}
    assert plan["example:hourly"] is Disposition.FAILED


def test_an_idempotency_function_that_raises_fails_only_its_job(make, calls):
    mixed = Module("mixed", "Mixed jobs.")

    def broken_key(slot: datetime) -> str:
        msg = "no key"
        raise RuntimeError(msg)

    @mixed.job(schedule="0 * * * *", idempotency=broken_key)
    def keyless() -> None:
        """Has a broken key."""
        calls.append("keyless")

    @mixed.job(schedule="0 * * * *")
    def fine() -> None:
        """Runs."""
        calls.append("fine")

    outcome = {run.job: (run.disposition, (run.error or "").partition(" at ")[0]) for run in make(mixed).tick().runs}
    assert outcome == {"mixed:keyless": (Disposition.FAILED, "RuntimeError"), "mixed:fine": (Disposition.RENDERED, "")}
    assert calls == ["fine"]


def test_a_manual_run_never_cancels_the_scheduled_one(make, calls):
    daily = Module("daily", "Once a day.")

    @daily.job(schedule="0 * * * *", idempotency=lambda slot: slot.date().isoformat())
    def digest() -> None:
        """At most once a day."""
        calls.append("digest")

    clock = Clock()
    clock.set(9, 30)
    service = make(daily, clock=clock)
    [manual] = service.tick(job="daily:digest").runs
    assert manual.wake is Wake.MANUAL
    clock.set(10, 2)
    [scheduled] = service.tick().runs
    assert (scheduled.wake, scheduled.disposition) == (Wake.SCHEDULE, Disposition.RENDERED)
    assert calls == ["digest", "digest"]


def test_the_receipt_keeps_what_the_job_returned(make, jobs, settings):
    make(jobs).tick()
    chain = Ledger(settings.data_dir / "receipts").chain("example:hourly")
    assert chain[0].result == "done"


# Daylight saving time: cron means wall-clock time in the user's zone, whatever offset the clock reports


def daily_module(calls: list[str], schedule: str) -> Module:
    module = Module("daily", "Daily jobs.")

    @module.job(schedule=schedule, catch_up="all")
    def report() -> None:
        """Report daily."""
        calls.append("report")

    return module


def test_catch_up_across_the_change_to_winter_time_keeps_the_wall_clock_time(make, calls, settings):
    clock = Clock(datetime(2026, 10, 24, 9, 1, tzinfo=BERLIN))
    service = make(daily_module(calls, "0 9 * * *"), clock=clock)
    service.tick()  # 24 October 09:00 summer time, stored as +02:00
    clock.set(10, 0, day=27)
    runs = service.tick().runs
    assert [run.as_of.isoformat() for run in runs] == [
        "2026-10-25T09:00:00+01:00",
        "2026-10-26T09:00:00+01:00",
        "2026-10-27T09:00:00+01:00",
    ]
    stored = Ledger(settings.data_dir / "receipts").chain("daily:report")
    assert [r.as_of.utcoffset() for r in stored] == [timedelta(hours=2)] + [timedelta(hours=1)] * 3


def test_a_time_that_happens_twice_when_the_clocks_go_back_runs_once(make, calls):
    clock = Clock(datetime(2026, 10, 24, 2, 31, tzinfo=BERLIN))
    service = make(daily_module(calls, "30 2 * * *"), clock=clock)
    service.tick()
    clock.now = datetime(2026, 10, 25, 4, 0, tzinfo=BERLIN)
    [run] = service.tick().runs
    assert run.as_of.isoformat() == "2026-10-25T02:30:00+02:00"  # the first 02:30
    assert calls == ["report", "report"]


def test_a_time_that_does_not_exist_when_the_clocks_go_forward_runs_shifted_by_the_gap(make, calls):
    clock = Clock(datetime(2027, 3, 27, 2, 31, tzinfo=BERLIN))
    service = make(daily_module(calls, "30 2 * * *"), clock=clock)
    service.tick()
    clock.now = datetime(2027, 3, 28, 12, 0, tzinfo=BERLIN)
    [run] = service.tick().runs
    assert run.as_of.isoformat() == "2027-03-28T03:30:00+02:00"


# Files


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_receipts_state_and_logs_are_private_and_units_readable(make, jobs, settings, tmp_path):
    previous = os.umask(0o022)
    try:
        service = make(jobs)
        service.install(timedelta(minutes=5))
        service.tick()
        service.pause()
    finally:
        os.umask(previous)
    receipts = settings.data_dir / "receipts"
    assert mode(receipts) == 0o700
    assert {mode(p) for p in receipts.glob("*.json")} == {0o600}
    assert mode(settings.state_dir / "daemon") == 0o700
    assert {mode(p) for p in (settings.state_dir / "daemon").iterdir()} == {0o600}
    assert mode(settings.log_dir) == 0o700
    assert mode(settings.log_dir / "daemon.jsonl") == 0o600
    assert mode(tmp_path / "units" / f"{LABEL}.plist") == 0o600
    assert mode(tmp_path / "units") != 0o700  # the LaunchAgents directory is left as it is


def test_the_service_reads_user_settings_not_a_project_hz_toml(make_kernel, tmp_path, monkeypatch):
    project = tmp_path / "repo"
    project.mkdir()
    elsewhere = tmp_path / "elsewhere"
    (project / "hz.toml").write_text(f'[hz]\ndata_dir = "{elsewhere}"\n', encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.delenv("HZ_DATA_DIR")  # only the project file would set it
    service = DaemonService.for_user(make_kernel())
    assert not service.receipts_dir.is_relative_to(elsewhere)


# Notices (ADR 0041)


class FakeNotifications(Notifications):
    def __init__(self, error: Exception | None = None) -> None:
        self.posts = 0
        self.gathered: list[datetime] = []
        self.error = error

    def gather(self, since: datetime) -> int:
        if self.error is not None:
            raise self.error
        self.gathered.append(since)
        return 0

    def post_native(self) -> int:
        self.posts += 1
        if self.error is not None:
            raise self.error
        return 2


def notifying(fake: FakeNotifications) -> Module:
    module = Module("notices", "Provides notifications for tests.")
    module.service(Notifications, lambda: fake)
    return module


def test_every_tick_ends_by_popping_up_due_notices(make, jobs):
    fake = FakeNotifications()
    service = make(jobs, notifying(fake))
    service.tick()
    assert fake.posts == 1
    assert "posted 2 notice(s)" in service.log_path.read_text(encoding="utf-8")
    service.tick(dry_run=True)
    assert fake.posts == 1  # a dry run pops up nothing


def test_a_failing_notifier_never_fails_the_tick(make, jobs):
    service = make(jobs, notifying(FakeNotifications(OSError("disk full"))))
    report = service.tick()
    assert all(run.disposition is not Disposition.FAILED for run in report.runs)
    assert "posting notices failed: OSError at heinzel." in service.log_path.read_text(encoding="utf-8")


def test_the_log_never_repeats_what_a_job_failed_with(make):
    """The receipt keeps hz's own sentence for the person; the log names the kind and where."""
    module = Module("mixed", "m")

    @module.job(schedule="0 * * * *")
    def refused() -> None:
        """Says why."""
        msg = "Sign in again."
        raise HeinzelError(msg)

    @module.job(schedule="0 * * * *")
    def broken() -> None:
        """Breaks with a vendor's words."""
        msg = "No user ada@example.com"
        raise RuntimeError(msg)

    service = make(module)
    errors = {run.job: run.error for run in service.tick().runs}
    assert errors["mixed:refused"] == "Sign in again."
    logged = service.log_path.read_text(encoding="utf-8")
    assert ("HeinzelError at heinzel." in logged, "RuntimeError at heinzel." in logged) == (True, True)
    for words in ("Sign in again", "ada@example.com"):
        assert words not in logged
    assert "ada@example.com" not in str(errors)


def test_manual_tick_cannot_attest_the_daemon_and_restart_stays_unknown_until_a_service_tick(make, monkeypatch):
    service = make()
    assert (service.status().version, service.status().version_mismatch) == (None, False)
    service.install(timedelta(minutes=5))
    assert service.status().installed_version == __version__
    assert (service.status().version, service.status().version_mismatch) == (None, False)
    service.tick()
    assert (service.status().version, service.status().version_mismatch) == (None, False)
    monkeypatch.setattr(service, "_service_manager_pid", lambda: os.getpid() + 1)
    service.tick()
    assert (service.status().version, service.status().version_mismatch) == (None, False)
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service.tick()
    assert (
        service.status().version,
        service.status().installed_version,
        service.status().version_mismatch,
    ) == (__version__, __version__, False)


def test_status_keeps_heartbeat_version_and_time_in_one_snapshot(make, monkeypatch):
    service = make()
    service.install(timedelta(minutes=5))
    read = service._read_state
    first = {"version": "0.9.43", "last_tick": "2026-11-16T12:00:00+00:00", "interval_minutes": 20}
    second = {"version": "0.9.49", "last_tick": "2026-11-16T12:05:00+00:00", "interval_minutes": 1}
    heartbeat_reads = []

    def changing(name):
        if name != "heartbeat.json":
            return read(name)
        heartbeat_reads.append(name)
        return first if len(heartbeat_reads) == 1 else second

    monkeypatch.setattr(service, "_read_state", changing)
    status = service.status()
    assert status.version == "0.9.43"
    assert status.last_tick == datetime(2026, 11, 16, 12, tzinfo=UTC)
    assert status.last_tick_interval_minutes == 20
    assert heartbeat_reads == ["heartbeat.json"]


def test_a_daemon_started_by_an_older_hz_is_flagged_until_current_service_tick(make, tmp_path, monkeypatch):
    service = make()
    service.install(timedelta(minutes=5))
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service.tick()
    heartbeat = service.state_dir / "heartbeat.json"
    heartbeat.write_text(heartbeat.read_text().replace(__version__, "0.0.1"), encoding="utf-8")
    status = service.status()
    assert (status.version, status.version_mismatch) == ("0.0.1", True)
    restarted = service.restart()
    assert (restarted.restarted, restarted.version, restarted.interval_minutes) == (True, __version__, 5)
    assert (service.status().version, service.status().version_mismatch) == ("0.0.1", True)
    service.tick()
    assert (service.status().version, service.status().version_mismatch) == (__version__, False)


@pytest.mark.parametrize(("platform", "pid"), [("darwin", 417), ("linux", 418)])
def test_service_pid_requires_a_complete_owned_manager_identity(make, bin_dir, platform, pid):
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(FIVE_MINUTES)
    runner.pid = pid
    assert service._service_manager_pid() == pid
    service._unit_paths()[0].write_text("changed definition")
    assert service._service_manager_pid() is None


def test_failed_daemon_replacement_keeps_the_old_version_marker_fail_closed(make, tmp_path, bin_dir):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    state = service.state_dir / "install.json"
    state.write_text(state.read_text().replace(__version__, "0.0.1"), encoding="utf-8")

    with pytest.raises(HeinzelError, match="did not complete"):
        make(runner=Runner(bin_dir, {"bootstrap": 5})).install(timedelta(minutes=5))

    assert json.loads(state.read_text(encoding="utf-8"))["version"] == "0.0.1"
    status = service.status()
    assert (status.version, status.installed_version, status.version_mismatch) == (None, "0.0.1", True)


def test_restarting_a_daemon_that_is_not_installed_does_nothing(make):
    assert make(runner=Refuses()).restart().restarted is False


def test_worker_thread_inherits_only_the_callers_context():
    from contextvars import ContextVar

    owner = ContextVar("test_owner", default="none")
    token = owner.set("first")
    try:
        assert within(owner.get, 1).value == "first"
        owner.set("second")
        assert within(owner.get, 1).value == "second"
    finally:
        owner.reset(token)
    assert within(owner.get, 1).value == "none"


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_update_handover_keeps_uninstalled_unloaded_and_paused_services_off(make, bin_dir, platform):
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    absent = service.capture_handover()
    assert not absent.active
    assert not service.request_handover(absent).requested
    assert runner.commands == []
    service.install(timedelta(minutes=5))
    runner.commands.clear()
    if platform == "darwin":
        runner.registered = False
    else:
        runner.active = False
    stopped = service.capture_handover()
    assert not stopped.active
    assert not service.request_handover(stopped).requested
    assert all("kickstart" not in cmd and "try-restart" not in cmd for cmd in runner.commands)
    runner.codes.clear()
    service.pause()
    runner.commands.clear()
    paused = service.capture_handover()
    assert not paused.active
    assert not service.request_handover(paused).requested
    assert runner.commands == []
    assert service.paused


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_update_handover_only_requests_unchanged_active_service_and_is_not_a_tick(make, bin_dir, platform):
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(timedelta(minutes=5))
    runner.commands.clear()
    before = service.capture_handover()
    assert before.active
    result = service.request_handover(before)
    assert result.requested
    assert "later service tick" in result.reason
    assert service.status().version is None
    commands = [" ".join(item) for item in runner.commands]
    expected = "kickstart" if platform == "darwin" else "try-restart"
    assert sum(expected in command for command in commands) == 1
    assert not any("bootstrap" in command or "enable" in command or "-k" in command for command in commands)
    assert not service.paused


@pytest.mark.parametrize("changed", ["unloaded", "paused", "unit", "marker"])
def test_update_handover_refuses_a_changed_service(make, bin_dir, changed):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    before = service.capture_handover()
    if changed == "unloaded":
        runner.codes["print"] = 3
    elif changed == "paused":
        service.pause()
    elif changed == "unit":
        service._unit_paths()[0].write_text("changed unit")
    else:
        (service.state_dir / "install.json").write_text("changed marker")
    runner.commands.clear()
    assert not service.request_handover(before).requested
    assert all("kickstart" not in command for command in runner.commands)


def test_update_handover_refuses_a_symlinked_unit(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    unit = service._unit_paths()[0]
    unit.unlink()
    foreign = tmp_path / "foreign"
    foreign.write_text("not a unit")
    unit.symlink_to(foreign)
    with pytest.raises(HeinzelError, match="could not be verified"):
        service.capture_handover()
    assert foreign.read_text() == "not a unit"


def test_handover_observes_only_fresh_manager_tick_and_actual_contributions(make, jobs, bin_dir, monkeypatch):
    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    service._boot_identity = lambda: "fixture-boot"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    result = service.request_handover(service.capture_handover())
    assert result.requested
    assert result.request_id is not None
    assert service.handover_observation(result.request_id) is None
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 99}
    service.tick()
    assert service.handover_observation(result.request_id) is None  # old process cannot accept a new nonce
    service._process_birth = lambda: {**fence, "ticks": 101}
    service.tick()
    observed = service.handover_observation(result.request_id)
    assert observed is not None
    assert observed.version == __version__
    assert observed.fingerprint == "a" * 64
    assert any(row[0] == "example" for row in observed.contributions)
    assert service.handover_observation("b" * 64) is None
    service._continuity_fingerprint = lambda: "b" * 64
    assert service.handover_observation(result.request_id) is None
    assert service.status().version_mismatch
    service._continuity_fingerprint = lambda: "a" * 64
    assert not service.status().version_mismatch
    service.install(FIVE_MINUTES)
    assert not (service.state_dir / "handover-request.json").exists()
    assert not service.status().version_mismatch
    service._boot_identity = lambda: "another-boot"
    assert service.handover_observation(result.request_id) is None


class Fingerprints:
    """The installation's own verification, counted; `answer` may be a refusal."""

    def __init__(self) -> None:
        self.answer: str | Exception = "a" * 64
        self.times = 0

    def __call__(self) -> str:
        self.times += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def handed_over(make, jobs, bin_dir, monkeypatch):
    """A completed handover whose continuity fingerprint is the installation's own, counted."""
    counted = Fingerprints()

    def count(service):
        monkeypatch.setattr(service._quiescence_installation, "startup_fingerprint", counted)

    service = _hand_over(make, jobs, bin_dir, monkeypatch, count)
    counted.times = 0
    return service, counted


def _hand_over(make, jobs, bin_dir, monkeypatch, prepare=lambda _service: None):
    """A daemon whose handover is complete."""
    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    prepare(service)
    service._continuity_fingerprint = service._quiescence_installation.startup_fingerprint
    service._boot_identity = lambda: "fixture-boot"
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    result = service.request_handover(service.capture_handover())
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 101}
    service.tick()
    assert service.handover_observation(result.request_id) is not None
    return service


def test_the_shown_status_reads_the_files_once_and_a_check_in_reads_all_of_them(
    make, jobs, bin_dir, monkeypatch, tmp_path
):
    """The files are real here; what counts is each read of all of them."""
    module = tmp_path / "tool-store/heinzel/lib/python3.15/site-packages/module.py"
    from heinzel import CurrentUser
    from heinzel.modules.system.daemon import _attestation
    from heinzel.modules.system.daemon import status as status_operation

    now, whole, reads = [0], _installation_continuity._snapshot, []
    nobody = SimpleNamespace(provides=lambda _: False)  # no Heinzels here
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)
    monkeypatch.setattr(
        _installation_continuity, "time", SimpleNamespace(**vars(time) | {"monotonic_ns": lambda: now[0]})
    )
    monkeypatch.setattr(_installation_continuity, "_snapshot", lambda *a, **o: reads.append(1) or whole(*a, **o))

    def with_a_module(service):
        """A file no quick look at the tool's folder sees."""
        module.parent.mkdir(parents=True)
        module.write_text("module")
        service._quiescence_installation.record_startup_state(
            expected=service._quiescence_installation.startup_fingerprint()
        )

    service = _hand_over(make, jobs, bin_dir, monkeypatch, with_a_module)
    attestation = _attestation(service)  # what the check-in gate reads
    assert not service.status(polled=True).version_mismatch
    kept = service._quiescence_installation._polled_fingerprint
    monkeypatch.setattr(kept, "_clock", lambda: now[0] / 1e9)
    for _ in range(3):
        now[0] += 61 * 10**9  # a fingerprint is used again for a minute at most
        reads.clear()
        assert not service.status(polled=True).version_mismatch
        assert not status_operation(service, CurrentUser(tmp_path), nobody).version_mismatch
        assert reads == []  # however long ago the files were read
        for check_in in (service, attestation):
            now[0] += 10**9  # right after the look, which is no read for a check-in
            assert not check_in.status().version_mismatch
            assert len(reads) == 2  # two that agree
            reads.clear()
            now[0] += 61 * 10**9

    before = module.stat()
    module.write_bytes(module.read_bytes()[::-1])
    os.utime(module, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert service.status().version_mismatch
    assert attestation.status().version_mismatch  # no check-in passes from now on
    now[0] += 10 * 10**9
    assert service.status(polled=True).version_mismatch  # and it is shown after ten seconds at most


def test_admission_paths_verify_the_marker_anew_every_time(handed_over):
    """Install, uninstall and the tick's re-arm all go through `_handover_marker_valid` without `polled`."""
    service, counted = handed_over
    service.status(polled=True)
    counted.times = 0
    marker = service._read_state("install.json")
    for _ in range(2):
        assert service._handover_marker_valid(marker)
        assert service._validated_install_history() is not None
        assert service._capture_uninstall_history({}) is not None
        assert service.handover_observation(str(service._read_state("handover-request.json")["request_id"]))
    assert counted.times == 8
    counted.answer = "b" * 64
    with pytest.raises(HeinzelError, match="previous handover cannot be verified"):
        service._validated_install_history()
    with pytest.raises(HeinzelError, match="previous handover cannot be verified"):
        service._capture_uninstall_history({})


def test_a_refused_polled_fingerprint_is_not_kept(handed_over):
    service, counted = handed_over
    counted.answer = HeinzelError("The installed tool changed during version inspection")
    assert service.status(polled=True).version_mismatch
    counted.answer = "a" * 64
    assert not service.status(polled=True).version_mismatch  # the next poll asks again
    assert counted.times == 2


@pytest.mark.parametrize(
    ("polled", "own", "has_tool", "reads_kept"),
    [
        (True, True, True, True),
        (True, False, True, False),
        (True, True, False, False),
        (False, True, True, False),
    ],
    ids=["polled-own", "polled-foreign", "no-installation", "not-polled"],
)
def test_marker_fingerprint_takes_the_kept_one_only_for_a_poll_of_its_own_installation(
    handed_over, polled, own, has_tool, reads_kept
):
    service, _counted = handed_over
    tool = service._quiescence_installation
    foreign = Fingerprints()
    if not own:
        service._continuity_fingerprint = foreign
    if not has_tool:
        service._quiescence_installation = None
    chosen = service._marker_fingerprint(polled)
    assert (chosen == tool.polled_fingerprint) is reads_kept
    if not reads_kept:
        assert chosen is service._continuity_fingerprint


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("case", ["completed", "unverified", "changed-before-archive"])
def test_uninstall_preserves_completed_handover_evidence(make, bin_dir, monkeypatch, platform, case):
    service = make(platform=platform, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    service._boot_identity = lambda: "fixture-boot"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    request = service.request_handover(service.capture_handover())
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 101}
    service.tick()
    assert service.handover_observation(request.request_id) is not None
    state = service.state_dir
    files = [
        *service._unit_paths(),
        *(
            state / name
            for name in ("install.json", "handover-request.json", "handover-observation.json", "heartbeat.json")
        ),
    ]
    original = {path: path.read_bytes() for path in files}
    if case == "unverified":
        service._continuity_fingerprint = lambda: "b" * 64
        with pytest.raises(HeinzelError, match="previous handover cannot be verified"):
            service.uninstall()
        assert service.owned_manager_state(bin_dir).registered
        assert all(path.read_bytes() == data for path, data in original.items())
        assert not (state / "handover-pending.json").exists()
        return
    if case == "changed-before-archive":
        run = service.owned_manager_command

        def change_during_unload(command):
            result = run(command)
            if "bootout" in command or "disable" in command:
                (state / "heartbeat.json").write_text("{}")
            return result

        monkeypatch.setattr(service, "owned_manager_command", change_during_unload)
        with pytest.raises(HeinzelError, match="evidence changed"):
            service.uninstall()
        assert (state / "handover-pending.json").exists()
        assert all(path.read_bytes() == data for path, data in original.items() if path.name != "heartbeat.json")
        return
    service.uninstall()
    assert not (state / "handover-request.json").exists()
    service.install(FIVE_MINUTES)
    assert service.owned_manager_state(bin_dir).registered
    assert not service.status().version_mismatch
    (archive,) = state.glob("uninstall-*")
    assert {path.name: path.read_bytes() for path in archive.iterdir()} == {
        path.name: data for path, data in original.items()
    }


@pytest.mark.parametrize("failure", ["manual", "wrong-boot", "missing-boot", "changed-fingerprint", "changed-request"])
def test_handover_remains_pending_when_fresh_tick_evidence_is_uncertain(make, bin_dir, monkeypatch, failure):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    service._boot_identity = lambda: "boot-one"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    result = service.request_handover(service.capture_handover())
    assert result.request_id is not None
    service._process_birth = lambda: {**fence, "ticks": 101}
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid if failure != "manual" else lambda: os.getpid() + 1)
    if failure == "wrong-boot":
        service._boot_identity = lambda: "boot-two"
    elif failure == "missing-boot":
        service._boot_identity = lambda: None
    elif failure == "changed-fingerprint":
        samples = iter(["a" * 64, "b" * 64])
        service._continuity_fingerprint = lambda: next(samples)
    elif failure == "changed-request":
        samples = iter(["a" * 64, "a" * 64])

        def replace_request():
            value = next(samples)
            if value and (service.state_dir / "handover-request.json").exists():
                request = service._read_state("handover-request.json")
                request["request_id"] = "c" * 64
                service._write_state("handover-request.json", request)
            return value

        service._continuity_fingerprint = replace_request
    service.tick()
    assert service.handover_observation(result.request_id) is None


def test_attestation_boundary_exposes_scoped_handover_and_rejects_forged_snapshot(make):
    from dataclasses import fields

    from heinzel.kernel import DaemonAttestation
    from heinzel.modules.system.daemon import _attestation, _installation_lifecycle

    service = make()
    # Read-only facts only: the status, whether a tick runs jobs now (automatic updates wait, ADR 0116), whether the
    # resident service runs a task, whether it is paused, which jobs it quarantined, whether it starts any (ADR 0169).
    assert [field.name for field in fields(DaemonAttestation)] == [
        "status",
        "job_running",
        "task_running",
        "paused",
        "quarantined",
        "serving",
    ]
    assert _attestation(service).serving() is False
    assert _attestation(service).status().installed is False
    assert _attestation(service).job_running() is False
    assert _attestation(service).task_running("org:calendar-reminders") is False
    assert _attestation(service).paused() is False
    boundary = _installation_lifecycle(service)
    snapshot = boundary.capture()
    assert not boundary.request(snapshot).requested
    with pytest.raises(HeinzelError, match="observation is invalid"):
        boundary.request(object())
    assert boundary.observation("a" * 64) is None


@pytest.mark.parametrize(("platform", "verb"), [("darwin", "kickstart"), ("linux", "try-restart")])
def test_manager_failure_never_claims_a_successful_handover(make, bin_dir, platform, verb):
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(timedelta(minutes=5))
    before = service.capture_handover()
    runner.codes[verb] = 1
    with pytest.raises(HeinzelError, match="handover request failed"):
        service.request_handover(before)
    assert not service.paused


def test_boot_identity_reads_bounded_linux_file_without_running_a_command(tmp_path):
    from heinzel.modules.system.daemon._service import _platform_boot_identity

    boot = tmp_path / "boot-id"
    value = "12345678-1234-4234-8234-123456789abc"
    boot.write_text(value + "\n")
    assert _platform_boot_identity("linux", Refuses(), boot) == value
    for invalid in ("not-a-uuid", "{" + value + "}", "a" * 129, ""):
        boot.write_text(invalid)
        assert _platform_boot_identity("linux", Refuses(), boot) is None
    boot.unlink()
    assert _platform_boot_identity("linux", Refuses(), boot) is None


@pytest.mark.macos_specific
def test_boot_identity_uses_fixed_readonly_macos_query_and_rejects_failure():
    from heinzel.modules.system.daemon._service import _platform_boot_identity

    value = "12345678-1234-4234-8234-123456789abc"
    commands = []

    def runner(command):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, value.upper() + "\n", "")

    assert _platform_boot_identity("darwin", runner) == value
    assert commands == [["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"]]
    assert (
        _platform_boot_identity("darwin", lambda command: subprocess.CompletedProcess(command, 1, value, "no")) is None
    )
    assert (
        _platform_boot_identity("darwin", lambda command: subprocess.CompletedProcess(command, 0, value + "!", ""))
        is None
    )
    assert _platform_boot_identity("other", Refuses()) is None


@pytest.mark.parametrize("which", ["unit", "marker"])
@pytest.mark.parametrize("mode", [0o020, 0o002])
def test_update_handover_refuses_writable_unit_or_marker(make, bin_dir, which, mode):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    target = service._unit_paths()[0] if which == "unit" else service.state_dir / "install.json"
    target.chmod(target.stat().st_mode | mode)
    runner.commands.clear()
    with pytest.raises(HeinzelError, match="could not be verified"):
        service.capture_handover()
    assert all("kickstart" not in cmd and "try-restart" not in cmd for cmd in runner.commands)


@pytest.mark.parametrize("which", ["unit", "marker"])
@pytest.mark.parametrize("mode", [0o020, 0o002])
def test_update_handover_refuses_writable_parent(make, bin_dir, which, mode):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    target = service._unit_paths()[0] if which == "unit" else service.state_dir / "install.json"
    parent = target.parent
    old_mode = parent.stat().st_mode
    try:
        parent.chmod(old_mode | mode)
        with pytest.raises(HeinzelError, match="could not be verified"):
            service.capture_handover()
    finally:
        parent.chmod(old_mode)


def test_handover_assessment_compares_explicit_target_not_old_callers_version(make, jobs, bin_dir, monkeypatch):
    from heinzel.modules.system.daemon import _service

    runner = Runner(bin_dir)
    clock = Clock()
    service = make(jobs, runner=runner, clock=clock)
    service.install(timedelta(minutes=5))
    marker = service.state_dir / "install.json"
    marker.write_text(json.dumps({**json.loads(marker.read_text()), "version": "0.0.0"}))
    marker_before = marker.read_bytes()
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._boot_identity = lambda: "boot-one"
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._continuity_fingerprint = lambda: "a" * 64
    request = service.request_handover(service.capture_handover())
    assert request.request_id is not None
    expected = tuple((item.qualname, item.origin.distribution, item.origin.version) for item in service._kernel.modules)
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service.tick()
    monkeypatch.setattr(_service, "__version__", "0.0.0")  # caller still has the old core imported
    matched = service.assess_handover(request.request_id, __version__, "a" * 64, expected)
    assert matched.status == "matched"
    assert matched.observed is not None
    assert matched.observed.version == __version__
    before_fields = json.loads(marker_before)
    after_fields = json.loads(marker.read_bytes())
    assert {key: after_fields[key] for key in before_fields if key != "version"} == {
        key: value for key, value in before_fields.items() if key != "version"
    }
    assert after_fields["version"] == __version__
    assert after_fields["handover_id"] == request.request_id
    assert service.assess_handover(request.request_id, "0.0.0", "a" * 64, expected).status == "mismatched"
    assert service.assess_handover(request.request_id, __version__, "b" * 64, expected).status == "mismatched"
    extra = (*expected, ("other-plugin", "other-distribution", "1.0"))
    assert service.assess_handover(request.request_id, __version__, "a" * 64, extra).status == "mismatched"
    heartbeat = service.state_dir / "heartbeat.json"
    saved_heartbeat = heartbeat.read_bytes()
    heartbeat.unlink()
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"
    heartbeat.write_bytes(saved_heartbeat)
    clock.set(10, 30)
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"
    clock.set(10, 2)
    service.pause()
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"
    service.resume()
    runner.codes["print"] = 1
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"
    runner.codes.clear()
    service._unit_paths()[0].write_text("different unit")
    assert service.assess_handover(request.request_id, __version__, "a" * 64, expected).status == "pending"


@pytest.mark.parametrize("changed", ["request", "unit"])
def test_handover_race_does_not_advance_install_marker(make, jobs, bin_dir, monkeypatch, changed):
    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    marker = service.state_dir / "install.json"
    before = marker.read_bytes()
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._boot_identity = lambda: "fixture-boot"
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._continuity_fingerprint = lambda: "a" * 64
    request = service.request_handover(service.capture_handover())
    assert request.request_id is not None
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    observation = service._begin_handover_observation()
    assert observation is not None

    def change_after_validation():
        if changed == "request":
            service._write_state("handover-request.json", {"request_id": "b" * 64, "boot": "fixture-boot"})
        else:
            service._unit_paths()[0].write_text("replacement unit")
        return "a" * 64

    service._continuity_fingerprint = change_after_validation
    service._finish_handover_observation(observation, service._clock())
    service._continuity_fingerprint = lambda: "a" * 64
    assert marker.read_bytes() == before
    assert service.handover_observation(request.request_id) is None


@pytest.mark.parametrize("failed_file", ["install.json", "handover-observation.json"])
def test_interrupted_marker_transaction_does_not_allow_install_to_clear_evidence(
    make, jobs, bin_dir, monkeypatch, failed_file
):
    from heinzel.modules.system.daemon import _service

    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._boot_identity = lambda: "fixture-boot"
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._continuity_fingerprint = lambda: "a" * 64
    request = service.request_handover(service.capture_handover())
    assert request.request_id is not None
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    real_write = _service.write_private

    def interrupted(path, text, **kwargs):
        if path.name == failed_file:
            msg = "injected interrupted transaction"
            raise OSError(msg)
        return real_write(path, text, **kwargs)

    monkeypatch.setattr(_service, "write_private", interrupted)
    service.tick()
    assert (service.state_dir / "handover-pending.json").exists()
    assert service.status().version_mismatch
    assert service.handover_observation(request.request_id) is None
    assert not service.request_handover(service.capture_handover()).requested
    monkeypatch.setattr(_service, "write_private", real_write)
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.install(timedelta(minutes=5))
    assert (service.state_dir / "handover-pending.json").exists()
    assert service.status().version_mismatch


def test_lifecycle_writers_refuse_concurrent_commit(make, jobs, bin_dir):
    from heinzel.modules.system.daemon._runtime import lock

    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    plan = service.capture_handover()
    marker = (service.state_dir / "install.json").read_bytes()
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        assert not service.request_handover(plan).requested
        with pytest.raises(HeinzelError, match="lifecycle is changing"):
            service.install(timedelta(minutes=5))
        with pytest.raises(HeinzelError, match="lifecycle is changing"):
            service.uninstall()
        service._finish_handover_observation(None, service._clock())
    assert (service.state_dir / "install.json").read_bytes() == marker


@pytest.mark.real_disk_syncs
def test_marker_fsync_failure_leaves_pending_even_after_heartbeat(make, jobs, bin_dir, monkeypatch):
    from heinzel.modules.system.daemon import _runtime

    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._boot_identity = lambda: "fixture-boot"
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._continuity_fingerprint = lambda: "a" * 64
    request = service.request_handover(service.capture_handover())
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    original = _runtime.fsync_dir
    failed = []

    def interrupted(directory):
        marker = service.state_dir / "install.json"
        if not failed and marker.exists() and "handover_id" in marker.read_text():
            failed.append(True)
            msg = "injected fsync failure"
            raise OSError(msg)
        return original(directory)

    monkeypatch.setattr(_runtime, "fsync_dir", interrupted)
    service.tick()
    assert failed
    assert (service.state_dir / "heartbeat.json").exists()
    assert (service.state_dir / "handover-pending.json").exists()
    assert service.status().version_mismatch
    assert request.request_id is not None
    assert service.handover_observation(request.request_id) is None


def test_inaccessible_pending_marker_denies_lifecycle_and_status(make, bin_dir, monkeypatch):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    plan = service.capture_handover()
    original = Path.lstat

    def inaccessible(path, *args, **kwargs):
        if path == service.state_dir / "handover-pending.json":
            raise PermissionError
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", inaccessible)
    assert service.status().version_mismatch
    assert not service.request_handover(plan).requested
    assert service.handover_observation("a" * 64) is None


def test_admission_guard_blocks_another_process_lifecycle_writer(make, bin_dir):

    service = make(runner=Runner(bin_dir))
    lock_path = service.state_dir / "lifecycle.lock"
    script = "import fcntl,sys; f=open(sys.argv[1], 'a'); fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)"
    with service.admission_guard():
        blocked = subprocess.run(
            [sys.executable, "-c", script, str(lock_path)], capture_output=True, check=False, timeout=process_hang()
        )
        assert blocked.returncode != 0
        assert b"BlockingIOError" in blocked.stderr
    available = subprocess.run(
        [sys.executable, "-c", script, str(lock_path)], capture_output=True, check=False, timeout=process_hang()
    )
    assert available.returncode == 0


def test_external_mutation_lock_prevents_tick_jobs(make, jobs, calls, bin_dir):
    """Another writer holds the lifecycle lock: a tick runs nothing.

    The writer is a second open file description of the lock in this process, which `flock` treats as another
    holder; no child interpreter has to start, so a loaded machine can't make it miss the unit timeout.
    """
    import fcntl

    service = make(jobs, runner=Runner(bin_dir))
    lock_path = service.state_dir / "lifecycle.lock"
    lock_path.parent.mkdir(parents=True)
    with lock_path.open("a") as writer:
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = service.tick()
    assert report.locked
    assert not report.runs
    assert not calls


def test_tick_blocks_mutation_and_pause_remains_available(make, jobs, bin_dir, monkeypatch, tmp_path):

    service = make(jobs, runner=Runner(bin_dir))
    entered, release = threading.Event(), threading.Event()
    reports = []

    def running(*_args):
        entered.set()
        assert release.wait(timeout=scaled(5))
        return []

    monkeypatch.setattr(service, "_run", running)
    thread = threading.Thread(target=lambda: reports.append(service.tick()))
    thread.start()
    try:
        assert entered.wait(timeout=scaled(5))
        invoked = []
        with (
            pytest.raises(HeinzelError, match="lifecycle is changing"),
            service.mutation_guard(lambda: False, lambda: "a" * 64),
        ):
            invoked.append("uv")
        assert not invoked
        sentinel = tmp_path / "unsafe-mutation"
        script = (
            "import fcntl,sys; from pathlib import Path; f=open(sys.argv[1], 'a'); "
            "fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); Path(sys.argv[2]).touch()"
        )
        child = subprocess.run(
            [sys.executable, "-c", script, str(service.state_dir / "lifecycle.lock"), str(sentinel)],
            capture_output=True,
            check=False,
            timeout=process_hang(),
        )
        assert child.returncode != 0
        assert b"BlockingIOError" in child.stderr
        assert not sentinel.exists()
        assert service.pause().paused
    finally:
        release.set()
        thread.join(timeout=scaled(5))
    assert not thread.is_alive()
    assert reports
    assert service.paused


def test_pending_or_unreadable_mutation_state_refuses_tick(make, jobs, calls, bin_dir, monkeypatch):
    service = make(jobs, runner=Runner(bin_dir))
    pending = service.state_dir / "mutation-pending.json"
    pending.parent.mkdir(parents=True)
    pending.write_text("uncertain")
    assert service.tick().locked
    pending.unlink()
    original = Path.lstat

    def inaccessible(path, *args, **kwargs):
        if path == pending:
            raise PermissionError
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", inaccessible)
    assert service.tick().locked
    assert not calls


def test_later_heartbeat_covers_prior_handover():
    from heinzel.modules.system.daemon._service import _heartbeat_covers

    tick = "2026-10-30T10:02:00+00:00"
    assert _heartbeat_covers({"last_tick": "2026-10-30T10:03:00+00:00", "version": "1.0"}, tick, "1.0")
    assert not _heartbeat_covers({"last_tick": "2026-10-30T10:01:00+00:00", "version": "1.0"}, tick, "1.0")
    assert not _heartbeat_covers({"last_tick": "2026-10-30T10:03:00+00:00", "version": "0.9"}, tick, "1.0")


@pytest.mark.parametrize("changed", ["request", "unit", "fingerprint"])
def test_change_during_marker_commit_keeps_transaction_denied(make, jobs, bin_dir, monkeypatch, changed):
    from heinzel.modules.system.daemon import _service

    service = make(jobs, runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._boot_identity = lambda: "fixture-boot"
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._continuity_fingerprint = lambda: "a" * 64
    request = service.request_handover(service.capture_handover())
    assert request.request_id is not None
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    real_write = _service.write_private

    def interleaved(path, text, **kwargs):
        result = real_write(path, text, **kwargs)
        if path.name == "install.json":
            if changed == "request":
                service._write_state("handover-request.json", {"request_id": "b" * 64})
            elif changed == "unit":
                service._unit_paths()[0].write_text("replacement unit")
            else:
                service._continuity_fingerprint = lambda: "b" * 64
        return result

    monkeypatch.setattr(_service, "write_private", interleaved)
    service.tick()
    assert (service.state_dir / "handover-pending.json").exists()
    assert service.status().version_mismatch
    assert service.handover_observation(request.request_id) is None


def test_mutation_scope_commits_verified_checkpoint_and_requests_active_handover(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    service._continuity_fingerprint = lambda: "a" * 64
    service._boot_identity = lambda: "fixture-boot"
    service._birth_fence = lambda: {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        plan = scope.capture()
        assert plan.active
        assert not service.request_handover(plan).requested  # the outer scope owns the nonreentrant lock
        scope.verified_complete("a" * 64)
        assert scope.request(plan).requested
        assert (service.state_dir / "mutation-pending.json").exists()
    assert not (service.state_dir / "mutation-pending.json").exists()
    assert service.status().version_mismatch  # request alone is not a fresh tick
    with pytest.raises(HeinzelError, match="scope is unavailable"):
        scope.capture()


OUTSIDE_DESKTOP = (
    "hz's background service belongs to the desktop session. Run this in a terminal on that Mac; nothing was changed."
)


@pytest.mark.parametrize("tool_changed", [False, True])
def test_a_capture_refused_outside_the_desktop_session_leaves_no_marker_unless_the_tool_changed(
    make, bin_dir, tool_changed
):
    from heinzel.kernel import ProcessOutcome

    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    generation = ["a" * 64]
    service._continuity_fingerprint = lambda: generation[0]
    desktop = service._quiescence_probe

    def over_ssh(command):
        if command[-1] != "managername":
            return desktop(command)
        if tool_changed:
            generation[0] = "c" * 64
        return ProcessOutcome(0, "Background\n", "")

    service._quiescence_probe = over_ssh

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            scope.capture()

    with pytest.raises(HeinzelError, match=OUTSIDE_DESKTOP):
        attempt()
    assert (service.state_dir / "mutation-pending.json").exists() == tool_changed


def test_status_over_ssh_reads_the_owned_loaded_daemon_but_list_and_changes_stay_desktop_only(make, bin_dir):
    from heinzel.kernel import ProcessOutcome

    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    desktop = service._quiescence_probe
    service._quiescence_probe = lambda command: (
        ProcessOutcome(0, "Background\n", "") if command[-1] == "managername" else desktop(command)
    )

    status = service.status()

    assert status.owned
    assert status.loaded
    for command in (["/bin/launchctl", "list"], ["/bin/launchctl", "bootout", f"gui/{service._uid()}/{LABEL}"]):
        with pytest.raises(HeinzelError, match=OUTSIDE_DESKTOP):
            service.owned_manager_command(command)


@pytest.mark.parametrize(
    ("name", "uid"),
    [((1, ""), "501\n"), ((0, ""), "501\n"), ((0, "Background\n"), "502\n"), ((0, "Aqua\n"), "502\n")],
)
def test_an_unreadable_or_foreign_manager_keeps_the_general_refusal(make, bin_dir, name, uid):
    from heinzel.kernel import ProcessOutcome

    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    service._quiescence_probe = lambda command: (
        ProcessOutcome(name[0], name[1], "") if command[-1] == "managername" else ProcessOutcome(0, uid, "")
    )

    with pytest.raises(HeinzelError, match="user service manager cannot be verified; nothing was changed"):
        service.owned_manager_command(["/bin/launchctl", "list"])


def _gui_domain(uid=501, *, session="Aqua", owner=None, handle=100002):
    """What `launchctl print gui/UID` starts with on macOS 27, services shortened."""
    return (
        f"gui/{uid} = {{\n\ttype = login\n\thandle = {handle}\n\tcreator = loginwindow[175]\n"
        f"\tsession = {session}\n\tsecurity context = {{\n\t\tuid = {owner or uid}\n\t\tasid = {handle}\n\t}}\n"
        "\n\tservices = {\n\t\t       0      - \tcom.example.other\n\t}\n}\n"
    )


def _over_ssh(service, domains, *, manager_uid="501\n"):
    """Answer as launchd does to an SSH process; `domains` are the answers to `print gui/UID`, the last one repeats."""
    from heinzel.kernel import ProcessOutcome

    desktop, asked = service._quiescence_probe, []

    def probe(command):
        asked.append(command)
        if command[1] == "managername":
            return ProcessOutcome(0, "Background\n", "")
        if command[1] == "manageruid":
            return ProcessOutcome(0, manager_uid, "")
        if command[1:] == ["print", "gui/501"]:
            answer = domains.pop(0) if len(domains) > 1 else domains[0]
            return answer if isinstance(answer, ProcessOutcome) else ProcessOutcome(0, answer, "")
        return desktop(command)

    service._quiescence_probe = probe
    return asked


@pytest.mark.parametrize("mode", ["tick", "resident"])
def test_a_verified_change_over_ssh_hands_the_daemon_over_in_the_users_gui_domain(make, bin_dir, mode):
    """`hz system plugin add --confirm` over SSH: the exact owned job of the logged-in desktop is restarted (mcyom)."""
    runner = Runner(bin_dir)
    service = make(runner=runner, mode=mode)
    service.install(timedelta(minutes=5))
    service._continuity_fingerprint = lambda: "a" * 64
    _over_ssh(service, [_gui_domain()])
    runner.commands.clear()

    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        plan = scope.capture()
        scope.verified_complete("a" * 64)
        assert scope.request(plan).requested

    assert plan.active
    assert not (service.state_dir / "mutation-pending.json").exists()
    assert [command[-1] for command in runner.commands if "kickstart" in command] == [f"gui/501/{LABEL}"]


@pytest.mark.parametrize(
    "domain",
    [
        "missing",
        "truncated",
        "timeout",
        "empty",
        _gui_domain(502),
        _gui_domain(owner=502),
        _gui_domain(session="Background"),
        _gui_domain().replace("type = login", "type = user"),
        _gui_domain().replace("\thandle = 100002\n", ""),
        "warning\n" + _gui_domain(),
        _gui_domain().replace("\tsession = Aqua\n", "") + "\tsession = Aqua\n",
    ],
)
def test_a_change_over_ssh_without_a_proven_gui_login_changes_nothing(make, bin_dir, domain):
    from heinzel.kernel import ProcessOutcome

    answers = {
        "missing": ProcessOutcome(112, "", "Could not find domain for user gui: 501"),
        "truncated": ProcessOutcome(0, _gui_domain(), "", truncated=True),
        "timeout": ProcessOutcome(None, "", ""),
        "empty": ProcessOutcome(0, "", ""),
    }
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    service._continuity_fingerprint = lambda: "a" * 64
    _over_ssh(service, [answers.get(domain, domain)])
    runner.commands.clear()

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            scope.capture()

    with pytest.raises(HeinzelError, match=OUTSIDE_DESKTOP):
        attempt()
    assert not (service.state_dir / "mutation-pending.json").exists()
    assert runner.commands == []


def test_a_change_over_ssh_refuses_another_manager_user_and_a_changed_login(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    command = ["/bin/launchctl", "kickstart", f"gui/501/{LABEL}"]
    desktop = service._quiescence_probe

    _over_ssh(service, [_gui_domain()], manager_uid="0\n")
    with pytest.raises(HeinzelError, match="cannot be verified; the daemon was not asked to restart"):
        service.owned_manager_command(command, handover=True)

    for after in (_gui_domain(handle=100777), "", "unreadable"):  # another login, none, or no answer to trust
        service._quiescence_probe = desktop
        _over_ssh(service, [_gui_domain(), after])
        with pytest.raises(HeinzelError, match="uncertain; inspect its actual state"):
            service.owned_manager_command(command, handover=True)


def _daemon_state(service):
    """Every file of the daemon's state and definitions with its bytes; a lock file says nothing about the state."""
    roots = (service.state_dir, service.unit_dir)
    files = (path for root in roots for path in root.rglob("*") if path.is_file() and path.suffix != ".lock")
    return {path: path.read_bytes() for path in files}


@pytest.mark.parametrize("mode", ["tick", "resident"])
@pytest.mark.parametrize("change", ["install", "uninstall", "restart", "repair", "offline removal"])
def test_every_service_change_over_ssh_refuses_before_it_writes_anything(make, bin_dir, mode, change):
    """Only a package change hands over by SSH: uninstall once wrote its gate, then had `bootout` refused (#1438)."""
    runner = Runner(bin_dir)
    service = make(runner=runner, mode=mode)
    service.install(timedelta(minutes=5))
    asked = _over_ssh(service, [_gui_domain()])
    service._desktop_session = service._launchd_session
    before = _daemon_state(service)
    runner.commands.clear()

    def remove_offline():
        with service.offline_removal_guard(bin_dir):
            pytest.fail("an offline removal must not begin")

    changes = {
        "install": lambda: service.install(timedelta(minutes=10)),
        "uninstall": service.uninstall,
        "restart": service.restart,
        "repair": service._restart_for_repair,
        "offline removal": remove_offline,
    }
    with pytest.raises(HeinzelError, match=OUTSIDE_DESKTOP):
        changes[change]()

    assert _daemon_state(service) == before  # the error is true
    assert not list(service.state_dir.glob("*pending*"))
    assert not service._handover_pending()
    assert runner.verbs() == []
    assert ["/bin/launchctl", "print", "gui/501"] not in asked  # no exception was even considered


def test_a_daemon_paused_and_resumed_over_ssh_asks_no_manager_and_leaves_no_gate(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    before = _daemon_state(service)
    asked = _over_ssh(service, [_gui_domain()])
    assert service.pause().paused
    assert not service.resume().paused
    assert _daemon_state(service) == before
    assert asked == []


def test_after_a_refused_uninstall_over_ssh_the_desktop_can_still_uninstall(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    desktop = service._quiescence_probe
    _over_ssh(service, [_gui_domain()])
    with pytest.raises(HeinzelError, match="nothing was changed"):
        service.uninstall()
    service._quiescence_probe = desktop
    assert service.uninstall().removed


def test_a_login_that_ends_before_the_handover_says_the_daemon_was_not_asked(make, bin_dir):
    """The package has changed by then, so "nothing was changed" would be false; its gate stays for recovery."""
    from heinzel.modules.system._handover import PendingHandoverError

    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    service._continuity_fingerprint = lambda: "a" * 64
    # Two captures read the login before and after; the restart then finds none.
    _over_ssh(service, [_gui_domain()] * 4 + [""])
    runner.commands.clear()

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            plan = scope.capture()
            scope.verified_complete("a" * 64)
            scope.request(plan)

    with pytest.raises(PendingHandoverError, match="the daemon was not asked to restart") as refused:
        attempt()
    assert "nothing was changed" not in str(refused.value)
    assert (service.state_dir / "mutation-pending.json").exists()
    assert not [command for command in runner.commands if "kickstart" in command]


@pytest.mark.parametrize(
    "arguments",
    [
        ["list"],
        ["print", "gui/501"],
        ["print", "gui/501/com.example.other"],
        ["print", f"gui/502/{LABEL}"],
        ["kickstart", "gui/501/com.example.other"],
        ["kickstart", "-p", f"gui/501/{LABEL}"],
        ["kickstart", "-k", f"gui/501/{LABEL}", "extra"],
        ["bootout", f"gui/501/{LABEL}"],
        ["bootstrap", "gui/501", "unit.plist"],
        ["enable", f"gui/501/{LABEL}"],
    ],
)
def test_every_other_manager_command_over_ssh_stays_desktop_only(make, bin_dir, arguments):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    command = ["/bin/launchctl", *arguments]
    asked = _over_ssh(service, [_gui_domain()])
    for handover in (False, True):
        with pytest.raises(HeinzelError, match="background service belongs to the desktop session") as refused:
            service.owned_manager_command(command, handover=handover)
        assert getattr(refused.value, "outside_desktop_session", False)
    assert command not in asked


@pytest.mark.parametrize("change", ["uninstall", "restart"])
def test_a_change_over_ssh_says_where_to_run_it_and_promises_nothing_else(make, bin_dir, change):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    _over_ssh(service, [_gui_domain()])
    with pytest.raises(HeinzelError) as refused:
        getattr(service, change)()
    assert str(refused.value) == OUTSIDE_DESKTOP


@pytest.mark.parametrize("state", ["off", "paused"])
def test_mutation_scope_preserves_inactive_daemon(make, bin_dir, state):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    if state == "paused":
        service.install(timedelta(minutes=5))
        service.pause()
    service._continuity_fingerprint = lambda: "a" * 64
    runner.commands.clear()
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        plan = scope.capture()
        assert not plan.active
        scope.verified_complete("a" * 64)
        assert not scope.request(plan).requested
    assert service.paused == (state == "paused")
    assert all("kickstart" not in command and "try-restart" not in command for command in runner.commands)


def test_plain_sdk_mutation_does_not_seed_a_missing_checkpoint(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    with service.mutation_guard(lambda: False, lambda: "b" * 64) as scope:
        plan = scope.capture()
        scope.verified_complete("a" * 64)
        assert not scope.request(plan).requested
    assert not (service.state_dir / "mutation-pending.json").exists()


def test_mutation_scope_refuses_checkpoint_creation_for_plain_sdk(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    checkpoint = [False]

    def attempt():
        with service.mutation_guard(lambda: checkpoint[0], lambda: "b" * 64) as scope:
            scope.capture()
            checkpoint[0] = True
            scope.verified_complete("a" * 64)

    with pytest.raises(HeinzelError, match="durable checkpoint"):
        attempt()
    assert (service.state_dir / "mutation-pending.json").exists()


def test_mutation_scope_rejects_changed_token_and_replay(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            scope.capture()
            service._write_state("mutation-pending.json", {"token": "b" * 64})
            scope.verified_complete("a" * 64)

    with pytest.raises(HeinzelError, match="pending token changed"):
        attempt()
    assert (service.state_dir / "mutation-pending.json").exists()
    with pytest.raises(HeinzelError, match="requires recovery"), service.mutation_guard(lambda: True, lambda: "b" * 64):
        pytest.fail("pending mutation must not be replayed")


def test_unreadable_handover_request_keeps_legacy_marker_denied(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    service._write_state("heartbeat.json", {"last_tick": service._clock().isoformat(), "version": __version__})
    (service.state_dir / "handover-request.json").write_text("{")
    assert service.status().version_mismatch


@pytest.mark.parametrize("failure", ["different_generation", "different_plan", "missing_request"])
def test_mutation_scope_keeps_pending_on_incomplete_or_mismatched_completion(make, bin_dir, failure):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            plan = scope.capture()
            if failure == "different_generation":
                scope.verified_complete("b" * 64)
            else:
                scope.verified_complete("a" * 64)
                if failure == "different_plan":
                    scope.request(type(plan)(plan.active, plan.platform, plan.unit_signature))

    with pytest.raises(HeinzelError):
        attempt()
    assert (service.state_dir / "mutation-pending.json").exists()
    with pytest.raises(HeinzelError, match="requires recovery"), service.admission_guard():
        pytest.fail("an uncertain mutation must block admission")


def test_mutation_scope_refuses_handover_if_generation_changes_after_verification(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    current = ["a" * 64]
    service._continuity_fingerprint = lambda: current[0]
    runner.commands.clear()

    def attempt():
        with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
            plan = scope.capture()
            scope.verified_complete("a" * 64)
            current[0] = "b" * 64
            scope.request(plan)

    with pytest.raises(HeinzelError, match="generation or its durable checkpoint"):
        attempt()
    assert (service.state_dir / "mutation-pending.json").exists()
    assert all("kickstart" not in command for command in runner.commands)


def test_user_daemon_factory_uses_the_kernel_installation_fingerprint(settings, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from heinzel.kernel import Installation
    from heinzel.modules.system.daemon import _service

    marker = "a" * 64
    fake_installation = SimpleNamespace(startup_fingerprint=lambda: marker)
    fake_kernel = SimpleNamespace(
        resolve=lambda kind: fake_installation if kind is Installation else None, provides=lambda _kind: False
    )
    fake_config = SimpleNamespace(
        files=(),
        settings=lambda kind, section: settings if kind is _service.Settings else DaemonSettings(unit_dir=tmp_path),
    )
    monkeypatch.setattr(_service.Config, "load", lambda path: fake_config)
    service = DaemonService.for_user(fake_kernel)
    assert service._continuity_fingerprint() == marker


@pytest.mark.parametrize("changed", [False, True])
def test_abort_unchanged_requires_exact_original_identity(make, bin_dir, changed):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    identity = ["b" * 64]

    def attempt():
        with service.mutation_guard(lambda: True, lambda: identity[0]) as scope:
            scope.capture()
            if changed:
                identity[0] = "c" * 64
            scope.abort_unchanged()

    if changed:
        with pytest.raises(HeinzelError, match="identity changed"):
            attempt()
        assert (service.state_dir / "mutation-pending.json").exists()
    else:
        attempt()
        assert not (service.state_dir / "mutation-pending.json").exists()


def test_finish_without_handover_closes_a_verified_mutation_and_never_requests_one(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        scope.capture()
        scope.verified_complete("a" * 64)
        scope.finish_without_handover()
        assert scope.requested is False
        with pytest.raises(HeinzelError, match="unavailable or its pending token changed"):
            scope.request(scope.plan)
    assert not (service.state_dir / "mutation-pending.json").exists()


def test_finish_without_handover_refuses_a_mutation_nobody_verified(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        scope.capture()
        with pytest.raises(HeinzelError, match="not verified"):
            scope.finish_without_handover()
        scope.abort_unchanged()
    assert not (service.state_dir / "mutation-pending.json").exists()  # the refused finish left it open until aborted


@pytest.mark.parametrize("answer", ["asked", "refused"])
def test_finish_unproven_closes_the_change_and_asks_for_the_restart_all_the_same(make, bin_dir, monkeypatch, answer):
    """Left open, it held web server, daemon and app on a version whose files uv had replaced."""
    from heinzel.kernel import DaemonHandoverRequest

    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    bound = []

    def request(plan, mutation=None):
        bound.append(mutation)
        if answer == "refused":
            msg = "The manager did not answer."
            raise HeinzelError(msg)
        return DaemonHandoverRequest(requested=True, reason="asked")

    monkeypatch.setattr(service, "_request_handover_locked", request)
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        plan = scope.capture()
        found = scope.finish_unproven(plan, restart=True)
        assert found.requested is (answer == "asked")
        assert bound == [None]  # bound to no generation: none was proven
        with pytest.raises(HeinzelError):
            scope.finish_unproven(plan, restart=True)  # once
    assert not (service.state_dir / "mutation-pending.json").exists()


def _fresh_quiescence_target(service, tmp_path):
    from heinzel import Progress
    from heinzel.kernel import Installation

    store = tmp_path / "selected-store"
    binary = tmp_path / "selected-bin"
    store.mkdir()
    binary.mkdir()
    service._quiescence_installation = Installation(Progress(), prefix=store / "heinzel", uv="uv")
    return binary


def test_quiescent_accepts_only_verified_gui_absence_under_admission(make, bin_dir, tmp_path):
    from heinzel.kernel import ProcessOutcome

    service = make(runner=Runner(bin_dir))
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    calls = []
    service._host_boot = lambda: ("11111111-1111-4111-8111-111111111111", None)
    marker = service.state_dir / "standard-install-pending.json"

    def probe(command):
        calls.append(command)
        output = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID\tStatus\tLabel\n-\t0\tother.service\n"}
        return ProcessOutcome(0, output[command[1]], "")

    service._quiescence_probe = probe
    with service.quiescence_guard(selected_bin):
        scoped_record = marker.read_bytes()
        assert not service.request_handover(service.capture_handover()).requested
        installation = service._quiescence_installation
        prefix = installation.prefix
        (prefix / "bin").mkdir(parents=True)
        (prefix / "bin/hz").write_text("fixture")
        (selected_bin / "hz").symlink_to(prefix / "bin/hz")
        (prefix / "uv-receipt.toml").write_text(
            '[tool]\nrequirements=[{name="heinzel"}]\nentrypoints=[{name="hz",install-path='
            + repr(str(selected_bin / "hz"))
            + "}]\n"
        )
        installation.record_startup_state(expected=installation.startup_fingerprint())
    assert [command[1] for command in calls] == ["managername", "manageruid", "list", "managername", "manageruid"] * 2
    assert not service._handover_pending()
    # Even a matching checkpoint cannot identify a token-only writer or prove its uv subprocess ended.
    service._write_state(marker.name, {"token": "a" * 64})
    legacy_record = marker.read_bytes()
    with pytest.raises(HeinzelError):
        service.recover_quiescent_install(selected_bin)
    assert marker.read_bytes() == legacy_record

    # This installer still belongs to the original process group. Only the later boot proves it ended.
    marker.write_bytes(scoped_record)
    with pytest.raises(HeinzelError):
        service.recover_quiescent_install(selected_bin)
    assert marker.read_bytes() == scoped_record
    service._host_boot = lambda: ("22222222-2222-4222-8222-222222222222", None)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(installation, "startup_state_matches", lambda: False)
        with pytest.raises(HeinzelError, match="could not be verified"):
            service.recover_quiescent_install(selected_bin)
    assert service._handover_pending()
    service.recover_quiescent_install(selected_bin)
    assert not service._handover_pending()


@pytest.mark.parametrize(
    "failure", ["background", "wrong_uid", "loaded", "malformed", "truncated", "error", "changed_context"]
)
def test_quiescent_denies_ambiguous_or_present_manager_state(make, bin_dir, tmp_path, failure):
    from heinzel.kernel import ProcessOutcome

    service = make(runner=Runner(bin_dir))
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    count = []

    def probe(command):
        count.append(command[1])
        name = (
            "Background\n" if failure == "background" or (failure == "changed_context" and len(count) > 3) else "Aqua\n"
        )
        uid = "502\n" if failure == "wrong_uid" else "501\n"
        listing = "PID\tStatus\tLabel\n"
        if failure == "loaded":
            listing += f"-\t0\t{LABEL}\n"
        if failure == "malformed":
            listing += "not-three-columns\n"
        return ProcessOutcome(
            1 if failure == "error" else 0,
            {"managername": name, "manageruid": uid, "list": listing}[command[1]],
            "",
            truncated=failure == "truncated",
        )

    service._quiescence_probe = probe
    with pytest.raises(HeinzelError, match="not proven quiescent") as refused, service.quiescence_guard(selected_bin):
        pytest.fail("ambiguous manager state must deny")
    expected = {
        "background": "desktop session",
        "wrong_uid": "desktop session",
        "changed_context": "desktop session",
        "loaded": "did not confirm daemon absence",
        "malformed": "did not confirm daemon absence",
        "truncated": "inspection failed",
        "error": "inspection failed",
    }
    assert expected[failure] in str(refused.value)
    assert "uvx --from heinzel hz system daemon status" in str(refused.value)


@pytest.mark.parametrize("kind", ["unit", "marker", "request", "pending", "symlink"])
def test_quiescent_refuses_any_existing_daemon_artifact(make, bin_dir, tmp_path, kind):
    service = make(runner=Runner(bin_dir))
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    if kind in {"unit", "symlink"}:
        path = service._unit_paths()[0]
        path.parent.mkdir(parents=True)
    else:
        name = {"marker": "install.json", "request": "handover-request.json", "pending": "mutation-pending.json"}[kind]
        path = service.state_dir / name
        path.parent.mkdir(parents=True)
    if kind == "symlink":
        path.symlink_to(tmp_path / "missing")
    else:
        path.write_text("uncertain")
    with pytest.raises(HeinzelError) as refused, service.quiescence_guard(selected_bin):
        pytest.fail("existing or uncertain daemon artifacts must deny")
    expected = {
        "request": "previous daemon or installation transaction",
        "pending": "daemon lifecycle is changing",
    }.get(kind, "retained daemon unit")
    assert expected in str(refused.value)


def test_quiescent_refuses_writable_unit_parent_before_manager_query(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir))
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    service.unit_dir.mkdir(parents=True)
    old_mode = service.unit_dir.stat().st_mode
    service.unit_dir.chmod(old_mode | 0o002)
    calls = []

    def probe(command):
        from heinzel.kernel import ProcessOutcome

        calls.append(command)
        return ProcessOutcome(0, "", "")

    service._quiescence_probe = probe
    try:
        with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(selected_bin):
            pytest.fail("writable unit parent must deny")
    finally:
        service.unit_dir.chmod(old_mode)
    assert not calls


def test_quiescence_reader_bounds_an_owned_child_output():

    from heinzel.modules.system.daemon._service import _quiescence_command

    result = _quiescence_command([sys.executable, "-c", "print('x' * 1100000)"])
    assert result.truncated
    assert result.returncode is None


@pytest.fixture
def stopped_tool_daemon(make, bin_dir, request):
    service = make(runner=Runner(bin_dir), platform=getattr(request, "param", "darwin"))
    service.install(timedelta(minutes=5))
    return service


@pytest.mark.parametrize("paused", [False, True])
@pytest.mark.parametrize("removed", [False, True])
def test_quiescence_preserves_owned_stopped_unit_and_pause_state(stopped_tool_daemon, bin_dir, paused, removed):
    from heinzel.kernel import ProcessOutcome

    service = stopped_tool_daemon
    prefix = service._quiescence_installation.prefix
    if paused:
        service.pause()
    unit = service._unit_paths()[0]
    before = unit.read_bytes()
    marker = service.state_dir / "install.json"
    marker_before = marker.read_bytes()
    if removed:
        shutil.rmtree(prefix)
        (bin_dir / "hz").unlink()

    def probe(command):
        output = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID\tStatus\tLabel\n"}
        return ProcessOutcome(0, output[command[1]], "")

    service._quiescence_probe = probe
    with service.quiescence_guard(bin_dir):
        assert unit.read_bytes() == before
        assert marker.read_bytes() == marker_before
        if removed:
            _record_quiescent_tool(prefix, bin_dir)
        if paused:
            with pytest.raises(HeinzelError, match="lifecycle is changing"):
                service.resume()
    assert service.paused == paused
    assert unit.read_bytes() == before
    assert marker.read_bytes() == marker_before


@pytest.mark.parametrize(
    "artifact", ["prefix_link", "prefix_writable", "partial_prefix", "receipt", "unit", "unit_mode", "marker"]
)
def test_removed_tool_retained_unit_rejects_invalid_artifacts(stopped_tool_daemon, bin_dir, tmp_path, artifact):
    service = stopped_tool_daemon
    prefix = service._quiescence_installation.prefix
    shutil.rmtree(prefix)
    (bin_dir / "hz").unlink()
    unit = service._unit_paths()[0]
    marker = service.state_dir / "install.json"
    if artifact == "prefix_link":
        other = tmp_path / "other"
        other.mkdir()
        prefix.symlink_to(other, target_is_directory=True)
    elif artifact in {"prefix_writable", "partial_prefix"}:
        prefix.mkdir()
        if artifact == "prefix_writable":
            prefix.chmod(0o777)
    elif artifact == "receipt":
        _record_quiescent_tool(prefix, bin_dir)
        (prefix / "uv-receipt.toml").write_text('[tool]\nrequirements=[{name="other"}]\n')
    elif artifact == "unit":
        unit.write_text(unit.read_text() + "modified")
    elif artifact == "unit_mode":
        unit.chmod(0o666)
    else:
        data = json.loads(marker.read_text())
        data["executable"] = str(tmp_path / "other-hz")
        marker.write_text(json.dumps(data))
    service._quiescence_probe = lambda _command: pytest.fail("invalid artifacts must deny before manager queries")
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(bin_dir):
        pytest.fail("invalid retained daemon artifacts must deny")


@pytest.mark.parametrize("shim", ["hz", "heinzel", "hz-install"])
def test_removed_tool_rejects_leftover_shims(stopped_tool_daemon, bin_dir, shim):
    service = stopped_tool_daemon
    prefix = service._quiescence_installation.prefix
    shutil.rmtree(prefix)
    (bin_dir / "hz").unlink()
    (bin_dir / shim).symlink_to(prefix / "bin" / shim)
    service._quiescence_probe = lambda _command: pytest.fail("leftover shims must deny before manager queries")
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(bin_dir):
        pytest.fail("even a broken leftover shim must deny")


@pytest.mark.parametrize("stopped_tool_daemon", ["linux"], indirect=True)
def test_removed_tool_does_not_change_linux_retained_unit_policy(stopped_tool_daemon, bin_dir):
    service = stopped_tool_daemon
    assert service._quiescence_unit_state(bin_dir)
    shutil.rmtree(service._quiescence_installation.prefix)
    (bin_dir / "hz").unlink()
    assert not service._quiescence_unit_state(bin_dir)


@pytest.mark.parametrize("manager", ["loaded", "unknown", "malformed"])
def test_removed_tool_retained_unit_still_requires_actual_manager_absence(stopped_tool_daemon, bin_dir, manager):
    from heinzel.kernel import ProcessOutcome

    service = stopped_tool_daemon
    shutil.rmtree(service._quiescence_installation.prefix)
    (bin_dir / "hz").unlink()
    outputs = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID Status Label\n"}
    if manager != "unknown":
        outputs["list"] += f"4242 0 {LABEL}\n" if manager == "loaded" else "invalid\n"
    service._quiescence_probe = lambda command: ProcessOutcome(
        1 if manager == "unknown" else 0, outputs[command[1]], ""
    )
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(bin_dir):
        pytest.fail("retained files cannot substitute for manager absence")


@pytest.mark.parametrize(
    "pending",
    ["handover-pending.json", "handover-request.json", "mutation-pending.json", "standard-install-pending.json"],
)
def test_removed_tool_retained_unit_denies_pending_lifecycle_state(stopped_tool_daemon, bin_dir, pending):
    service = stopped_tool_daemon
    shutil.rmtree(service._quiescence_installation.prefix)
    (bin_dir / "hz").unlink()
    (service.state_dir / pending).write_text("{}")
    service._quiescence_probe = lambda _command: pytest.fail("pending lifecycle state must deny before manager queries")
    with pytest.raises(HeinzelError), service.quiescence_guard(bin_dir):
        pytest.fail("retained files must not bypass pending lifecycle state")


@pytest.mark.parametrize("replacement", ["missing", "incomplete"])
def test_retained_unit_reinstall_cannot_complete_without_verified_replacement(
    stopped_tool_daemon, bin_dir, replacement
):
    from heinzel.kernel import ProcessOutcome

    service = stopped_tool_daemon
    prefix = service._quiescence_installation.prefix
    shutil.rmtree(prefix)
    (bin_dir / "hz").unlink()
    unchanged = {path: path.read_bytes() for path in [*service._unit_paths(), service.state_dir / "install.json"]}
    outputs = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID Status Label\n"}
    service._quiescence_probe = lambda command: ProcessOutcome(0, outputs[command[1]], "")
    admitted = []

    def attempt():
        with service.quiescence_guard(bin_dir):
            admitted.append(True)
            if replacement == "incomplete":
                prefix.mkdir()

    with pytest.raises(HeinzelError, match="Cannot verify the running uv tool"):
        attempt()
    assert admitted == [True]
    assert (service.state_dir / "standard-install-pending.json").is_file()
    assert all(path.read_bytes() == payload for path, payload in unchanged.items())


def test_quiescence_refuses_symlinked_selected_prefix(make, tmp_path):
    service = make()
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    prefix = service._quiescence_installation.prefix
    other = tmp_path / "other" / "heinzel"
    other.mkdir(parents=True)
    prefix.symlink_to(other, target_is_directory=True)
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(selected_bin):
        pass


def test_quiescence_refuses_unknown_platform_before_manager_query(make, tmp_path):
    service = make()
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    service._platform = "freebsd"
    service._quiescence_probe = lambda _command: pytest.fail("unexpected manager query")
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(selected_bin):
        pass


def test_quiescence_interrupted_install_retains_pending(make, tmp_path):
    from heinzel.kernel import ProcessOutcome

    service = make()
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    output = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID\tStatus\tLabel\n"}
    service._quiescence_probe = lambda command: ProcessOutcome(0, output[command[1]], "")

    def interrupted():
        with service.quiescence_guard(selected_bin):
            assert service._handover_pending()
            msg = "interrupted"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="interrupted"):
        interrupted()
    assert service._handover_pending()
    with pytest.raises(HeinzelError, match="requires recovery"), service.quiescence_guard(selected_bin):
        pass


@pytest.mark.parametrize("pending", ["standard-install-pending.json", "mutation-pending.json", "handover-pending.json"])
@pytest.mark.parametrize("operation", ["install", "restart", "uninstall"])
def test_pending_transaction_denies_manager_writers_without_effect(make, bin_dir, pending, operation):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    unit = service._unit_paths()[0]
    marker = service.state_dir / "install.json"
    original_unit, original_marker = unit.read_bytes(), marker.read_bytes()
    pending_path = service.state_dir / pending
    pending_path.write_text('{"token":"fixture"}')
    before = pending_path.read_bytes()
    runner.commands.clear()
    writer = {
        "install": lambda: service.install(timedelta(minutes=5)),
        "restart": service.restart,
        "uninstall": service.uninstall,
    }[operation]
    with pytest.raises(HeinzelError, match="requires recovery"):
        writer()
    assert runner.commands == []
    assert unit.read_bytes() == original_unit
    assert marker.read_bytes() == original_marker
    assert pending_path.read_bytes() == before
    service.pause()
    assert service.paused


@pytest.mark.parametrize("operation", ["install", "restart", "uninstall"])
def test_writer_rechecks_pending_after_acquiring_lifecycle_lock(make, bin_dir, monkeypatch, operation):
    from contextlib import contextmanager

    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(timedelta(minutes=5))
    unit = service._unit_paths()[0]
    original = unit.read_bytes()
    runner.commands.clear()
    real_writer = service._lifecycle_writer

    @contextmanager
    def interleaved():
        with real_writer():
            (service.state_dir / "standard-install-pending.json").write_text('{"token":"fixture"}')
            yield

    monkeypatch.setattr(service, "_lifecycle_writer", interleaved)
    writer = {
        "install": lambda: service.install(timedelta(minutes=5)),
        "restart": service.restart,
        "uninstall": service.uninstall,
    }[operation]
    with pytest.raises(HeinzelError, match="requires recovery"):
        writer()
    assert runner.verbs() == []
    assert unit.read_bytes() == original
    assert (service.state_dir / "standard-install-pending.json").exists()


def test_restart_denies_pending_even_when_unit_absent(make):
    service = make(runner=Refuses())
    service.state_dir.mkdir(parents=True)
    pending = service.state_dir / "standard-install-pending.json"
    pending.write_text('{"token":"fixture"}')
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.restart()
    assert pending.exists()


def test_recovery_never_clears_unowned_or_conflicting_transaction(make, bin_dir, tmp_path):
    from heinzel.kernel import ProcessOutcome
    from heinzel.modules.system.daemon._standard_install import standard_record

    service = make(runner=Runner(bin_dir))
    selected_bin = _fresh_quiescence_target(service, tmp_path)
    output = {"managername": "Aqua\n", "manageruid": "501\n", "list": "PID\tStatus\tLabel\n"}
    service._quiescence_probe = lambda command: ProcessOutcome(0, output[command[1]], "")
    service._write_state("standard-install-pending.json", {"token": "bad"})
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.recover_quiescent_install(selected_bin)
    assert (service.state_dir / "standard-install-pending.json").exists()
    installation = service._quiescence_installation
    prefix = installation.prefix
    (prefix / "bin").mkdir(parents=True, exist_ok=True)
    (prefix / "bin/hz").write_text("fixture")
    (selected_bin / "hz").symlink_to(prefix / "bin/hz")
    (prefix / "uv-receipt.toml").write_text(
        '[tool]\nrequirements=[{name="heinzel"}]\nentrypoints=[{name="hz",install-path='
        + repr(str(selected_bin / "hz"))
        + "}]\n"
    )
    installation.record_startup_state(expected=installation.startup_fingerprint())
    earlier = "11111111-1111-4111-8111-111111111111"
    service._host_boot = lambda: ("22222222-2222-4222-8222-222222222222", None)
    service._write_state(
        "standard-install-pending.json", standard_record(service.state_dir, prefix, selected_bin, "a" * 64, 42, earlier)
    )
    service._write_state("mutation-pending.json", {"token": "b" * 64})
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.recover_quiescent_install(selected_bin)
    assert (service.state_dir / "standard-install-pending.json").exists()
    assert (service.state_dir / "mutation-pending.json").exists()


@pytest.mark.parametrize(
    "failure", ["none", "bus", "busy", "active", "job", "failed", "pid", "malformed", "changed", "context", "error"]
)
def test_linux_quiescence_requires_own_bus_and_both_inactive_units(make, tmp_path, failure):
    from heinzel.kernel import ProcessOutcome

    service = make(platform="linux")
    binary = _fresh_quiescence_target(service, tmp_path)
    identities = iter([(1, 2, 3, 4), (1, 2, 3, 5) if failure == "context" else (1, 2, 3, 4)])
    service._linux_manager_identity = lambda: None if failure == "bus" else next(identities)
    calls = []

    def probe(command):
        calls.append(command)
        if command[-1] == "--property=Version":
            version = "different" if failure == "changed" and len(calls) == 6 else "257"
            return ProcessOutcome(0, f"Version={version}\n", "")
        unit = command[-1]
        index = len(calls)
        active = "active" if failure == "active" and unit.endswith(".service") else "inactive"
        load = "error" if failure == "failed" else "not-found"
        job = "12" if failure == "job" else ""
        pid = "23" if failure == "pid" and unit.endswith(".service") else "0"
        result = f"Id={unit}\nLoadState={load}\nActiveState={active}\nSubState=dead\nJob={job}\n"
        result += f"MainPID={pid}\nControlPID=0\n"
        if failure == "malformed":
            result += "Id=other.service\n"
        if failure == "busy" and index == 4:
            result = result.replace("ActiveState=inactive", "ActiveState=activating")
        return ProcessOutcome(1 if failure == "error" else 0, result, "")

    service._quiescence_probe = probe
    assert service._quiescent_snapshot(binary) is (failure == "none")
    if failure == "none":
        assert [call[-1] for call in calls] == [
            "--property=Version",
            "hz-daemon.service",
            "hz-daemon.timer",
            "hz-daemon.service",
            "hz-daemon.timer",
            "--property=Version",
        ]


def test_linux_quiescence_denies_missing_properties_and_queued_jobs():
    from heinzel.modules.system.daemon._manager_commands import systemd_quiescent_unit as _systemd_quiescent_unit

    unit = "hz-daemon.service"
    base = f"Id={unit}\nLoadState=loaded\nActiveState=inactive\nSubState=dead\nJob=\nMainPID=0\nControlPID=0\n"
    assert _systemd_quiescent_unit(base, unit)
    assert not _systemd_quiescent_unit(base.replace("Job=\n", ""), unit)
    assert not _systemd_quiescent_unit(base.replace("Job=\n", "Job=1\n"), unit)
    assert not _systemd_quiescent_unit(base.replace("MainPID=0\n", ""), unit)


def test_linux_quiescence_guard_keeps_pending_if_install_is_interrupted(make, tmp_path):
    from heinzel.kernel import ProcessOutcome

    service = make(platform="linux")
    binary = _fresh_quiescence_target(service, tmp_path)
    service._linux_manager_identity = lambda: (1, 2, 3, 4)

    def probe(command):
        unit = command[-1]
        if unit == "--property=Version":
            return ProcessOutcome(0, "Version=257 (fixture)\n", "")
        return ProcessOutcome(0, f"Id={unit}\nLoadState=not-found\nActiveState=inactive\nSubState=dead\nJob=\n", "")

    service._quiescence_probe = probe

    def interrupted():
        with service.quiescence_guard(binary):
            assert service._handover_pending()
            msg = "interrupted"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="interrupted"):
        interrupted()
    assert service._handover_pending()
    with pytest.raises(HeinzelError, match="requires recovery"), service.quiescence_guard(binary):
        pass


def test_linux_manager_environment_ignores_ambient_bus(monkeypatch, tmp_path):
    from heinzel.modules.system.daemon._manager_commands import _manager_environment

    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", f"unix:path={tmp_path}/foreign")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("SYSTEMD_BUS_ADDRESS", f"unix:path={tmp_path}/foreign")
    environment = _manager_environment(["/usr/bin/systemctl", "--user", "show"])
    runtime = f"/run/user/{os.getuid()}"
    assert environment["XDG_RUNTIME_DIR"] == runtime
    assert "DBUS_SESSION_BUS_ADDRESS" not in environment
    assert "SYSTEMD_BUS_ADDRESS" not in environment


def test_linux_guard_explains_missing_user_manager(make, tmp_path):
    service = make(platform="linux")
    binary = _fresh_quiescence_target(service, tmp_path)
    service._linux_manager_identity = lambda: None
    service._quiescence_probe = lambda _command: pytest.fail("unexpected manager query")
    with (
        pytest.raises(HeinzelError, match=r"user manager is unavailable.*hz system daemon status"),
        service.quiescence_guard(binary),
    ):
        pytest.fail("unexpected installation")
    assert not service._handover_pending()


def test_linux_private_manager_socket_identity_rejects_wrong_or_replaced_socket(tmp_path, monkeypatch):
    import socket

    from heinzel.modules.system.daemon._service import _linux_user_manager_identity

    run_root = tmp_path / "run"
    user_root = run_root / "user"
    manager = user_root / str(os.getuid()) / "systemd"
    manager.mkdir(parents=True)
    manager.parent.chmod(0o700)
    manager.chmod(0o700)
    original_lstat = Path.lstat

    def stat_with_root_owned_ancestors(path):
        result = original_lstat(path)
        if path in {run_root, user_root}:
            fields = list(result)
            fields[4] = 0
            return os.stat_result(fields)
        return result

    monkeypatch.setattr(Path, "lstat", stat_with_root_owned_ancestors)
    private = manager / "private"
    monkeypatch.chdir(manager)
    with socket.socket(socket.AF_UNIX) as first:
        first.bind("private")
        identity = _linux_user_manager_identity(run_root)
        assert identity is not None
        manager.chmod(0o777)
        assert _linux_user_manager_identity(run_root) is None
        manager.chmod(0o700)
        private.unlink()
        with socket.socket(socket.AF_UNIX) as second:
            second.bind("private")
            assert _linux_user_manager_identity(run_root) != identity


HISTORIC_UNITS = Path(__file__).parent / "data"


@pytest.mark.parametrize("tag", ["v0.4.0", "v0.7.30"])
def test_units_generated_by_older_releases_are_recognized_exactly(tag):
    from heinzel.modules.system.daemon._units import released_launchd_minutes

    content = (HISTORIC_UNITS / f"launchd-{tag}.plist").read_bytes()
    executable, logs = Path("/Users/u/.local/bin/hz"), Path("/Users/u/Library/Logs/hz")
    assert released_launchd_minutes(content, executable, logs) == 30
    assert released_launchd_minutes(content + b"\n", executable, logs) is None
    assert released_launchd_minutes(content, Path("/Users/u/other/hz"), logs) is None


@pytest.fixture
def retained(make, bin_dir, tmp_path):
    """A unit from a removed tool, no marker: the state a macOS user is left with; `seed` chooses the rest."""
    from heinzel.kernel import ProcessOutcome

    service = make(runner=Runner(bin_dir))
    binary = _fresh_quiescence_target(service, tmp_path)
    unit = service._unit_paths()[0]
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(launchd_plist(binary / "hz", 5, service.log_path.parent))
    calls = []
    state = {"pid": None, "pgrep": 1, "bootout_clears": True}

    def probe(command):
        calls.append(command)
        if command[0] == "/usr/bin/pgrep":
            return ProcessOutcome(state["pgrep"], "", "")
        if command[1] == "bootout":
            if state["bootout_clears"]:
                state["pid"] = None
            return ProcessOutcome(0, "", "")
        entry = f"{state['pid']}\t78\t{LABEL}\n" if state["pid"] else ""
        return ProcessOutcome(
            0, {"managername": "Aqua\n", "manageruid": "501\n", "list": f"PID\tStatus\tLabel\n{entry}"}[command[1]], ""
        )

    service._quiescence_probe = probe
    return service, binary, unit, state, calls


def _retired(service):
    return sorted(path.name for path in (service.state_dir / "retired-units").glob("*/*"))


@pytest.mark.parametrize("marker", [False, True])
@pytest.mark.parametrize("pid", [None, "-"])
def test_profileless_legacy_unit_and_dead_label_are_never_retired_or_unloaded(retained, marker, pid):
    service, binary, unit, state, calls = retained
    state["pid"] = pid
    if marker:
        service._write_state(
            "install.json",
            {
                "interval_minutes": 5,
                "executable": str(binary / "hz"),
                "platform": "darwin",
            },
        )
    before = unit.read_bytes()
    marker_path = service.state_dir / "install.json"
    marker_before = marker_path.read_bytes() if marker_path.exists() else None
    with pytest.raises(HeinzelError, match="profile cannot be verified"), service.quiescence_guard(binary):
        pytest.fail("Released bytes without profile ownership must not authorize retirement")
    assert unit.read_bytes() == before
    assert (marker_path.read_bytes() if marker_path.exists() else None) == marker_before
    assert _retired(service) == []
    assert calls == []


def test_running_daemon_is_never_unloaded_or_moved(retained):
    service, binary, unit, state, calls = retained
    state["pid"] = "4242"
    with pytest.raises(HeinzelError, match="profile cannot be verified"), service.quiescence_guard(binary):
        pytest.fail("a running daemon must deny")
    assert unit.exists()
    assert not any(command[1] == "bootout" for command in calls)


def test_dead_daemon_with_a_matching_process_is_refused(retained):
    service, binary, unit, state, calls = retained
    state.update(pid="-", pgrep=0)
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(binary):
        pytest.fail("a live tick must deny")
    assert unit.exists()
    assert not any(command[1] == "bootout" for command in calls)


def test_dead_daemon_with_its_executable_present_is_refused(retained):
    service, binary, unit, state, calls = retained
    state["pid"] = "-"
    (binary / "hz").write_text("fixture")
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(binary):
        pytest.fail("a daemon that can still start must deny")
    assert unit.exists()
    assert not any(command[1] == "bootout" for command in calls)


def test_bootout_that_does_not_clear_keeps_the_unit(retained):
    service, binary, unit, state, _ = retained
    state.update(pid="-", bootout_clears=False)
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(binary):
        pytest.fail("an unconfirmed bootout must deny")
    assert unit.exists()


@pytest.mark.parametrize("edit", ["edited", "other_executable", "mode", "disagreeing_marker"])
def test_unrecognized_unit_is_left_alone_with_the_exact_command(retained, tmp_path, edit):
    service, binary, unit, state, calls = retained
    state["pid"] = "-"
    if edit == "edited":
        unit.write_text(unit.read_text().replace("tick", "evil"))
    elif edit == "other_executable":
        unit.write_text(launchd_plist(tmp_path / "other/hz", 5, service.log_path.parent))
    elif edit == "mode":
        unit.chmod(0o666)
    else:
        service._write_state("install.json", {"executable": str(tmp_path / "other/hz"), "platform": "darwin"})
    with pytest.raises(HeinzelError, match="not proven quiescent") as refused, service.quiescence_guard(binary):
        pytest.fail("an unrecognized unit must deny")
    message = str(refused.value)
    assert "retained daemon unit or install receipt" in message
    assert "profile cannot be verified" in message
    assert "no definition was moved or unloaded" in message
    assert unit.exists()
    assert calls == []


def test_marker_without_a_unit_requires_profile_inspection_without_mutation(retained):
    service, binary, unit, _, _ = retained
    unit.unlink()
    service._write_state("install.json", {"interval_minutes": 5})
    with pytest.raises(HeinzelError, match="profile cannot be verified"), service.quiescence_guard(binary):
        pytest.fail("a marker without a unit must deny")


def test_impossible_marker_interval_denies_instead_of_crashing(retained):
    service, binary, _unit, _, _ = retained
    service._write_state(
        "install.json", {"interval_minutes": 7, "executable": str(binary / "hz"), "platform": "darwin"}
    )
    with pytest.raises(HeinzelError, match="not proven quiescent"), service.quiescence_guard(binary):
        pytest.fail("an impossible interval must deny")


def test_heartbeat_distinguishes_manager_scheduled_from_manual_tick(make, monkeypatch):
    service = make()
    service.install(timedelta(minutes=5))
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service.tick()
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert heartbeat["source"] == "scheduled"
    assert heartbeat["interval_minutes"] == 5
    assert heartbeat["outcome"] == "completed"
    assert heartbeat["completed_at"] == heartbeat["last_tick"]

    monkeypatch.setattr(service, "_service_manager_pid", lambda: os.getpid() + 1)
    service.tick()
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert heartbeat["source"] == "manual"
    assert "interval_minutes" not in heartbeat
    assert "version" not in heartbeat
    monkeypatch.setattr(service, "_service_manager_pid", lambda: None)
    service.tick()
    assert json.loads((service.state_dir / "heartbeat.json").read_text())["source"] == "unknown"


def test_failed_scheduled_tick_records_failure(make, monkeypatch):
    from heinzel.modules.system.daemon._models import JobRun

    service = make()
    service.install(timedelta(minutes=5))
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    monkeypatch.setattr(
        service,
        "_run",
        lambda *args: [JobRun(job="example:job", as_of=T0, wake=Wake.SCHEDULE, disposition=Disposition.FAILED)],
    )
    service.tick()
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert heartbeat["source"] == "scheduled"
    assert heartbeat["outcome"] == "failed"


def test_explicit_daemon_only_install_never_installs_the_notifier(make, bin_dir):
    service = make(runner=Runner(bin_dir), install_notifier=lambda: pytest.fail("No notifier consent"))
    phased = progress_of(service)
    result = service.install(timedelta(minutes=5), notifier=False)
    assert not result.dry_run
    assert "notifier" not in {event["id"] for event in phased.events}


@pytest.mark.parametrize("changed", ["unit", "profile", "loaded-profile", "loaded-argv"])
def test_daemon_install_refuses_foreign_or_changed_ownership_before_effects(make, bin_dir, settings, tmp_path, changed):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES)
    unit = service._unit_paths()[0]
    if changed == "unit":
        unit.write_text(unit.read_text() + "<!-- edited -->\n")
    if changed == "loaded-profile":
        runner.loaded_data["EnvironmentVariables"]["HZ_STATE_DIR"] = str(tmp_path / "another-profile")
    if changed == "loaded-argv":
        runner.loaded_data["ProgramArguments"].append("--job=other:write")
    if changed == "profile":
        service = make(runner=runner, settings_=settings.model_copy(update={"data_dir": tmp_path / "another-data"}))
    before = service._capture_install_files()
    runner.commands.clear()
    with pytest.raises(HeinzelError, match=r"profile|changed|identity"):
        service.install(TEN_MINUTES)
    assert service._capture_install_files() == before
    assert runner.verbs() == []
    assert not (service.state_dir / "handover-pending.json").exists()
    assert not service.status().owned


def test_a_foreign_loaded_label_without_local_files_is_never_booted_out(make, bin_dir):
    from heinzel.kernel import ProcessOutcome

    runner = Runner(bin_dir)
    service = make(runner=runner)

    def foreign(command):
        if command[1] == "managername":
            return ProcessOutcome(0, "Aqua\n", "")
        if command[1] == "manageruid":
            return ProcessOutcome(0, "501\n", "")
        if command[1] == "print":
            return ProcessOutcome(0, "path = /foreign/job.plist\nprogram = /foreign/tool\n", "")
        pytest.fail(f"A foreign registration must not receive {command}")

    service._quiescence_probe = foreign
    with pytest.raises(HeinzelError, match=r"identity|profile"):
        service.install(FIVE_MINUTES)
    assert all(payload is None for payload in service._capture_install_files().values())
    assert not (service.state_dir / "handover-pending.json").exists()


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_reinstall_loads_an_owned_unloaded_profile_and_keeps_it_paused(make, bin_dir, platform):
    """Installed means loaded (owner, 2026-12-08): a plist launchd does not list was the notebook's silent stop."""
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(FIVE_MINUTES)
    service.pause()
    if platform == "darwin":
        runner.registered = False
    else:
        runner.active = runner.enabled = False
    assert not service.status().loaded
    runner.commands.clear()
    service.install(TEN_MINUTES)
    assert service.paused
    assert service.status().loaded
    assert service.status().owned
    loads = {"bootstrap"} if platform == "darwin" else {"restart"}
    assert any(loads.intersection(command) for command in runner.commands)


@pytest.mark.parametrize("operation", ["install", "restart"])
def test_a_plist_launchd_does_not_list_is_bootstrapped_and_verified(make, bin_dir, tmp_path, operation):
    """The company notebook: plist present, label enabled, service absent; install and restart load it again."""
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES)
    runner.registered = False  # launchd lost the job; the definition stays on disk
    assert (tmp_path / "units" / f"{LABEL}.plist").exists()
    assert not service.status().loaded
    runner.commands.clear()
    if operation == "install":
        service.install(FIVE_MINUTES)
    else:
        assert service.restart().restarted
    assert [verb for verb in runner.verbs() if verb.startswith(("bootstrap", "bootout"))] == [
        f"bootstrap gui/501 {tmp_path / 'units' / f'{LABEL}.plist'}"
    ]
    assert ["/bin/launchctl", "print", f"gui/501/{LABEL}"] in runner.commands  # proof, not the exit code alone
    assert service.status().loaded


class SilentlyDropped(Runner):
    """Background Task Management: launchd accepts the bootstrap, then does not list the job; the label is enabled."""

    def _effect(self, verb, command):
        if verb != "bootstrap":
            super()._effect(verb, command)


def test_an_accepted_bootstrap_that_launchd_does_not_list_is_never_claimed_installed(make, bin_dir, tmp_path):
    from heinzel.kernel._lifecycle_repair import NeedsPersonError

    runner = SilentlyDropped(bin_dir)
    runner.registered = False
    service = make(runner=runner)
    with pytest.raises(NeedsPersonError) as refused:
        service.install(FIVE_MINUTES)
    message = str(refused.value)
    assert "does not list it afterwards" in message
    assert "print failed, exit 113" in message
    assert "label enabled" in message
    assert "Allow in the Background" in refused.value.person.instructions
    assert (refused.value.person.open_url or "").startswith("x-apple.systempreferences:")
    assert not (tmp_path / "units" / f"{LABEL}.plist").exists()  # nothing claims to run at login


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_an_executing_owned_tick_is_not_replaced_or_removed(make, bin_dir, platform):
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(FIVE_MINUTES)
    runner.pid = 417
    before = service._capture_install_files()
    runner.commands.clear()
    for operation in (lambda: service.install(TEN_MINUTES), service.uninstall):
        with pytest.raises(HeinzelError, match="tick is still running"):
            operation()
    assert service._capture_install_files() == before
    assert runner.verbs() == []


def test_a_failed_replacement_restores_the_previous_actual_registration_when_possible(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES)
    original = service._capture_install_files()
    old_manager = service.owned_manager_state(bin_dir)
    original_probe = service._quiescence_probe
    failed = False

    def fail_once(command):
        nonlocal failed
        if command[1] == "bootstrap" and not failed:
            from heinzel.kernel import ProcessOutcome

            failed = True
            return ProcessOutcome(5, "", "fixture bootstrap failure")
        return original_probe(command)

    service._quiescence_probe = fail_once
    with pytest.raises(HeinzelError, match="files and activation were verified restored"):
        service.install(TEN_MINUTES)
    assert service._capture_install_files() == original
    assert service.owned_manager_state(bin_dir) == old_manager
    assert not (service.state_dir / "handover-pending.json").exists()


def test_an_edited_definition_is_not_removed_by_daemon_uninstall(make, bin_dir):
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES)
    service._unit_paths()[0].write_text("different unit")
    before = service._capture_install_files()
    runner.commands.clear()
    with pytest.raises(HeinzelError, match="another profile or were changed"):
        service.uninstall()
    assert service._capture_install_files() == before
    assert runner.verbs() == []


def test_manager_uid_and_fixed_executable_are_required_before_mutation(make, bin_dir):
    from heinzel.kernel import ProcessOutcome

    runner = Runner(bin_dir)
    service = make(runner=runner)
    original = service._quiescence_probe
    service._quiescence_probe = lambda command: (
        ProcessOutcome(0, "502\n", "") if command[1] == "manageruid" else original(command)
    )
    with pytest.raises(HeinzelError, match="cannot be verified"):
        service.install(FIVE_MINUTES)
    with pytest.raises(HeinzelError, match="fixed local user manager"):
        service.owned_manager_command(["/some/path/launchctl", "bootout", "gui/501/foreign"])
    assert runner.verbs() == []
    assert all(payload is None for payload in service._capture_install_files().values())


def test_real_install_never_resolves_any_manager_command_through_path(make, bin_dir):
    manager = Runner(bin_dir)
    service = make(runner=manager)
    # Exercise the normal desktop-session method as well as the shared authority methods; only the declared
    # bounded manager protocol double may answer, and neither PATH lookup nor the legacy runner may execute.
    service._desktop_session = service._launchd_session
    service._runner = Refuses()
    service._which = lambda name: pytest.fail(f"Real installation must not resolve {name} through PATH")
    service.install(FIVE_MINUTES)
    assert service.owned_manager_state(bin_dir).registered
    assert all(command[0] == "/bin/launchctl" for command in manager.commands)


def test_tick_self_heals_a_record_another_boots_request_left_behind(make, jobs, bin_dir, monkeypatch):
    """The Air dead end: an update's request from before a reboot, an old install marker, restart refused."""
    service = make(jobs, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    service._boot_identity = lambda: "boot-one"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    stale = service.request_handover(service.capture_handover())
    assert stale.request_id is not None
    service._boot_identity = lambda: "boot-two"  # rebooted before any tick completed the request
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 101}
    service._birth_fence = lambda: {**fence, "ticks": 150}
    assert service.status().version_mismatch
    service.tick()
    request = service._read_state("handover-request.json")
    assert request["request_id"] != stale.request_id
    assert request["boot"] == "boot-two"
    assert request["birth_ticks"] == 150
    assert service.status().version_mismatch  # re-armed, not yet observed: nothing is claimed
    service._process_birth = lambda: {**fence, "ticks": 151}  # the next scheduled tick is a new process
    service.tick()
    assert service._read_state("install.json")["version"] == __version__
    assert service._read_state("install.json")["handover_id"] == request["request_id"]
    assert not service.status().version_mismatch
    service.install(FIVE_MINUTES)  # the reinstall that was refused before is accepted again
    assert not service.status().version_mismatch


def test_tick_self_heals_an_old_marker_without_any_request(make, jobs, bin_dir, monkeypatch):
    """hz replaced by hand, without a lifecycle: the marker names the old version and nothing asks for a handover."""
    service = make(jobs, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    marker = service._read_state("install.json")
    service._write_state("install.json", {**marker, "version": "0.0.1"})
    service._boot_identity = lambda: "boot-one"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 90}
    assert service.status().version_mismatch
    service.tick()
    assert (service.state_dir / "handover-request.json").exists()
    service._process_birth = lambda: {**fence, "ticks": 101}
    service.tick()
    assert service._read_state("install.json")["version"] == __version__
    assert not service.status().version_mismatch


def test_tick_rearms_once_per_version_and_boot_and_never_without_the_manager(make, jobs, bin_dir, monkeypatch, caplog):
    service = make(jobs, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    marker = service._read_state("install.json")
    service._write_state("install.json", {**marker, "version": "0.0.1"})
    service._boot_identity = lambda: "boot-one"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    service._process_birth = lambda: {**fence, "ticks": 90}
    monkeypatch.setattr(service, "_service_manager_pid", lambda: os.getpid() + 1)
    service.tick()  # a manual tick is not the service: it never writes a request
    assert not (service.state_dir / "handover-request.json").exists()
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    with caplog.at_level(logging.INFO):
        service.tick()
    assert [r.message for r in caplog.records if r.message == "daemon.registration.rearmed"] == [
        "daemon.registration.rearmed"
    ]
    first = service._read_state("handover-request.json")
    assert first
    service._write_state("handover-request.json", {**first, "boot": "boot-zero"})  # unfinishable again
    service.tick()
    assert service._read_state("handover-request.json")["request_id"] == first["request_id"]  # once
    service._boot_identity = lambda: "boot-two"
    service.tick()
    assert service._read_state("handover-request.json")["request_id"] != first["request_id"]  # a new boot tries again


def test_tick_waits_for_a_completable_request_instead_of_rearming(make, jobs, bin_dir, monkeypatch):
    """A tick already running during the update can't complete it; the next one will, so nothing is re-armed."""
    service = make(jobs, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    service._boot_identity = lambda: "boot-one"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    result = service.request_handover(service.capture_handover())
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 99}
    service.tick()
    assert service._read_state("handover-request.json")["request_id"] == result.request_id
    assert not (service.state_dir / "handover-rearm.json").exists()


def test_a_job_named_by_its_old_module_id_is_resolved_and_logged(make, jobs, monkeypatch, caplog):
    service = make(jobs)
    monkeypatch.setattr(service._kernel, "renamed", lambda module: "new" if module == "old" else None)
    with caplog.at_level(logging.WARNING):
        assert service._current_id("old:tick", []) == "new:tick"
    (record,) = [r for r in caplog.records if r.message == "daemon.job.renamed"]
    assert (record.old, record.current) == ("old:tick", "new:tick")


def _unavailable():
    msg = "evidence is unavailable"
    raise OSError(msg)


def test_unavailable_boot_and_birth_evidence_proves_nothing(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._boot_identity = _unavailable
    service._host_boot = _unavailable
    service._birth_fence = _unavailable
    assert service._current_boot_identity() is None
    assert service._host_boot_evidence() == (None, None)
    assert service._current_birth_fence() is None


@pytest.mark.parametrize(
    "fence",
    [
        None,
        {"ticks": 1},
        {"ticks": 1, "hz": 100, "ns_dev": 2, "ns_ino": -3},
        {"ticks": 1, "hz": 100, "ns_dev": "2", "ns_ino": 3},
    ],
)
def test_a_birth_fence_must_carry_four_non_negative_integers(make, bin_dir, fence):
    service = make(runner=Runner(bin_dir))
    service._birth_fence = lambda: fence
    assert service._current_birth_fence() is None
    service._birth_fence = lambda: {"ticks": 1, "hz": 100, "ns_dev": 2, "ns_ino": 3}
    assert service._current_birth_fence() == {"ticks": 1, "hz": 100, "ns_dev": 2, "ns_ino": 3}


def test_a_boot_identity_must_be_a_bounded_string(make, bin_dir):
    service = make(runner=Runner(bin_dir))
    service._boot_identity = lambda: 5
    assert service._current_boot_identity() is None
    service._host_boot = lambda: (5, "x")
    assert service._host_boot_evidence() == (None, None)
    service._host_boot = lambda: ("boot", 7)
    assert service._host_boot_evidence() == ("boot", 7)


def test_only_a_mutation_bound_request_exposes_its_identity_on_an_uncertain_reply(make, bin_dir, monkeypatch):
    from types import SimpleNamespace

    from heinzel.modules.system._handover import PendingHandoverError
    from heinzel.modules.system.daemon._mutation_scope import MutationHandover

    service = make(platform="darwin", runner=Runner(bin_dir))
    service.install(timedelta(minutes=5))
    before = service.capture_handover()

    def uncertain(_job, **_kwargs):
        msg = "manager did not answer"
        raise HeinzelError(msg)

    monkeypatch.setattr(service, "_service_manager", lambda: SimpleNamespace(kickstart=uncertain))
    with pytest.raises(HeinzelError, match="manager did not answer") as plain:
        service._request_handover_locked(before)
    assert type(plain.value) is HeinzelError
    owner = MutationHandover("a" * 64, "b" * 64)
    with pytest.raises(PendingHandoverError, match="manager did not answer") as caught:
        service._request_handover_locked(before, owner)
    assert caught.value.generation == owner.generation
    assert caught.value.request_id == service._read_state("handover-request.json")["request_id"]
    assert owner.token not in str(caught.value)


class _LateManager:
    """A launchd whose `kickstart` replies too late (bounded probe timed out) and may or may not act (82t2x)."""

    def __init__(self, service, runner, acts: list[int | None], answers: list[bool]) -> None:
        self.service, self.runner, self.acts, self.answers = service, runner, acts, answers
        self.kickstarts = 0

    def __call__(self, command):
        from heinzel.kernel import ProcessOutcome

        if "kickstart" not in command:
            return self.runner.probe(command)
        self.runner.commands.append(list(command))
        self.kickstarts += 1
        respawned = self.acts.pop(0)
        if respawned is not None:
            self.runner.pid = respawned
        return ProcessOutcome(0, "", "") if self.answers.pop(0) else ProcessOutcome(None, "", "")


def _uncertain_handover(make, bin_dir, monkeypatch, script, mode="tick"):
    from heinzel.modules.system.daemon._mutation_scope import MutationHandover

    runner = Runner(bin_dir)
    service = make(platform="darwin", runner=runner, mode=mode)
    service.install(timedelta(minutes=5))
    runner.pid = 100
    before = service.capture_handover()
    late = _LateManager(service, runner, *script)
    monkeypatch.setattr(service, "_quiescence_probe", late)
    return service, before, late, MutationHandover("a" * 64, "b" * 64)


@pytest.mark.parametrize("mode", ["tick", "resident"])
def test_an_unanswered_request_the_manager_acted_on_is_accepted_without_a_second_request(
    make, bin_dir, monkeypatch, mode
):
    service, before, late, owner = _uncertain_handover(make, bin_dir, monkeypatch, ([200], [False]), mode)
    result = service._request_handover_locked(before, owner)
    assert result.requested
    assert result.request_id == service._read_state("handover-request.json")["request_id"]
    assert late.kickstarts == 1


@pytest.mark.parametrize("respawned", [None, 100])
def test_an_unanswered_request_with_the_old_process_left_is_asked_once_more(make, bin_dir, monkeypatch, respawned):
    service, before, late, owner = _uncertain_handover(make, bin_dir, monkeypatch, ([respawned, 300], [False, True]))
    result = service._request_handover_locked(before, owner)
    assert result.requested
    assert late.kickstarts == 2


def test_a_second_unanswered_request_stays_pending(make, bin_dir, monkeypatch):
    from heinzel.modules.system._handover import PendingHandoverError

    service, before, late, owner = _uncertain_handover(make, bin_dir, monkeypatch, ([None, None], [False, False]))
    with pytest.raises(PendingHandoverError, match="uncertain") as caught:
        service._request_handover_locked(before, owner)
    assert caught.value.request_id == service._read_state("handover-request.json")["request_id"]
    assert late.kickstarts == 2


def test_an_unanswered_request_is_not_repeated_once_another_request_replaced_it(make, bin_dir, monkeypatch):
    from heinzel.modules.system._handover import PendingHandoverError

    service, before, late, owner = _uncertain_handover(make, bin_dir, monkeypatch, ([None, None], [False, True]))
    late.acts = [None]
    original = late.__call__

    def replaced(command):
        outcome = original(command)
        if "kickstart" in command:
            service._write_state("handover-request.json", {"request_id": "c" * 64})
        return outcome

    monkeypatch.setattr(service, "_quiescence_probe", replaced)
    with pytest.raises(PendingHandoverError):
        service._request_handover_locked(before, owner)
    assert late.kickstarts == 1


def test_an_unanswered_request_is_not_repeated_when_the_manager_state_is_unknown(make, bin_dir, monkeypatch):
    from heinzel.modules.system._handover import PendingHandoverError

    service, before, late, owner = _uncertain_handover(make, bin_dir, monkeypatch, ([None, None], [False, True]))
    original = late.__call__

    def unknown(command):
        from heinzel.kernel import ProcessOutcome

        if late.kickstarts and "print" in command:
            return ProcessOutcome(None, "", "")
        return original(command)

    monkeypatch.setattr(service, "_quiescence_probe", unknown)
    with pytest.raises(PendingHandoverError):
        service._request_handover_locked(before, owner)
    assert late.kickstarts == 1
