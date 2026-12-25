"""A notice a person ordered with a time comes at its time, only then, and never as one of a pile (ADR 0043, 0194)."""

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import CatchUp, Notice, NoticeKind
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, JobWhen
from heinzel.modules.heinzel._job_times import crons, over_at, when_in_words
from heinzel.modules.heinzel._job_turn import said_to
from heinzel.modules.system.daemon._schedule import latest
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.notify_service_test import BERLIN, clock, make, runner  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HOURLY = JobWhen(every_minutes=60)
FRIDAY_EVENING = datetime(2026, 12, 25, 18, 0, 20, tzinfo=BERLIN)
SATURDAY_NIGHT = datetime(2026, 12, 26, 3, 0, 20, tzinfo=BERLIN)
WEEKDAY = datetime(2026, 12, 23, 10, 0, 20, tzinfo=BERLIN)


@pytest.fixture(autouse=True)
def berlin():
    """This computer's own zone is Berlin; Linux takes a new `TZ` only when it is told to."""
    with pytest.MonkeyPatch.context() as local:
        local.setenv("TZ", "Europe/Berlin")
        time.tzset()
        yield
    time.tzset()


def tell(service, now: datetime, when: JobWhen = HOURLY, *, ordered: bool = True, job: str = "job") -> str:
    """The report of a run that ends at `now`, as `RunNotice` sends it."""
    said = f"It is {now:%H:%M}."
    more = {"order": job, "expires": over_at(when, now)} if ordered else {}
    assert service.emit_once(
        NoticeKind.HEINZEL, "The time", said, route="/", command="hz", key=f"{job}:{now.isoformat()}", **more
    )
    return said


def shown(service, now: datetime) -> list[str]:
    """What pops up at `now`; it counts as shown then."""
    from heinzel import Delivery

    return [notice.body for notice in service.deliver([n.id for n in service.due(now)], Delivery.WEB)]


@pytest.mark.parametrize("now", [FRIDAY_EVENING, SATURDAY_NIGHT])
def test_an_ordered_notice_comes_at_its_time_also_outside_working_hours(make, clock, now):  # noqa: F811
    service, clock.now = make(), now
    said = tell(service, now)
    waits = tell(service, now + timedelta(seconds=1), ordered=False)
    assert shown(service, now) == [said]
    assert waits not in shown(service, now)


def test_one_that_nobody_saw_is_gone_when_the_next_is_due(make, clock):  # noqa: F811
    service, clock.now = make(), FRIDAY_EVENING
    tell(service, clock.now)
    clock.now += timedelta(minutes=59, seconds=30)
    assert len(service.due()) == 1
    clock.now += timedelta(seconds=30)
    assert service.due() == []
    clock.now += timedelta(days=3)  # Monday morning
    assert service.due() == []


def test_waking_after_three_hours_tells_one_time_the_one_it_is_then(make, clock):  # noqa: F811
    service, clock.now = make(), datetime(2026, 12, 26, 13, 0, 20, tzinfo=BERLIN)
    tell(service, clock.now)
    woke = clock.now = datetime(2026, 12, 26, 16, 20, tzinfo=BERLIN)
    slot = latest(crons(HOURLY)["every"], woke - timedelta(hours=3, minutes=19), woke, BERLIN)
    assert slot == datetime(2026, 12, 26, 16, 0, tzinfo=BERLIN)  # `CatchUp.LATEST`: one run, for the newest time
    run = JobRun(run_id="r", job_id="j", meant_for=slot, started_at=woke, outcome="running")
    job = HeinzelJob(job_id="j", title="The time", task="Say what time it is now.", when=HOURLY, tell="every-time")
    assert said_to(job, "", run).startswith("It is Saturday, 2026-12-26, 16:20 (Europe/Berlin).")
    assert shown(service, woke) == []
    said = tell(service, woke)
    assert shown(service, woke) == [said] == ["It is 16:20."]


def test_an_hourly_one_is_one_line_in_the_list_and_not_24_a_day(make, clock):  # noqa: F811
    service, clock.now = make(), WEEKDAY
    other = tell(service, clock.now, ordered=False)
    for _ in range(24):
        said = tell(service, clock.now)
        clock.now += timedelta(hours=1)
    assert [notice.body for notice in service.recent()] == [said, other]
    assert len(service.store.read()) == 3  # with the one before, which the heads take off the screen


def test_quiet_mode_holds_it_too(make, clock):  # noqa: F811
    service, clock.now = make(quiet=True), WEEKDAY
    tell(service, clock.now)
    assert service.due() == []


def test_one_every_five_minutes_is_not_held_and_leaves_the_others_their_room(make, clock):  # noqa: F811
    service, clock.now = make(per_hour=2), WEEKDAY
    seen = list[str]()
    for turn in range(36):
        tell(service, clock.now, JobWhen(every_minutes=5))
        seen += shown(service, clock.now)
        clock.now += timedelta(minutes=5, seconds=9 if turn % 2 else -9)  # a run takes a moment, never the same
    assert len(seen) == 36
    others = [tell(service, clock.now + timedelta(seconds=n), ordered=False) for n in range(3)]
    assert shown(service, clock.now) == others[:2]


