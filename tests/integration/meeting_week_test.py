"""The week's one line: how meetings ended, as far as a click told, without titles, and gone once switched off."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.org import _meeting_beside
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.org._attention_store import Ran, Store, opened
from heinzel.modules.org._attention_week import WeekLine, week_line
from heinzel.modules.org._steady import LastGood
from tests.integration.web_attention_test import BOUNDARY, TOKEN, World, _meeting

pytestmark = pytest.mark.integration

FRIDAY = datetime(2026, 12, 11, 18, 0, tzinfo=UTC)
WEDNESDAY = FRIDAY - timedelta(days=2)


@pytest.fixture
def world(make_kernel, monkeypatch) -> World:
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    found = World(make_kernel, monkeypatch, writes=True)
    found.register()
    return found


def kept(now: datetime = BOUNDARY) -> list[Ran]:
    with opened(now, keep=False) as store:
        return list(store.week.values())


def look(world: World, minutes: float) -> dict:
    world.now = BOUNDARY + timedelta(minutes=minutes)
    return world.read()


def test_a_click_says_when_a_meeting_ended_and_no_click_says_nothing(world, settings):
    world.events = [_meeting("first", -30, 0), _meeting("second", 0, 30)]
    item = look(world, -5)
    assert [(ran.over, ran.came) for ran in kept()] == [(None, None)], "it runs"

    assert world.act(item, "join").status_code == 200

    (first, second) = sorted(kept(), key=lambda ran: ran.start)
    assert first.over == int((BOUNDARY - timedelta(minutes=5)).timestamp()), "joining the next one ends it"
    assert second.came == first.over
    look(world, 10)
    assert len(kept()) == 2, "the same meeting is kept once"
    more = json.loads((settings.state_dir / "calendar-reminders" / "attention-more.json").read_text())
    assert {key for held in more["week"].values() for key in held} <= {"start", "end", "over", "longer", "came"}
    assert not any(word in name for name in more["week"] for word in ("first", "second", "example"))


def test_made_longer_is_known_to_be_over_and_not_yet_takes_it_back(world):
    world.events = [_meeting("only", -30, 0)]
    item = look(world, -2)
    longer = world.act(item, "extend", minutes=5).json()["object"]
    assert [(ran.over, ran.longer) for ran in kept()] == [(None, True)]
    world.now = BOUNDARY + timedelta(minutes=4)
    assert world.act(longer, "ended").status_code == 200
    (ran,) = kept()
    assert ran.over == ran.end + 240, "against the end it was planned with"


def test_a_block_of_my_own_is_no_meeting(world):
    world.events = [_meeting("alone", -30, 0).model_copy(update={"attendees": [], "organizer": None})]
    look(world, -5)
    assert kept() == []


def test_switched_off_nothing_is_kept(world, monkeypatch):
    world.events = [_meeting("only", -30, 0)]
    look(world, -5)
    assert kept()
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__WEEK_LINE", "false")
    look(world, -4)
    assert kept() == []
    monkeypatch.delenv("HZ_ORG_COUNTDOWN__WEEK_LINE")
    look(world, -3)
    assert kept()
    LastGood(None).look_after(BOUNDARY, needed=False)
    assert kept() == [], "the countdown is off, or nobody is signed in"


def ran(at: datetime, over: int | None = None, *, longer: bool = False, came: int | None = None) -> Ran:
    start = int(at.timestamp())
    end = start + 1800
    return Ran(
        start=start,
        end=end,
        over=None if over is None else end + over * 60,
        longer=longer,
        came=None if came is None else start + came * 60,
    )


def test_the_line_counts_only_what_is_known():
    morning = FRIDAY.replace(hour=9)
    week = {
        "early": ran(morning, -10, came=0),
        "sharp": ran(morning + timedelta(hours=1), 0, came=4),
        "late": ran(morning + timedelta(hours=2), 7),
        "longer": ran(morning + timedelta(hours=3), longer=True),
        "nobody said": ran(morning + timedelta(hours=4)),
        "still running": ran(FRIDAY - timedelta(minutes=10)),
        "just over": ran(FRIDAY - timedelta(minutes=35)),
        "last week": ran(morning - timedelta(days=7), -20),
    }
    assert week_line(week, FRIDAY) == WeekLine(meetings=5, in_time=2, unknown=1, given=10, joined=2, on_time=1)


@pytest.mark.parametrize(("now", "count", "says"), [(WEDNESDAY, 2, False), (WEDNESDAY, 3, True), (FRIDAY, 1, True)])
def test_the_line_waits_until_there_is_something_to_say(now, count, says):
    week = {str(index): ran(now.replace(hour=8 + index), -1) for index in range(count)}
    assert (week_line(week, now) is not None) is says
    assert week_line({}, now) is None


def test_the_store_forgets_after_a_week(settings, world):
    with opened(FRIDAY) as store:
        assert isinstance(store, Store)
        store.week["old"] = ran(FRIDAY - timedelta(days=6))
    assert len(kept(FRIDAY)) == 1
    assert kept(FRIDAY + timedelta(days=2)) == []


def test_the_cards_serve_it_until_it_is_switched_off(world, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0)
    monkeypatch.setattr(_meeting_beside, "week_line", lambda week, _: week_line(week, FRIDAY))
    with opened(now) as store:
        store.week["one"] = ran(now - timedelta(hours=5), -5)
    session = {"Authorization": f"Bearer {TOKEN}"}
    served = world.client.get("/api/org/meetings", headers=session).json()["week"]
    assert (served["meetings"], served["in_time"], served["given"], served["unknown"]) == (1, 1, 5, 0)
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__WEEK_LINE", "false")
    assert world.client.get("/api/org/meetings", headers=session).json()["week"] is None
