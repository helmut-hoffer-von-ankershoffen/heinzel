"""`serve`, `run-job` and the new job triggers on DaemonService, with a fake clock and fake children (ADR 0169)."""

import contextlib
import io
import json
import os
import signal
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from rich.console import Console

from heinzel import Config, HeinzelError, JobInactive, JobLet, Module, NothingDue, Status
from heinzel.kernel import boot
from heinzel.modules.system.config import ConfigService
from heinzel.modules.system.daemon import DaemonService, DaemonSettings, _nothing_due, _run_receipts
from heinzel.modules.system.daemon._alarming import job_checks
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.daemon._models import Disposition, JobRun, Wake
from heinzel.modules.system.daemon._owed_proof import OwedProof
from heinzel.modules.system.daemon._render import render_jobs
from heinzel.modules.system.daemon._resident import exit_code
from heinzel.modules.system.daemon._runtime import lock
from heinzel.modules.system.daemon._scheduler import EXIT_INACTIVE, EXIT_TIMED_OUT
from heinzel.modules.system.daemon._status_item import status_item
from heinzel.modules.system.daemon._units import plist_path
from heinzel.modules.system.lifecycle._verify import loaded_settings
from heinzel.services.core._job_start import VARIABLE, JobStart
from heinzel.services.install import _replaced_files, _start_check
from heinzel.spec._config import ConfigFile
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BERLIN = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 10, 5, 10, 0, 30, tzinfo=BERLIN)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class Child:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.code: int | None = None

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.code = 0

    def kill(self) -> None:
        self.code = -9

    def rss_mb(self) -> float | None:
        return 12.5

    def known_mb(self) -> float:
        return 12.5

    def waited_seconds(self) -> float | None:
        return None

    def cpu_seconds(self) -> float | None:
        return None

    def word(self) -> bytes | None:
        return None


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def jobs(calls) -> Module:
    module = Module("example", "Jobs for tests.")

    @module.job(every="20s")
    def often() -> str:
        """Run every 20 seconds."""
        calls.append("often")
        return "done"

    @module.job(resident=True)
    def keeper() -> None:
        """Keep running."""
        calls.append("keeper")

    @module.job(resident=True, name="idle")
    def idle() -> JobInactive:
        """Has nothing to do."""
        return JobInactive(reason="nothing to do")

    @module.job(schedule="* * * * *", max_parallel=2, overlap="queue")
    def minutely() -> None:
        """Run every minute."""
        calls.append("minutely")

    return module


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def service(make_kernel, settings, tmp_path, jobs, clock) -> DaemonService:
    return DaemonService(
        make_kernel(example=jobs),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units", max_children=3),
        platform="darwin",
        clock=clock,
        zone=BERLIN,
        which=lambda name: f"/bin/{name}",
        quiescence_probe=lambda command: pytest.fail(str(command)),
    )


@pytest.mark.parametrize(
    ("file_limit", "env_limit", "cap"), [(None, None, None), (4, None, 4), (1, None, 1), (6, 4, 4)]
)
def test_resident_scheduler_respects_the_configured_limit(tmp_path, monkeypatch, file_limit, env_limit, cap):
    config = tmp_path / "limits.toml"
    config.write_text(
        "[system.daemon]\n# max_children = 4\n"
        if file_limit is None
        else f"[system.daemon]\nmax_children = {file_limit}\n"
    )
    monkeypatch.setenv("HZ_CONFIG", str(config))
    if env_limit is not None:
        monkeypatch.setenv("HZ_SYSTEM_DAEMON__MAX_CHILDREN", str(env_limit))
    kernel = boot(cwd=tmp_path, builtin_only=True)
    service = DaemonService.for_user(kernel)
    scheduler = service._new_scheduler(lambda _task, _slot: Child(1), time.monotonic, [], lambda: None)
    assert scheduler.max_children == cap
    setting = ConfigService(kernel).get("system.daemon.max_children")
    assert setting.value == cap
    assert setting.default is None
    assert loaded_settings(kernel)["system.daemon", "max_children"] == json.dumps(cap)


# Triggers


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        ({}, "exactly one trigger"),
        ({"schedule": "* * * * *", "resident": True}, "exactly one trigger"),
        ({"every": timedelta(milliseconds=10)}, "at least one second"),
        ({"resident": True, "max_parallel": 0}, "max_parallel must be 1 or more"),
        ({"resident": True, "overlap": "later"}, "overlap must be skip or queue"),
    ],
)
def test_a_job_needs_exactly_one_valid_trigger(options, problem):
    with pytest.raises(ValueError, match=problem):
        JobLet(name="job", func=lambda: None, summary="A job.", **options)


