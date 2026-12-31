"""The daemon says when no job runs, why, and what to do: "up, loaded" is no answer to that."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Check, Status
from heinzel.modules.system.daemon._alarming import job_checks
from heinzel.modules.system.daemon._heal_note import STATE, background_repair
from heinzel.modules.system.daemon._idle import RESTART, idle, liveness_checks, service_checks, service_health
from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo, Quarantine, Supervisor, TaskInfo
from heinzel.modules.system.daemon._resident import ResidentView
from heinzel.modules.system.daemon._status_item import status_item
from heinzel.services.core._headline import headline

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 23, 0, 29, 20, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def job(name="slack:listen", ran=NOW - 4 * MINUTE, every=60, **changes):
    values = {
        "job": name,
        "summary": "",
        "schedule": "",
        "scope": "user",
        "timeout_seconds": 60,
        "retries": 0,
        "catch_up": "latest",
        "next_run": NOW + MINUTE,
        "every_seconds": every,
        "last_as_of": ran,
        "last_disposition": None,
    }
    return JobInfo.model_construct(**(values | changes))


@pytest.mark.parametrize(
    ("pending", "alive", "why", "fix"),
    [
        (False, False, "still loading", f"Wait a few minutes; if it stays so: {RESTART}"),
        (True, False, "a change of the installation isn't finished", "hz system doctor fix"),
        (True, True, "a change of the installation isn't finished", "hz system doctor fix"),
        (False, True, "starts none", RESTART),
    ],
)
def test_due_jobs_that_do_not_run_are_said_with_the_minutes_the_cause_and_the_way_out(pending, alive, why, fix):
    """The Pro, 23 Dec: nothing ran from 00:25:57 on, and doctor said "up, loaded, every 1 minutes"."""
    found = idle([job(), job("weather:watch", every=300)], NOW, UTC, pending=pending, alive=alive)
    assert found.line.startswith("no job has run for 4 minutes: ")
    assert why in found.line
    assert found.fix == fix


def test_a_job_with_nothing_due_counts_once_its_slots_no_longer_go_by():
    """The service handled a slot for it four minutes ago and none since."""
    found = idle([job(ran=NOW - 50 * MINUTE, passed=NOW - 4 * MINUTE)], NOW, UTC, pending=False, alive=True)
    assert found.line.startswith("no job has run for 4 minutes: ")


def test_a_missed_slot_before_restart_does_not_make_a_working_supervisor_idle():
    """A six-hour job missed one slot, but the new service has worked and nothing is due yet."""
    now = NOW.replace(hour=10, minute=30)
    first = now.replace(hour=0, minute=23, second=0)
    rare = job("example:rare", ran=first, schedule="23 */6 * * *", every=None, next_run=first + timedelta(hours=12))
    quiet = job("example:quiet", ran=now - 3 * MINUTE, passed=now - MINUTE)
    supervisor = Supervisor(pid=123, version="1", since=now - timedelta(hours=2))
    task = TaskInfo(id=rare.job, trigger="cron", next=rare.next_run)
    resident = ResidentView(supervisor=supervisor, tasks=[task])
    jobs = [rare, quiet]
    assert idle(jobs, now, UTC, pending=False, alive=True, resident=resident) is None
    # A queued catch-up, a held installation, or a fresh miss on this supervisor must still alarm.
    task.overdue = True
    assert idle(jobs, now, UTC, pending=False, alive=True, resident=resident) is not None
    task.overdue = False
    assert idle(jobs, now, UTC, pending=True, alive=True, resident=resident) is not None
    later = now + timedelta(hours=2)
    quiet.passed = later - MINUTE
    task.next = first + timedelta(hours=18)
    assert idle(jobs, later, UTC, pending=False, alive=True, resident=resident) is not None


def test_a_run_that_broke_off_without_a_receipt_was_a_run():
    """The Pro, 25 Dec: weather:watch ended with an error as it began; two minutes on, a restart was advised."""
    broke = job("weather:watch", every=300, ran=NOW - 8 * MINUTE, tried=NOW - 3 * MINUTE)
    assert idle([broke], NOW, UTC, pending=False, alive=True) is None
    held = broke.model_copy(update={"last_as_of": NOW - 20 * MINUTE, "tried": NOW - 15 * MINUTE})
    assert idle([held], NOW, UTC, pending=False, alive=True).line.startswith("no job has run for 15 minutes: ")


@pytest.mark.parametrize("ago", range(5))
def test_slots_that_went_by_are_no_runs_while_a_due_job_is_held(ago):
    """Nothing starts for 22 minutes; the service still lets the slots of a job with nothing due go by."""
    held = job("hm:tell", every=300, ran=NOW - 22 * MINUTE)
    rests = job("weather:watch", every=300, ran=NOW - 22 * MINUTE, passed=NOW - ago * MINUTE)
    found = idle([held, rests], NOW, UTC, pending=True, alive=True)
    assert found is not None
    assert found.line.startswith("no job has run for 22 minutes: ")


def test_a_silent_service_counts_before_any_slot_is_missed():
    """The meeting reminders have no slots: they run all the time, or not at all."""
    reminders = job("org:calendar-reminders", ran=None, next_run=None)
    five = job("weather:watch", every=300, ran=NOW - 3 * MINUTE)
    beat = NOW - timedelta(minutes=2, seconds=5)
    found = idle([reminders, five], NOW, UTC, pending=False, alive=False, beat=beat)
    assert found.line.startswith("no job has run for 2 minutes: its process is still loading")
    assert idle([reminders, five], NOW, UTC, pending=False, alive=False, beat=NOW - MINUTE) is None
    assert idle([], NOW, UTC, pending=False, alive=False, beat=beat) is None


@pytest.mark.parametrize(
    "jobs",
    [
        [],
        [job(ran=None)],  # nothing ran yet: a new installation
        [job(ran=NOW - timedelta(seconds=90))],
        [job(every=3600)],  # none is due
        [job(problem="can't run")],
        [job(next_run=None)],  # a resident one has no slots
        [job(), job("weather:watch", ran=NOW - timedelta(seconds=30), every=300)],  # others run
        [job(ran=NOW - 50 * MINUTE, passed=NOW - MINUTE)],  # nothing was due: the service looked at its slots
    ],
)
def test_it_is_quiet_while_jobs_run_or_none_is_due(jobs):
    assert idle(jobs, NOW, UTC, pending=False, alive=True) is None


def status(**changes):
    values = {
        "platform": "darwin",
        "installed": True,
        "owned": True,
        "loaded": True,
        "paused": False,
        "interval_minutes": 1,
        "executable": None,
        "last_tick": NOW - MINUTE,
        "jobs": 2,
        "failing": [],
    }
    return DaemonStatus(**(values | changes))


def test_doctor_and_the_menu_bar_say_it_and_name_the_way_out():
    said = idle([job()], NOW, UTC, pending=False, alive=False)
    shown = status(idle=said.line, idle_fix=said.fix)
    found = liveness_checks(shown, shown.last_tick, NOW, 3 * MINUTE)
    assert [(check.name, check.status) for check in found] == [("jobs", Status.DEGRADED), ("last tick", Status.UP)]
    assert (found[0].detail, found[0].fix) == (said.line, said.fix)
    item = status_item(shown, NOW)
    assert (item.text, item.tone) == ("Background service runs no jobs", "bad")
    assert item.detail[0].text == "No job has run for 4 minutes"
    assert status_item(status(), NOW).tone != "bad"


def test_a_paused_service_is_idle_on_purpose():
    shown = status(idle="no job has run for 4 minutes: x", paused=True)
    assert [check.name for check in liveness_checks(shown, shown.last_tick, NOW, 3 * MINUTE)] == ["last tick"]


@pytest.mark.parametrize(
    ("repair", "remedy", "by_itself"),
    [
        ("failed", "Restart it under Settings, Background service", None),
        ("tries", None, "Heinzel tries to start it again by itself"),
        ("blocked", "Allow Heinzel in the background in System Settings", None),
        (None, None, None),
    ],
)
def test_a_stopped_service_says_who_starts_it_again(repair, remedy, by_itself):
    (found,) = service_checks(status(loaded=False), "Run `hz system doctor fix`", repair)
    assert (found.status, found.remedy, found.by_itself) == (Status.DEGRADED, remedy, by_itself)
    assert found.fix == "Run `hz system doctor fix`"


def test_a_service_the_repair_could_not_start_is_the_persons_and_comes_first(tmp_path):
    """It read "Heinzel tries to start it again by itself" for hours, below what the team recommends (review M1)."""
    note = tmp_path / STATE
    said = {"checked_at": NOW.isoformat(), "blocked": False, "failures": 9}
    note.write_text(json.dumps(said | {"retry_at": (NOW + timedelta(hours=6)).isoformat()}))
    note.chmod(0o600)
    repair = background_repair(tmp_path, NOW)
    found = service_health(status(loaded=False), "Run `hz system doctor fix`", repair, NOW)
    assert [check.by_itself for check in found] == [None]
    team = Check(name="team", status=Status.DEGRADED, detail="x", cause="Your team recommends something")
    first = headline({"org": [team], "system.daemon": found})
    assert first is not None
    assert first.title == "The background service doesn't start, so no job or reminder runs"
    assert first.detail == "Restart it under Settings, Background service. 1 more in Doctor."
    assert first.calm is False


def test_what_the_doctor_sends_the_person_to_restart_is_what_the_settings_offer_it_for():
    shown = status(last_tick=NOW - 16 * MINUTE, interval_minutes=5)
    (_, tick) = service_health(shown, "", None, NOW)
    assert (tick.status, tick.remedy) == (Status.DEGRADED, "Restart it under Settings, Background service")
    paused = service_health(status(paused=True, last_tick=NOW - 16 * MINUTE), "", None, NOW)
    assert [check.remedy for check in paused if check.status is not Status.UP] == [
        "Resume it under Settings, Background service"
    ]


@pytest.mark.parametrize("trying", [True, False])
def test_a_stopped_job_is_not_said_to_be_tried_again_when_nothing_tries_it(trying):
    """Paused or not loaded, the service starts nothing; and what failed again since doesn't mend itself."""
    stopped = {"since": NOW, "reason": "it failed", "lifted_by": "x", "next_trial": NOW, "trying": trying}
    waits = [job(quarantine=Quarantine(**stopped))]
    (found,) = job_checks(waits, None, NOW, UTC, working=False)
    assert found.by_itself is None
    failed = [job(quarantine=Quarantine(**stopped, failed_again=True))]
    (found,) = job_checks(failed, None, NOW, UTC)
    assert found.by_itself is None


@pytest.mark.parametrize(
    ("changes", "by_itself"),
    [
        ({}, None),  # it is never tried again: the person must act
        ({"trying": True}, "Heinzel is trying it again now"),
        ({"next_trial": NOW}, "Heinzel tries it again by itself, next at 2026-12-23 00:29"),
    ],
)
def test_a_quarantined_job_says_whether_it_is_tried_again(changes, by_itself):
    stopped = Quarantine(since=NOW, reason="it failed", lifted_by="hz system daemon release", **changes)
    (found,) = job_checks([job(quarantine=stopped)], None, NOW, UTC)
    assert (found.cause, found.by_itself) == ("The job slack:listen was stopped, because it kept failing", by_itself)
