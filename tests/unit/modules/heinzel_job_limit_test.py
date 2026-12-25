"""What a Heinzel's jobs may use in a day: the day's sum, the pause with one notice, and the press that goes on."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError, JobInactive, SessionEvent, UsageEntry
from heinzel.modules.heinzel import _job_operations
from heinzel.modules.heinzel._job_limit import LIMIT, USUAL, WENT_ON, day_limit, go_on, limit_of, set_limit
from heinzel.modules.heinzel._job_records import ENDED
from heinzel.modules.heinzel._job_tools import JobTools
from tests.unit.modules.heinzel_job_runs_test import House

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOON = datetime(2026, 3, 4, 12, tzinfo=UTC)


def event(kind, hours=0.0, **data) -> SessionEvent:
    """One record, so many hours after noon."""
    return SessionEvent(seq=1, prev="0" * 64, ts=NOON + timedelta(hours=hours), kind=kind, data=data)


def ran(cost, hours=0.0) -> SessionEvent:
    return event(ENDED, hours, job_id="blog", outcome="done", cost_usd=cost)


@pytest.mark.parametrize(
    ("events", "used", "held"),
    [
        ([], 0, False),
        ([ran(0.4), ran(0.5)], 0.9, False),
        ([ran(0.6), ran(0.5)], 1.1, True),
        ([ran(5, hours=-24), ran(0.5)], 0.5, False),  # yesterday's
        ([ran(None), ran(0.5)], 0.5, False),  # an AI that names no price
        ([ran(1.2), event(WENT_ON), ran(0.7)], 1.9, False),  # as much once more
        ([ran(1.2), event(WENT_ON), ran(0.7), ran(0.4)], 2.3, True),
        ([event(WENT_ON, hours=-24), ran(1.2)], 1.2, True),  # that was for yesterday
        ([event(LIMIT, hours=-99, usd=3.0), ran(1.2)], 1.2, False),
        ([event(LIMIT, usd=None), ran(99)], 99, False),
        ([ran(1.2), event(LIMIT, usd=2.0)], 1.2, False),  # more than before, so they go on
        ([ran(0.6), event(LIMIT, usd=0.5)], 0.6, True),
    ],
)
def test_the_day_is_the_sum_of_its_runs(events, used, held):
    day = day_limit(events, NOON)
    assert day.used_usd == pytest.approx(used)
    assert (day.until is not None) is held
    if held:
        midnight = day.until.astimezone()
        assert NOON < midnight <= NOON + timedelta(days=1)
        assert (midnight.hour, midnight.minute) == (0, 0)


class Dear(House):
    """Its AI says that each answer cost sixty cents."""

    def __init__(self, tmp_path) -> None:
        super().__init__(tmp_path)
        self.entries: list[UsageEntry] = []
        dispatch = self.chat.dispatch

        async def dear(*args, job=None, **more):
            answer = await dispatch(*args, job=job, **more)
            if job is not None:
                job.meters[0].entries[:] = [UsageEntry(at=datetime.now(UTC), cause="scheduled", cost_usd=0.6)]
            return answer

        self.chat.dispatch = dear


@pytest.fixture
def dear(tmp_path):
    house = Dear(tmp_path)
    with house.user.local("cli"):
        yield house


def test_the_jobs_pause_at_the_limit_and_their_person_hears_it_once(dear):
    dear.job(tell="never")
    assert dear.due()["outcome"] == "done"
    assert dear.notices.sent == []
    assert dear.last().cost_usd == 0.6
    assert dear.due()["outcome"] == "done"  # begun below the limit, it is not cut off
    [(title, body)] = set(dear.notices.sent)
    assert title.endswith("pauses until tomorrow")
    assert "about $1.20 today" in body
    assert "$1.00 a day" in body
    held = dear.due()
    assert isinstance(held, JobInactive)
    assert "a day" in held.reason
    assert len({each["key"] for each in dear.notices.more}) == 1  # the notification service sends a key once
    assert dear.notices.more[0]["route"] == f"/heinzel/{dear.session}"
    go_on(dear.crud, dear.session)
    assert dear.due()["outcome"] == "done"
    assert dear.due()["outcome"] == "done"
    assert isinstance(dear.due(), JobInactive)
    assert len({each["key"] for each in dear.notices.more}) == 2  # held once more, said once more


def test_a_press_runs_a_held_job_all_the_same(dear):
    dear.job(tell="never")
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    assert isinstance(dear.due(), JobInactive)
    assert dear.runs.now(dear.session, "blog", wait=True).outcome == "done"


def test_a_run_that_fails_has_used_it_too(dear):
    async def breaks(*_args, job=None, **_more):
        from heinzel.modules.heinzel._turn_use import TurnMeter

        job.meters.append(TurnMeter("s", "t", "scheduled"))
        job.meters[0].record(UsageEntry(at=datetime.now(UTC), cause="scheduled", cost_usd=0.2))
        job.meters[0].record(UsageEntry(at=datetime.now(UTC), cause="scheduled"))
        msg = "The provider is busy"
        raise HeinzelError(msg)

    dear.chat.dispatch = breaks
    dear.job(tell="never")
    assert dear.due()["outcome"] == "failed"
    assert limit_of(dear.crud, dear.session).used_usd == pytest.approx(0.2)


def test_the_page_says_when_a_held_job_runs_again(dear):
    dear.job(tell="never", when={"every_minutes": 60})
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    standing = dear.journal.standing(dear.session)
    day = limit_of(dear.crud, dear.session)
    view = _job_operations._view(dear.journal, dear.session, standing.jobs[0], retired=False, held_until=day.until)
    assert view.next_run == day.until  # the full hour at midnight


def test_the_same_limit_again_and_a_press_without_need_write_nothing(dear):
    before = len(dear.crud.repository.control_read(dear.session).events)
    set_limit(dear.crud, dear.session, USUAL)
    go_on(dear.crud, dear.session)
    assert len(dear.crud.repository.control_read(dear.session).events) == before


def test_a_limit_is_a_cent_at_least(dear):
    set_limit(dear.crud, dear.session, 0.0001)
    assert limit_of(dear.crud, dear.session).usd == 0.01


def test_a_person_says_it_in_a_sentence_and_hz_says_what_changed(dear):
    dear.job(tell="never")
    tools = JobTools(dear.crud, dear.session, None)
    assert "$2.50 a day" in tools.dispatch("day_limit", {"usd": 2.5})
    assert tools.with_changes("Done.").endswith("Its jobs may use in a day: $2.50. Before: $1.00.")
    set_limit(dear.crud, dear.session, 0.5)
    dear.due()
    again = JobTools(dear.crud, dear.session, None)
    assert "paused until tomorrow" in again.dispatch("day_limit", {"usd": 0.4})
    assert "run at their times" in again.dispatch("day_limit", {"go_on": True})
    assert again.with_changes("Done.").endswith("Before: $0.50. Its jobs go on today.")
    assert "no limit" in again.dispatch("day_limit", {"usd": 0})
    assert limit_of(dear.crud, dear.session).usd is None
    with pytest.raises(HeinzelError, match="usd"):
        again.dispatch("day_limit", {"usd": -1})


def test_after_a_stranger_s_words_a_heinzel_does_not_touch_its_limit(dear):
    class Read:
        def has_read(self) -> bool:
            return True

    tools = JobTools(dear.crud, dear.session, None, rights=Read())
    with pytest.raises(HeinzelError, match="on your page"):
        tools.dispatch("day_limit", {"usd": 0})
    assert limit_of(dear.crud, dear.session).usd == USUAL