def test_jobs_list_their_trigger_and_next_slot(service):
    found = {job.job: job for job in service.jobs()}
    assert (found["example:often"].trigger, found["example:often"].every_seconds) == ("every", 20.0)
    assert found["example:often"].next_run == datetime(2026, 10, 5, 10, 0, 40, tzinfo=BERLIN)
    assert (found["example:keeper"].trigger, found["example:keeper"].next_run) == ("resident", None)
    assert (found["example:minutely"].max_parallel, found["example:minutely"].problem) == (2, None)


def test_the_tick_runs_interval_jobs_and_leaves_resident_ones_to_the_resident_service(service, clock, calls):
    service.tick()
    clock.now += timedelta(seconds=40)
    report = service.tick()
    assert sorted(run.job for run in report.runs) == ["example:minutely", "example:often"]
    assert "keeper" not in calls
    manual = service.tick(job="example:keeper")
    assert manual.runs[0].disposition is Disposition.SKIPPED
    assert manual.runs[0].error == "a resident job runs only in the resident background service"


# run-job


def test_run_job_writes_one_receipt_per_slot(service, calls):
    slot = datetime(2026, 10, 5, 10, 0, 40, tzinfo=BERLIN)
    first = service.run_job("example:often", slot)
    second = service.run_job("example:often", slot)
    assert (first.disposition, second.disposition) == (Disposition.RENDERED, Disposition.SKIPPED)
    assert calls == ["often"]
    chain = Ledger(service.receipts_dir).chain("example:often")
    assert [receipt.as_of for receipt in chain] == [slot, slot]
    assert exit_code(first) == 0


def test_every_run_of_one_service_names_the_same_start_and_the_next_service_another(service):
    first, second = service._spawner(), service._spawner()
    names = [spawner._environment(job)[_run_receipts.VARIABLE] for spawner in (first, second) for job in ("a:b", "c:d")]
    assert names[0] == names[1] != names[2] == names[3]


def test_the_first_run_after_a_start_and_the_doctor_stop_a_job_with_damage_further_back(service, calls, monkeypatch):
    def run(minute: int, start: str) -> JobRun:
        monkeypatch.setenv(_run_receipts.VARIABLE, start)
        done = service.run_job("example:often", T0 + timedelta(minutes=minute))
        assert _run_receipts.VARIABLE not in os.environ
        return done

    for minute in range(3):
        run(minute, "one")
    oldest = min(service.receipts_dir.glob("*.json"))
    before = oldest.read_text()
    oldest.write_text(before.replace('"error": null', '"error": "changed"'))
    assert run(3, "one").disposition is Disposition.RENDERED
    with pytest.raises(HeinzelError, match="was changed after it was written"):
        run(4, "two")
    oldest.write_text(before)
    assert run(4, "two").disposition is Disposition.RENDERED
    oldest.write_text(before.replace('"error": null', '"error": "changed"'))
    service.health()
    with pytest.raises(HeinzelError, match="was changed after it was written"):
        run(5, "two")
    assert len(calls) == 5  # the job itself didn't run


def test_run_job_runs_a_resident_job_without_a_receipt(service, calls):
    run = service.run_job("example:keeper")
    assert (run.wake, run.disposition, calls) == (Wake.RESIDENT, Disposition.RENDERED, ["keeper"])
    idle = service.run_job("example:idle")
    assert (idle.disposition, idle.error, exit_code(idle)) == (Disposition.SKIPPED, "nothing to do", EXIT_INACTIVE)
    assert Ledger(service.receipts_dir).chain("example:keeper") == []


@pytest.fixture
def quiet(make_kernel, settings, tmp_path, clock) -> DaemonService:
    """Jobs that say when something is due next."""
    module = Module("quiet", "Jobs for tests.")

    @module.job(every="20s")
    def looks() -> NothingDue:
        """Looks at something."""
        return NothingDue(result={"looked": True}, until=T0 + timedelta(minutes=15), unless=(settings.state_dir / "x",))

    @module.job(every="20s")
    def unset() -> NothingDue:
        """Is not set up."""
        return NothingDue(result=JobInactive(reason="not set up"))

    @module.job(resident=True)
    def off() -> NothingDue:
        """Is switched off."""
        return NothingDue(result=JobInactive(reason="off"))

    @module.job(every="20s")
    def broken() -> NothingDue:
        """Always fails."""
        raise HeinzelError("out")  # noqa: EM101 - a test

    return DaemonService(
        make_kernel(quiet=module),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        platform="darwin",
        clock=clock,
        zone=BERLIN,
        which=lambda name: f"/bin/{name}",
    )