def test_all_jobs_together_have_a_limit_for_an_hour_and_the_next_one_says_so(make, clock):  # noqa: F811
    service, clock.now = make(), SATURDAY_NIGHT
    seen = list[datetime]()
    for _ in range(14):
        for job in range(15):
            clock.now += timedelta(seconds=1)
            tell(service, clock.now, JobWhen(every_minutes=5), job=f"job-{job}")
            seen += [clock.now] * len(shown(service, clock.now))
        clock.now += timedelta(minutes=4, seconds=45)
    assert max(sum(first <= at < first + timedelta(hours=1) for at in seen) for first in seen) == 13
    assert {notice.held for notice in service.recent()} >= {"more than 12 notices of jobs this hour"}
    assert len(service.recent()) == 15  # one line for each job


@pytest.mark.parametrize(
    ("when", "now", "over"),
    [
        (HOURLY, FRIDAY_EVENING, FRIDAY_EVENING.replace(hour=19, second=0)),
        (JobWhen(every_minutes=5), WEEKDAY, WEEKDAY.replace(minute=5, second=0)),
        (JobWhen(times=["07:00"]), WEEKDAY.replace(hour=7), datetime(2026, 12, 24, tzinfo=BERLIN)),
        (JobWhen(times=["07:00", "19:00"]), WEEKDAY.replace(hour=7), WEEKDAY.replace(hour=19, second=0)),
        (JobWhen(times=["23:55"]), WEEKDAY.replace(hour=23, minute=55), WEEKDAY + timedelta(hours=14, minutes=55)),
        (JobWhen(), WEEKDAY, datetime(2026, 12, 24, tzinfo=BERLIN)),
    ],
)
def test_it_is_old_when_the_next_one_is_due_or_the_day_is_over(when, now, over):
    assert over_at(when, now) == over


def test_a_night_with_a_change_of_the_clock_ends_at_midnight():
    before = datetime(2026, 10, 25, 1, 0, tzinfo=ZoneInfo("Europe/Berlin"))  # 25 hours long
    assert over_at(JobWhen(times=["01:00"]), before) == datetime(2026, 10, 26, tzinfo=BERLIN)


@pytest.mark.parametrize(
    ("when", "words"),
    [
        (HOURLY, "every hour, on the hour, day and night"),
        (JobWhen(every_minutes=5), "every 5 minutes, day and night"),
        (JobWhen(times=[f"{hour:02}:00" for hour in range(8, 23)]), "every day, every hour from 08:00 to 22:00"),
        (JobWhen(times=["08:00", "10:00", "12:00"], days=["sat"]), "Sat at 08:00, 10:00, 12:00"),
        (JobWhen(times=["07:00"], days=["mon", "tue"]), "Mon, Tue at 07:00"),
    ],
)
def test_the_times_in_words_say_whether_it_comes_at_night(when, words):
    assert when_in_words(when) == words


@pytest.mark.parametrize("tells", ["every-time", "needs-you"])
def test_only_the_report_of_a_job_that_tells_every_time_is_ordered(tmp_path, tells):
    house = House(tmp_path)
    with house.user.local("cli"):
        house.job(tell=tells, when=HOURLY)
        house.steps = [("job_tell", {"text": "Look."})] if tells == "needs-you" else []
        house.due()
    [more] = house.notices.more
    assert (more["order"] == f"{house.session}:blog") is (tells == "every-time")
    assert (more["expires"] is not None) is (tells == "every-time")


def test_a_failure_waits_like_any_other_notice(tmp_path):
    house = House(tmp_path)
    house.model = None  # the turn can't run
    with house.user.local("cli"):
        house.job(tell="every-time", when=HOURLY)
        house.due()
    [more] = house.notices.more
    assert (more["order"], more["expires"]) == (None, None)


def test_an_older_service_in_memory_still_takes_the_notice(tmp_path):
    """One of a published hz whose files were replaced knows no `order` (ADR 0180)."""
    house = House(tmp_path)
    taken = list[str]()

    def emit_once(kind, title, body, *, route, command, key, helper=None, expires=None):  # noqa: PLR0913 - as published
        taken.append(body)
        return True

    house.notices.emit_once = emit_once
    with house.user.local("cli"):
        house.job(tell="every-time", when=HOURLY)
        house.due()
    assert taken == ["All pages answer."]


def test_a_notice_of_an_older_hz_counts_as_not_ordered():
    from heinzel.modules.system.notify._policy import order_of

    assert order_of(Notice.model_construct()) is None
    assert order_of(object()) is None
    assert CatchUp.LATEST == "latest"
