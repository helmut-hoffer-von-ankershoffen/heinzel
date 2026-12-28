"""A job on days of the month, and one whose missed run is of no use after some time (ADR 0194).

The background service wakes a job on days of the month every day, and hz counts the days itself.
"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from heinzel import HeinzelError, JobInactive
from heinzel.modules.heinzel._job_fields import as_stored
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._job_times import latest_start, next_time, runs_a_week, too_late, when_in_words
from heinzel.modules.heinzel._said_language import times
from tests.unit.modules.heinzel_job_operations_test import (
    TASK,
    TITLE,
    kernel,
    session,
    through,
    user,
)
from tests.unit.modules.heinzel_one_day_test import Days
from tests.unit.modules.heinzel_own_schedule_test import berlin

__all__ = ["berlin", "kernel", "session", "through", "user"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "berlin")]

MONDAY = datetime(2026, 12, 28, 8, tzinfo=UTC)
"""Nine in the morning in Berlin."""
FIRST = JobWhen(times=["06:00"], of_month=["1"])
NIGHT = JobWhen(times=["04:00"], not_after="05:30")


@pytest.fixture
def pip(tmp_path, monkeypatch):
    made = Days(tmp_path, monkeypatch)
    made.now = MONDAY
    with made.user.local("cli"):
        yield made


def begin(pip, when: JobWhen, **more) -> None:
    pip.job(when=when, **more)
    pip.wait(minutes=1)


def wakes(pip, slot: datetime, *, late: timedelta = timedelta(seconds=2)):
    """The background service wakes the job for this time, `late`."""
    pip.now = slot + late
    with pip.as_service():
        return pip.runs.due(pip.session, "blog", slot)


def last(pip):
    return pip.journal.runs(pip.session, "blog")[0]


def nights(day: int, hour: int = 3, month: int = 1) -> datetime:
    return datetime(2027, month, day, hour, tzinfo=UTC)


# Days of the month ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "words", "german", "comes"),
    [
        (["1"], "on the 1st of each month at 06:00", "am 1. jedes Monats um 06:00", ["01-01", "02-01"]),
        (["last"], "on the last day of each month at 06:00", "", ["12-31", "01-31"]),
        (["1", "15"], "on the 1st and the 15th of each month at 06:00", "", ["01-01", "01-15"]),
        (["31"], "on the 31st of each month (or its last day) at 06:00", "", ["12-31", "01-31", "02-28"]),
        (["first workday"], "on the first workday of each month at 06:00", "", ["01-01", "02-01"]),
        (["Last Friday"], "on the last Friday of each month at 06:00", "", ["01-29", "02-26"]),
    ],
)
def test_the_days_of_the_month_in_words_and_when_it_comes_next(said, words, german, comes):
    when = JobWhen.model_validate({"times": ["06:00"], "of_month": said})
    assert when_in_words(when) == words
    if german:
        assert times("German", words) == german
    found, at = [], MONDAY
    for _ in comes:
        at = next_time(when, at)
        found.append(f"{at.astimezone():%m-%d}")
    assert found == comes


def test_it_runs_on_its_day_alone(pip):
    begin(pip, FIRST)
    assert pip.comes(40) == ["Fri 06:00", "Mon 06:00"]  # 1 January and 1 February


def test_a_first_that_was_missed_is_made_up_for_by_the_next_wake_and_once(pip):
    begin(pip, FIRST)
    assert isinstance(wakes(pip, datetime(2026, 12, 31, 5, tzinfo=UTC)), JobInactive)
    assert wakes(pip, nights(3, 5))["outcome"] == "done"
    assert last(pip).meant_for == nights(1, 5)
    assert isinstance(wakes(pip, nights(4, 5)), JobInactive)


def test_a_first_from_before_the_job_was_there_is_not_made_up_for(pip):
    begin(pip, JobWhen(times=["06:00"], of_month=["28"]))  # today, but the job came three hours later
    assert isinstance(wakes(pip, datetime(2026, 12, 29, 5, tzinfo=UTC)), JobInactive)


def test_how_often_it_comes_in_a_week_is_a_share_of_the_month():
    assert runs_a_week(FIRST) == pytest.approx(12 / 365.25 * 7)
    assert runs_a_week(JobWhen(times=["06:00"])) == 7


# Not after ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ({"times": ["06:00"], "of_month": ["1"], "days": ["mon"]}, "of_month stands instead of days"),
        ({"times": ["06:00"], "of_month": ["32"]}, "pattern"),
        ({"every_minutes": 60, "not_after": "05:00"}, "goes with clock times"),
        ({"times": ["06:00"], "not_after": "06:03"}, "at least 5 minutes"),
        ({"times": ["06:00"], "not_after": "06:00"}, "at least 5 minutes"),
    ],
)
def test_what_does_not_go_together_is_refused(said, why):
    with pytest.raises(ValidationError, match=why):
        JobWhen.model_validate(said)


def test_the_latest_start_is_the_first_such_time_after_its_own():
    assert latest_start(NIGHT, nights(5)) == nights(5, 4) + timedelta(minutes=30)
    late = JobWhen(times=["23:00"], not_after="02:00")
    assert latest_start(late, nights(5, 22)) == nights(6, 1)
    assert latest_start(JobWhen(times=["23:00"]), nights(5, 22)) is None


def test_the_latest_start_itself_still_counts():
    latest = nights(5, 4) + timedelta(minutes=30)
    assert too_late(NIGHT, nights(5), latest + timedelta(seconds=59)) == ""
    assert too_late(NIGHT, nights(5), latest + timedelta(minutes=1)) != ""
    assert too_late(NIGHT, None, latest + timedelta(days=9)) == ""  # Try it now is never too late


def test_a_missed_run_begins_until_then_and_is_left_out_later_and_that_is_said(pip):
    begin(pip, NIGHT, tell="every-time")
    assert wakes(pip, nights(5), late=timedelta(minutes=80))["outcome"] == "done"
    asked = len(pip.prompts)
    assert wakes(pip, nights(6), late=timedelta(hours=6))["outcome"] == "skipped"
    run = last(pip)
    assert run.reason == (
        "It was left out: it was meant for 04:00 and could begin only at 10:00, but not after 05:30, as its times say."
    )
    assert run.cost_usd is None
    assert len(pip.prompts) == asked  # no AI heard of it
    assert pip.messages()[-1] == ("assistant", run.reason, "failed")
    assert pip.notices.sent[-1][1] == run.reason


def test_one_that_was_missed_on_another_day_names_that_day(pip):
    begin(pip, JobWhen(times=["06:00"], of_month=["1"], not_after="09:00"))
    assert wakes(pip, nights(3, 5))["outcome"] == "skipped"
    assert "it was meant for 06:00 on Friday, 1 January and could begin only at 06:00" in last(pip).reason


# How it is said -------------------------------------------------------------------------------------------------------


def when_of(pip) -> JobWhen:
    return pip.journal.jobs(pip.session)[0].job.when


def test_a_heinzel_changes_both_and_what_is_left_out_stays(pip):
    begin(pip, JobWhen(times=["06:00"], days=["mon"]))
    said = pip.says_of_the_job(of_month=["1st"], not_after="09:00")
    assert "on the 1st of each month at 06:00, if missed not after 09:00" in said
    pip.says_of_the_job(at=["07:00"])
    assert when_of(pip) == JobWhen(times=["07:00"], of_month=["1"], not_after="09:00")
    pip.says_of_the_job(not_after="")
    assert when_of(pip) == JobWhen(times=["07:00"], of_month=["1"])
    pip.says_of_the_job(days=["fri"])
    assert when_of(pip) == JobWhen(times=["07:00"], days=["fri"])
    pip.says_of_the_job(of_month=["last"])
    pip.says_of_the_job(of_month=[])
    assert when_of(pip) == JobWhen(times=["07:00"])


def test_both_are_stored_only_where_somebody_said_them():
    assert "of_month" not in str(as_stored(JobWhen(times=["06:00"])))
    assert "not_after" not in str(as_stored(JobWhen(times=["06:00"])))
    assert as_stored(FIRST)["of_month"] == ["1"]


def test_a_person_saves_both_and_a_form_that_does_not_know_them_keeps_them(through):
    [first] = through("save-job", task=TASK, title=TITLE, at=["06:00"], of_month=["last"], not_after="08:00").jobs
    whole = JobWhen(times=["06:00"], of_month=["last"], not_after="08:00")
    assert first.job.when == whole
    this = {"task": TASK, "title": TITLE, "job_id": first.job.job_id}
    assert through("save-job", **this, at=["06:00"]).jobs[0].job.when == whole
    [weekly] = through("save-job", **this, at=["06:00"], days=["mon"], not_after="").jobs
    assert weekly.job.when == JobWhen(times=["06:00"], days=["mon"])
    through("save-job", **this, at=["06:00"], of_month=["1"])
    [daily] = through("save-job", **this, at=["06:00"], of_month=["none"]).jobs
    assert daily.job.when == JobWhen(times=["06:00"])
    with pytest.raises(HeinzelError, match="at least 5 minutes"):
        through("save-job", **this, at=["06:00"], not_after="06:01")