def _told(service: DaemonService, monkeypatch, job: str, slot: datetime | None = T0) -> tuple[JobRun, object]:
    """The run of `job` and what it told the supervisor."""
    reading, writing = os.pipe()
    monkeypatch.setenv(_nothing_due.VARIABLE, str(writing))
    try:
        run = service.run_job(job, slot)
        os.set_blocking(reading, False)
        with contextlib.suppress(BlockingIOError):
            return run, json.loads(os.read(reading, 9000))
        return run, None
    finally:
        assert _nothing_due.VARIABLE not in os.environ  # what the job starts is told nothing
        os.close(reading)
        os.close(writing)


def test_a_run_tells_the_supervisor_when_something_is_due_next(quiet, settings, monkeypatch):
    run, told = _told(quiet, monkeypatch, "quiet:looks")
    assert run.disposition is Disposition.RENDERED
    assert told == {
        "job": "quiet:looks",
        "until": (T0 + timedelta(minutes=15)).isoformat(),
        "unless": [str(settings.state_dir / "x")],
    }
    (receipt,) = Ledger(quiet.receipts_dir).chain("quiet:looks")
    assert receipt.result == {"looked": True}  # the receipt is the same as before


@pytest.mark.parametrize(("job", "slot"), [("quiet:unset", T0), ("quiet:off", None)])
def test_a_job_that_is_off_tells_so_and_is_skipped_as_before(job, slot, quiet, monkeypatch):
    run, told = _told(quiet, monkeypatch, job, slot)
    assert run.disposition is Disposition.SKIPPED
    assert told == {"job": job, "until": (T0 + timedelta(hours=1)).isoformat(), "unless": []}
    assert Ledger(quiet.receipts_dir).chain(job) == []
    assert exit_code(run) == (EXIT_INACTIVE if slot is None else 0)


def test_a_failed_run_and_one_without_a_word_tell_nothing(quiet, service, monkeypatch):
    run, told = _told(quiet, monkeypatch, "quiet:broken")
    assert (run.disposition, told) == (Disposition.FAILED, None)
    run, told = _told(service, monkeypatch, "example:often")
    assert (run.disposition, told) == (Disposition.RENDERED, None)


def test_a_tick_drops_the_word_and_keeps_the_result(quiet):
    report = quiet.tick(job="quiet:looks")
    assert report.runs[0].disposition is Disposition.RENDERED
    (receipt,) = Ledger(quiet.receipts_dir).chain("quiet:looks")
    assert receipt.result == {"looked": True}


def test_the_supervisor_watches_the_settings_and_the_installation(quiet, settings, tmp_path, monkeypatch):
    file = tmp_path / "config.toml"
    monkeypatch.setattr(quiet._kernel, "config", Config(files=(ConfigFile("user", file),), data={}))
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    seen = [quiet._common()]
    file.write_text("[hz]\n")
    seen.append(quiet._common())
    (tmp_path / "uv-receipt.toml").write_text("[tool]\n")
    seen.append(quiet._common())
    assert seen[0] != seen[1] != seen[2]
    assert quiet._common() == seen[2]
    assert set(quiet._own_folders()) == {settings.state_dir, settings.data_dir}


def test_the_list_and_the_doctor_know_the_slots_that_went_by(quiet, clock):
    quiet.run_job("quiet:looks", T0)
    beat = {
        "mode": "resident",
        "last_tick": T0.isoformat(),
        "supervisor": {"pid": 1, "since": T0.isoformat(), "version": "1"},
        "tasks": [{"id": "quiet:looks", "trigger": "every", "passed": (T0 + timedelta(minutes=10)).isoformat()}],
    }
    (looks,) = [job for job in quiet.jobs(beat) if job.job == "quiet:looks"]
    assert (looks.last_as_of, looks.passed) == (T0, T0 + timedelta(minutes=10))
    text = io.StringIO()
    Console(file=text, width=300).print(render_jobs([looks]))
    assert "nothing due at 10:10" in text.getvalue()


