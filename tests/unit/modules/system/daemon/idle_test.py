"""The daemon says when no job runs, why, and what to do: "up, loaded" is no answer to that."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Status
from heinzel.modules.system.daemon._alarming import job_checks
from heinzel.modules.system.daemon._idle import RESTART, idle, liveness_checks, service_checks
from heinzel.modules.system.daemon._models import DaemonStatus, JobInfo, Quarantine
from heinzel.modules.system.daemon._status_item import status_item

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
        ("tries", None, "Heinzel tries to start it again by itself"),
        ("blocked", "Allow Heinzel in the background in System Settings", None),
        (None, None, None),
    ],
)
def test_a_stopped_service_says_who_starts_it_again(repair, remedy, by_itself):
    (found,) = service_checks(status(loaded=False), "Run `hz system doctor fix`", repair)
    assert (found.status, found.remedy, found.by_itself) == (Status.DEGRADED, remedy, by_itself)
    assert found.fix == "Run `hz system doctor fix`"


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
