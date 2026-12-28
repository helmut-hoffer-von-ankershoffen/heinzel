"""One answer of `GET /api/org/meetings` asks the connector for the list of calendars once and reads each once."""

import threading
from collections import Counter
from datetime import UTC, datetime, timedelta
from itertools import count as count_up

import pytest
from fastapi.testclient import TestClient

from heinzel import CalendarSource, Config, Event, HeinzelError, Module, NotSupportedError, Window
from heinzel.heads import web
from heinzel.modules import org
from heinzel.modules.org import _attention_service, _reminder_reads
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.org._invitation_service import InvitationReads
from heinzel.modules.org._meetings_cache import FRESH, MeetingsCache
from heinzel.services.core._afresh import HEADER
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
AFRESH = {**AUTH, HEADER: "1"}
MONDAY = datetime(2026, 12, 6, 23, 10, tzinfo=UTC)  # ten past midnight in Berlin: the countdown begins before the week
WEDNESDAY = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
SUNDAY = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)  # it ends after the week


class World:
    """A connector that notes what it is asked, and the web head that asks it."""

    def __init__(self, make_kernel, monkeypatch, count: int | None) -> None:
        self.now = WEDNESDAY
        self.asked: Counter[str] = Counter()
        self.failing: set[str] = set()
        world, lock = self, threading.Lock()

        def note(what: str) -> None:
            with lock:
                world.asked[what] += 1

        class Diary:
            def events(self, window: Window) -> list[Event]:
                note("events")
                return world.held("0")

            def free_busy(self, people: str, window: Window) -> list[object]:
                return []

            def calendars(self) -> list[CalendarSource]:
                note("calendars")
                if count is None:
                    raise NotSupportedError("calendar", "calendars")  # noqa: EM101 - its two arguments are names
                return [CalendarSource(id=str(n), title=f"Calendar {n}", primary=n == 0) for n in range(count)]

            def events_for(self, calendar: str, window: Window) -> list[Event]:
                note(calendar)
                if calendar in world.failing:
                    msg = "it does not answer"
                    raise HeinzelError(msg)
                return world.held(calendar)

        diary = Module("diary", "Provides a calendar for tests.")
        diary.provides("calendar", modes={"read"})(Diary)
        config = Config(files=(), data={"capabilities": {"calendar": "diary"}, "org": {"timezone": "Europe/Berlin"}})
        self.kernel = make_kernel(builtins=True, diary=diary, config=config)
        for module in (org, _reminder_reads):
            real = module.local_now
            monkeypatch.setattr(module, "local_now", lambda zone, real=real: world.now.astimezone(real(zone).tzinfo))
        monkeypatch.setattr(_attention_service, "clock", lambda: world.now)
        monkeypatch.setattr(_reminder_reads, "online", lambda: True)
        # The invitations have a read of their own, nine days ahead, every two minutes at most: not this round.
        monkeypatch.setattr(InvitationReads, "events", lambda *_: None)
        app = web.build(self.kernel, port=8000, token=TOKEN, static=None)
        self.client = TestClient(app, base_url="http://127.0.0.1:8000")

    def held(self, calendar: str) -> list[Event]:
        start = self.now + timedelta(minutes=30 + int(calendar))
        return [Event(id=f"m{calendar}", title=f"Meeting {calendar}", start=start, end=start + timedelta(minutes=30))]

    def cards(self, headers: dict[str, str] = AUTH) -> dict:
        answer = self.client.get("/api/org/meetings", headers=headers)
        assert answer.status_code == 200
        return answer.json()


@pytest.fixture(params=["countdown", "agenda alone"])
def counting(request, monkeypatch) -> bool:
    on = request.param == "countdown"
    monkeypatch.setenv("HZ_FEATURES", FEATURE if on else "")
    return on


def once(count: int) -> dict[str, int]:
    return {"calendars": 1} | {str(n): 1 for n in range(count)}


@pytest.mark.parametrize("now", [MONDAY, WEDNESDAY, SUNDAY])
@pytest.mark.parametrize("count", [1, 5, 12])
def test_one_round_lists_once_and_reads_each_calendar_once(make_kernel, monkeypatch, counting, count, now) -> None:
    world = World(make_kernel, monkeypatch, count)
    world.now = now
    assert world.cards()["first"]["event"]["title"] == "Meeting 0"
    assert world.asked == once(count)


def test_a_clock_that_moves_on_during_the_round_adds_no_read(make_kernel, monkeypatch, counting) -> None:
    """On a Sunday evening the countdown reads past the week, and it begins a little after the round was planned."""
    world = World(make_kernel, monkeypatch, 2)
    world.now, ticks = SUNDAY, count_up()
    monkeypatch.setattr(_attention_service, "clock", lambda: SUNDAY + timedelta(milliseconds=next(ticks)))
    assert world.cards()["first"]["event"]["title"] == "Meeting 0"
    assert world.asked == once(2)


def test_a_connector_that_lists_no_calendars_is_read_once_too(make_kernel, monkeypatch, counting) -> None:
    world = World(make_kernel, monkeypatch, None)
    assert world.cards()["first"]["event"]["title"] == "Meeting 0"
    assert world.asked == {"calendars": 1, "events": 1}


def test_a_calendar_that_fails_is_asked_once_and_the_others_are_shown(make_kernel, monkeypatch, counting) -> None:
    world = World(make_kernel, monkeypatch, 3)
    world.failing = {"0"}
    said = world.cards()
    assert (said["problem"], said["first"]["event"]["title"]) == (None, "Meeting 1")
    assert world.asked == once(3)


def test_when_all_fail_the_card_says_why(make_kernel, monkeypatch, counting) -> None:
    world = World(make_kernel, monkeypatch, 2)
    world.failing = {"0", "1"}
    assert world.cards()["problem"] == "Calendar 0: it does not answer"
    assert world.asked == once(2)


def test_who_asks_afresh_or_after_an_act_gets_a_new_read(make_kernel, monkeypatch, counting) -> None:
    world = World(make_kernel, monkeypatch, 2)
    world.cards()
    world.cards()
    assert world.asked == once(2)  # within 30 seconds the kept one
    world.asked.clear()
    world.cards(AFRESH)
    assert world.asked == once(2)
    world.asked.clear()
    world.kernel.resolve(MeetingsCache).forget()  # as after an act of the person
    world.cards()
    assert world.asked == once(2)


def test_after_thirty_seconds_the_calendars_are_read_again(make_kernel, monkeypatch, counting) -> None:
    world = World(make_kernel, monkeypatch, 2)
    cache, at = world.kernel.resolve(MeetingsCache), [1000.0]
    cache.clock = cache.wall = lambda: at[0]
    world.cards()
    world.asked.clear()
    at[0] += FRESH
    world.cards()
    refresh = cache.refreshing()
    assert refresh is not None
    refresh.join(scaled(10))
    assert world.asked == once(2)