def test_run_job_reports_a_failing_resident_job_as_failed(make_kernel, settings, tmp_path, clock):
    module = Module("example", "Jobs for tests.")

    @module.job(resident=True)
    def broken() -> None:
        """Always fails."""
        msg = "boom"
        raise RuntimeError(msg)

    service = DaemonService(
        make_kernel(example=module), settings, DaemonSettings(unit_dir=tmp_path / "units"), clock=clock, zone=BERLIN
    )
    run = service.run_job("example:broken")
    assert (run.disposition, exit_code(run)) == (Disposition.FAILED, 1)
    assert run.error.startswith("RuntimeError at heinzel.")


def test_a_job_that_used_up_its_time_ends_with_its_own_exit_code(make_kernel, settings, tmp_path, clock):
    """The child stops itself before the supervisor would kill it; that is a timeout and no crash."""
    module = Module("example", "Jobs for tests.")

    @module.job(schedule="*/5 * * * *", timeout=timedelta(milliseconds=50))
    def slow() -> None:
        """Takes longer than it may."""
        threading.Event().wait(scaled(2))

    service = DaemonService(
        make_kernel(example=module), settings, DaemonSettings(unit_dir=tmp_path / "units"), clock=clock, zone=BERLIN
    )
    run = service.run_job("example:slow", T0)
    assert (run.disposition, run.timed_out, exit_code(run)) == (Disposition.FAILED, True, EXIT_TIMED_OUT)
    assert run.error.startswith("timed out after 0.05s")


@pytest.mark.parametrize(
    ("job", "slot", "problem"),
    [
        ("example:nothing", None, "No job 'example:nothing'"),
        ("example:keeper", T0, "is resident: it has no slots"),
        ("example:often", None, "runs at slots; pass --slot"),
    ],
)
def test_run_job_refuses_what_it_cannot_run(service, job, slot, problem):
    with pytest.raises(HeinzelError, match=problem):
        service.run_job(job, slot)


# serve


def test_serve_without_foreground_is_for_launchd_or_systemd_only(service):
    with pytest.raises(HeinzelError, match="add --foreground"):
        service.serve()


def test_one_supervisor_per_profile(service):
    with lock(service.state_dir / "supervisor.lock") as acquired:
        assert acquired
        with pytest.raises(HeinzelError, match="already runs for this profile"):
            service.serve(foreground=True, loops=1)


def test_serve_starts_resident_tasks_and_writes_the_heartbeat(service, clock):
    started: list[tuple[str, datetime | None]] = []

    def spawner(task, slot):
        started.append((task, slot))
        return Child(200 + len(started))

    def sleep(_seconds):
        clock.now += timedelta(seconds=10)

    report = service.serve(foreground=True, spawner=spawner, sleep=sleep, loops=3, drain_seconds=0)
    assert ("example:keeper", None) in started
    assert ("example:often", datetime(2026, 10, 5, 10, 0, 40, tzinfo=BERLIN)) in started
    assert report.loops == 3
    assert report.killed == ["example:often"]  # the resident ones stopped when asked
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert heartbeat["mode"] == "resident"
    assert heartbeat["source"] == "manual"
    assert "version" not in heartbeat  # only a manager-bound supervisor attests the version
    assert heartbeat["supervisor"]["since"] == T0.isoformat()
    assert {task["id"] for task in heartbeat["tasks"]} == {
        "example:often",
        "example:keeper",
        "example:idle",
        "example:minutely",
    }
    assert "stopped_at" in heartbeat
    assert not (service.state_dir / "tick.lock").read_text()  # released; the lock file stays empty


@pytest.mark.parametrize("finished", [True, False])
def test_a_change_that_ended_half_way_is_finished_at_the_start_and_then_the_jobs_run(
    service, clock, monkeypatch, finished
):
    """After a reboot in the middle of an update nobody else would: the web server's launcher waits for this."""
    marker, slept, started, asked = service.state_dir / "mutation-pending.json", [], [], []
    service.state_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    monkeypatch.setattr(DaemonService, "change_left", lambda _self: marker.exists())

    def finish(_self):
        asked.append(clock.now)
        if finished:
            marker.unlink()

    monkeypatch.setattr(OwedProof, "_ask", finish)

    def sleep(seconds):
        slept.append(seconds)
        clock.now += timedelta(seconds=30)
        time.sleep(scaled(0.02))

    def spawner(task, _slot):
        started.append(task)
        return Child(1)

    service.serve(foreground=True, spawner=spawner, sleep=sleep, loops=5, drain_seconds=0)
    assert asked == [T0]  # at once, and not in every round
    assert slept[0] <= 1.0  # the jobs wait for it no longer than they must
    assert ("example:keeper" in started) is finished


def test_the_jobs_start_as_soon_as_the_change_is_finished(service, clock, monkeypatch):
    """The longer it takes, the less often the scheduler asks: after 7 seconds in 1, 2, 4 and then 8 seconds."""
    marker, over, begun = service.state_dir / "mutation-pending.json", threading.Event(), {}
    service.state_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    monkeypatch.setattr(DaemonService, "change_left", lambda _self: marker.exists())
    monkeypatch.setattr(OwedProof, "_ask", lambda _self: (over.wait(scaled(10)), marker.unlink()))

    def sleep(seconds):
        assert seconds <= 1.0
        clock.now += timedelta(seconds=1)
        if clock.now == T0 + timedelta(seconds=9):
            over.set()
            while threading.active_count() > 1 and marker.exists():
                time.sleep(scaled(0.01))
            time.sleep(scaled(0.05))  # its thread ends

    def spawner(task, _slot):
        begun.setdefault(task, clock.now)
        return Child(1)

    service.serve(foreground=True, spawner=spawner, sleep=sleep, loops=14, drain_seconds=0)
    assert begun["example:keeper"] <= T0 + timedelta(seconds=11)


@pytest.mark.parametrize("other", [True, False])
def test_after_a_put_back_to_another_version_the_supervisor_ends_for_it(service, clock, monkeypatch, other):
    """It started as the new hz, put the old one back and went on as the new one, until somebody restarted it."""
    marker, started, asked = service.state_dir / "mutation-pending.json", [], []
    service.state_dir.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    monkeypatch.setattr(DaemonService, "change_left", lambda _self: marker.exists())
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files.files())
    looks = iter([_start_check.Start(None), _start_check.Start("0.0.1")])  # slow once: it stays until that one starts
    monkeypatch.setattr(_start_check, "look", lambda: asked.append(clock.now) or next(looks))

    def put_back(_self):
        if other:
            monkeypatch.setattr(
                _replaced_files, "_started_with", _replaced_files.Files(None, ("heinzel-0.0.2.dist-info",))
            )
        marker.unlink()

    monkeypatch.setattr(OwedProof, "_ask", put_back)

    def sleep(_seconds):
        clock.now += timedelta(minutes=1)
        time.sleep(scaled(0.05))

    def serve():
        service.serve(
            foreground=True,
            spawner=lambda task, _slot: started.append(task) or Child(1),
            sleep=sleep,
            loops=12,
            drain_seconds=0,
        )

    if other:
        with pytest.raises(_replaced_files.RestartingError):
            serve()
    else:
        serve()
    assert len(asked) == (2 if other else 0)
    assert "example:keeper" in started  # and the jobs didn't wait for the restart


def test_serve_starts_nothing_while_paused(service, clock):
    service.pause()
    started = []
    service.serve(
        foreground=True,
        spawner=lambda task, slot: started.append(task) or Child(1),
        sleep=lambda _s: None,
        loops=2,
    )
    assert started == []


def test_jobs_go_on_beside_the_question_whether_the_new_hz_starts(service, monkeypatch):
    """What needs a replaced file fails by itself. The supervisor ends only once there is an hz to start instead."""
    another = _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",))
    monkeypatch.setattr(_replaced_files, "_started_with", another)
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    monkeypatch.setattr(_replaced_files, "_noticed", threading.Event())
    monkeypatch.setattr(_replaced_files, "_words", _replaced_files.UPDATED)
    looks = iter([_start_check.Start(None, broken=True), _start_check.Start(None), _start_check.Start("2.0.0")])
    steps, waited, step = [], [], service._step

    def first_use(*_args, **_kwargs):
        raise ModuleNotFoundError(name="heinzel.modules.system.daemon._later")

    def counted(scheduler):
        steps.append(len(waited))
        return step(scheduler)

    def sleep(seconds):
        waited.append(seconds)
        if (thread := service._new_hz._thread) is not None:
            thread.join(scaled(5))

    monkeypatch.setattr(service, "_consume_resume_requests", first_use)
    monkeypatch.setattr(service, "_step", counted)
    monkeypatch.setattr(_start_check, "look", lambda: next(looks))
    with pytest.raises(HeinzelError, match="was updated while this ran"):
        service.serve(foreground=True, spawner=lambda task, slot: Child(1), sleep=sleep)
    assert steps == list(range(6))  # each look took one turn, and no turn went without the jobs
    assert max(waited) <= 60
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert "stopped_at" in heartbeat  # drained, as after SIGTERM


def test_resume_job_is_consumed_by_the_next_loop(service, clock, tmp_path):
    state = {"version": 1, "tasks": {"example:keeper": {"failures": 5, "quarantined": "0.0.0"}}}
    (service.state_dir).mkdir(parents=True, exist_ok=True)
    assert service.resume_job("example:keeper") == ["example:keeper"]
    (service.state_dir / "scheduler.json").write_text(json.dumps(state))
    service.serve(foreground=True, spawner=lambda task, slot: Child(1), sleep=lambda _s: None, loops=1)
    assert not (service.state_dir / "resume-requests.json").exists()
    with pytest.raises(HeinzelError, match="No job"):
        service.resume_job("example:nothing")


def test_a_plugins_task_names_the_release_it_comes_from(service):
    releases = {task.id: task.release for task in service.tasks()}
    assert releases["example:keeper"] == "heinzel-test 9.9.9"


def test_a_quarantined_resident_task_never_stops_the_supervisor(make_kernel, settings, tmp_path, jobs, clock):
    """The notebook's daemon stopped 17 minutes after org:calendar-reminders was quarantined: not by the quarantine."""
    managed: list[list[str]] = []
    service = DaemonService(
        make_kernel(example=jobs),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units", max_children=3),
        platform="darwin",
        clock=clock,
        zone=BERLIN,
        which=lambda name: f"/bin/{name}",
        runner=lambda command: managed.append(list(command)) or pytest.fail(f"no manager command: {command}"),
        quiescence_probe=lambda command: pytest.fail(str(command)),
    )
    started: list[str] = []

    def spawner(task, _slot):
        started.append(task)
        child = Child(300 + len(started))
        child.code = 1 if task == "example:keeper" else 0  # keeper exits with 1 at once, like the notebook's reminders
        return child

    def sleep(_seconds):
        clock.now += timedelta(minutes=10)  # past every backoff

    loops = 60
    report = service.serve(foreground=True, spawner=spawner, sleep=sleep, loops=loops, drain_seconds=0)
    assert report.loops == loops
    state = json.loads((service.state_dir / "scheduler.json").read_text())
    assert state["tasks"]["example:keeper"]["quarantined"]
    keeper_runs = started.count("example:keeper")
    quarantined_at = len(started) - started[::-1].index("example:keeper")
    assert started[quarantined_at:].count("example:often") > 0  # the other tasks keep running afterwards
    assert keeper_runs == 5  # quarantined after its fifth failure, then never started again
    assert managed == []  # nothing asked launchd to unload or stop it


@pytest.fixture
def quarantined(service, clock, tmp_path) -> DaemonService:
    """An installed service whose example:often was killed for running too long until it was quarantined."""

    def spawner(task, _slot):
        child = Child(1)
        child.code = None if task == "example:often" else 0
        return child

    def sleep(_seconds):
        clock.now += timedelta(minutes=16)  # past the job's timeout and every backoff

    def monotonic():
        return (clock.now - T0).total_seconds()

    service.serve(foreground=True, spawner=spawner, monotonic=monotonic, sleep=sleep, loops=20, drain_seconds=0)
    (tmp_path / "units").mkdir()
    plist_path(tmp_path / "units").write_text("installed")
    return service


def test_a_quarantined_job_has_no_next_run_and_says_since_when_why_and_what_lifts_it(quarantined):
    found = {job.job: job for job in quarantined.jobs()}
    job = found["example:often"]
    assert Ledger(quarantined.receipts_dir).last("example:often") is None  # a killed run leaves no receipt
    assert job.next_run is None
    assert job.quarantine is not None
    [task] = [task for task in quarantined.status().tasks if task.id == "example:often"]
    assert job.quarantine.since == task.quarantined_since
    assert T0 < job.quarantine.since < quarantined._clock()
    assert job.quarantine.failed_again is (task.last > task.quarantined_since) is True  # its trials were killed too
    assert job.quarantine.reason == "killed: ran longer than 0:15:00"
    assert "another version" in job.quarantine.lifted_by
    assert "hz system daemon resume-job example:often" in job.quarantine.lifted_by
    assert found["example:minutely"].next_run is not None
    assert found["example:minutely"].quarantine is None
    console = Console(width=300, record=True, file=io.StringIO())
    console.print(render_jobs(quarantined.jobs()))
    [row] = [line for line in console.export_text().splitlines() if "example:often" in line]
    assert job.quarantine.text in row


def test_the_doctor_and_the_status_report_a_quarantined_job(quarantined):
    checks = {check.name: check for check in quarantined.health()}
    check = checks["job example:often"]
    assert check.status is Status.DEGRADED
    assert check.detail.startswith("quarantined since 2026-10-05 ")
    assert ": killed: ran longer than 0:15:00; next trial 2026-10-05 " in check.detail
    assert "It is tried at its next time, at most once an hour" in check.fix
    assert "hz system daemon resume-job example:often" in check.fix
    assert "jobs" not in checks
    status = quarantined.status()
    assert (status.failing, status.alarming) == (["example:often"], ["example:often"])
    lines = [line.text for line in status_item(status, quarantined._clock()).detail]
    assert "Quarantined: example:often" in lines
    assert "Failing: example:often" not in lines


def test_an_uninstalled_service_quarantines_nothing(quarantined, tmp_path):
    plist_path(tmp_path / "units").unlink()
    assert {job.job: job.quarantine for job in quarantined.jobs()}["example:often"] is None
    assert quarantined.status().alarming == []


@pytest.mark.parametrize("ask", ["pause", "resume", "resume_job"])
@pytest.mark.parametrize("busy", [True, False])
def test_the_running_service_notices_what_is_asked_at_once(service, clock, monkeypatch, ask, busy):
    """The supervisor runs here, in the main thread, with real signals; a thread asks for something in its sleep."""
    if not busy:
        monkeypatch.setattr(service, "tasks", list)
    if ask == "resume":
        service.pause()
    asked, noticed, threads = [], [], []
    loop = service._loop_once

    def request():
        time.sleep(scaled(0.2))  # the loop sleeps by now
        asked.append(time.monotonic())
        _ = service.resume_job("example:keeper") if ask == "resume_job" else getattr(service, ask)()

    def looped(scheduler, started, *, manager_bound):
        delay = loop(scheduler, started, manager_bound=manager_bound)
        if not threads:
            threads.append(threading.Thread(target=request))
            threads[0].start()
        elif asked:
            noticed.append(time.monotonic())
            os.kill(os.getpid(), signal.SIGTERM)
        return max(delay, 20.0)

    monkeypatch.setattr(service, "_loop_once", looped)
    report = service.serve(foreground=True, spawner=lambda task, slot: Child(1), drain_seconds=0)
    threads[0].join()
    assert noticed[0] - asked[0] < scaled(5)
    assert report.loops >= 2
    assert not (service.state_dir / "resume-requests.json").exists()


def test_unreadable_plugin_metadata_costs_the_saving_not_the_service(service, monkeypatch, caplog):
    def unreadable(kernel):
        msg = "METADATA"
        raise OSError(msg)

    monkeypatch.setattr("heinzel.modules.system.daemon._resident.job_starts", unreadable)
    assert service._spawner().starts == {}
    assert "daemon.starts.unknown" in caplog.text


@pytest.mark.parametrize(
    ("chosen", "alone"),
    [
        ({}, ["example:often", "other:run"]),
        ({"load_all_plugins": True}, []),
        ({"load_all_plugins_for": "example, more"}, ["other:run"]),
    ],
)
def test_the_settings_switch_starting_alone_off(service, monkeypatch, chosen, alone):
    starts = dict.fromkeys(("example:often", "other:run"), JobStart("heinzel-example", "digest"))
    monkeypatch.setattr("heinzel.modules.system.daemon._resident.job_starts", lambda kernel: starts)
    service._daemon = DaemonSettings(**chosen)
    spawner = service._spawner()
    assert sorted(spawner.starts) == alone
    assert (VARIABLE in (spawner._environment("example:often") or {})) == ("example:often" in alone)


def test_the_doctor_names_the_setting_for_a_failing_job_that_started_alone(service):
    now = service._clock()
    jobs = [
        job.model_copy(update={"last_disposition": Disposition.FAILED, "last_as_of": now}) for job in service.jobs()
    ]
    names = [job.job for job in jobs]
    told = {
        alone: job_checks(jobs, Ledger(service.receipts_dir), now, service._zone, alone)[-1].fix
        for alone in ((), (names[0],))
    }
    assert "load_all_plugins" not in told[()]
    assert f"{names[0]} started with only its own plugin loaded" in told[names[0],]
    assert "hz system config set system.daemon.load_all_plugins true" in told[names[0],]


def test_the_heartbeat_says_which_jobs_start_alone(service, monkeypatch):
    starts = {"example:often": JobStart("heinzel-example", "digest")}
    monkeypatch.setattr("heinzel.modules.system.daemon._resident.job_starts", lambda kernel: starts)
    assert service.alone == []
    service._spawner()
    service.serve(foreground=True, spawner=lambda task, slot: Child(1), loops=1, sleep=lambda _s: None)
    assert service.alone == ["example:often"]


def test_the_first_jobs_run_while_a_new_version_is_still_being_proven(service, monkeypatch):
    """After the update of 23 December no job ran until the whole tool had been read twice."""
    started, proven, running = threading.Event(), [], []

    def reads_the_whole_tool():
        assert started.wait(scaled(10)), "no job started before the proof"
        return "a" * 64, "b" * 64, {"ticks": 1}

    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    monkeypatch.setattr(service, "_begin_handover_observation", reads_the_whole_tool)
    monkeypatch.setattr(
        service, "_settle_handover_locked", lambda observed, _now: proven.append((observed, running[:]))
    )

    def spawner(task, _slot):
        running.append(task)
        started.set()
        return Child(400 + len(running))

    def until_it_is_proven(_seconds):
        if not proven:
            time.sleep(scaled(0.01))

    service.serve(spawner=spawner, sleep=until_it_is_proven, loops=200, drain_seconds=0)
    [(observed, jobs)] = proven  # once
    assert observed[0] == "a" * 64
    assert jobs  # they had begun, and the proof was written down beside them


@pytest.mark.parametrize("bound", [True, False])
def test_a_service_the_manager_started_asks_what_a_restart_changed_and_ends_after_the_answer(
    service, monkeypatch, bound
):
    """A computer that shuts down ends the service within seconds of its start: it must not leave a half record."""
    answered = []
    monkeypatch.setattr(service, "_service_manager_pid", lambda: os.getpid() if bound else None)
    monkeypatch.setattr(service, "_begin_handover_observation", lambda: None)
    monkeypatch.setattr(OwedProof, "_ask", lambda _self: (time.sleep(scaled(0.2)), answered.append(1)))
    service.serve(
        foreground=not bound, spawner=lambda task, slot: Child(1), sleep=lambda _s: None, loops=1, drain_seconds=0
    )
    assert answered == ([1] if bound else [])


def test_a_proof_that_needs_a_replaced_file_ends_the_supervisor_for_the_new_hz(service, monkeypatch):
    """Without the proof no job is let in, so a supervisor that can't write it down would stand still for ever."""
    another = _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",))
    monkeypatch.setattr(_replaced_files, "_started_with", another)
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    monkeypatch.setattr(_replaced_files, "_noticed", threading.Event())
    monkeypatch.setattr(_start_check, "look", lambda: _start_check.Start("2.0.0"))

    def missing(*_args, **_kwargs):
        raise ImportError(name="heinzel.modules.system.daemon._later")

    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    monkeypatch.setattr(service, "_begin_handover_observation", lambda: None)
    monkeypatch.setattr(service, "attest_start", missing)
    with pytest.raises(_replaced_files.RestartingError):
        service.serve(
            spawner=lambda task, slot: Child(1), sleep=lambda _s: time.sleep(scaled(0.01)), loops=500, drain_seconds=0
        )


def test_a_proof_that_cannot_be_read_or_written_yet_stops_no_job(service, monkeypatch):
    tries, running = [], []

    def refused(*_args):
        raise OSError

    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    monkeypatch.setattr(service, "_begin_handover_observation", refused)
    monkeypatch.setattr(service, "attest_start", lambda observed, ticking: tries.append(observed) or len(tries) == 3)

    def spawner(task, _slot):
        running.append(task)
        return Child(500 + len(running))

    service.serve(spawner=spawner, sleep=lambda _s: time.sleep(scaled(0.01)), loops=50, drain_seconds=0)
    assert tries == [None, None, None]  # asked again while a lifecycle writer is busy, then no more
    assert running
