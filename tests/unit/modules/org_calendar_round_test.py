"""A round of calendar reads (`_calendar_round`) asks once and answers as separate reads would."""

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Event, HeinzelError, NotSupportedError, Participant, Window
from heinzel.modules.org import _agenda, _attention_service
from heinzel.modules.org._agenda import READERS, agenda_window, read_agenda, read_week, reading, week_window
from heinzel.modules.org._attention_service import countdown_window, read_events
from heinzel.modules.org._calendar_round import CalendarRound, joined
from heinzel.modules.org._steady import LastGood
from heinzel.testing import scaled
from tests.unit.modules.org_calendar_selection_test import Bindings, ManyCalendars

pytestmark = pytest.mark.unit

BERLIN, TOKYO, LOS_ANGELES = ZoneInfo("Europe/Berlin"), ZoneInfo("Asia/Tokyo"), ZoneInfo("America/Los_Angeles")
HOUR, DAY = timedelta(hours=1), timedelta(days=1)


def event(name: str, start: datetime, lasts: timedelta, **fields: object) -> Event:
    return Event.model_validate({"id": name, "title": name, "start": start, "end": start + lasts, **fields})


def awkward(now: datetime) -> dict[str, list[Event]]:
    """What a separate read could give differently: at each border of a window, all day, long, in several copies."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    monday, tomorrow = today - timedelta(days=now.weekday()), today + DAY
    shared = {"ical_uid": "shared@example.com", "attendees": [Participant(email="me@example.com")]}
    borders = [monday, monday + 7 * DAY, now - HOUR, now, now + 2 * DAY, today + 2 * DAY]
    mine = [
        *(event(f"ends at {n}", border - HOUR, HOUR) for n, border in enumerate(borders)),
        *(event(f"starts at {n}", border, HOUR) for n, border in enumerate(borders)),
        *(event(f"across {n}", border - HOUR, 2 * HOUR) for n, border in enumerate(borders)),
        event("over midnight", tomorrow - HOUR, 3 * HOUR, response="accepted"),
        event("began long ago", monday - 3 * DAY, 12 * DAY),
        event("shared", now + 3 * HOUR, HOUR, response="pending", **shared),
        event("cancelled", now + HOUR, HOUR, status="cancelled"),
        event(
            "home",
            today,
            DAY,
            all_day=True,
            kind="working_location",
            working_location={"type": "office", "label": "Berlin"},
        ),
        event("rooms", now + 30 * HOUR, HOUR, location="Room Tokyo, Room Berlin", rooms=["Room Tokyo", "Room Berlin"]),
    ]
    team = [
        event("shared elsewhere", now + 3 * HOUR, HOUR, location="Room 1", **shared),
        *(
            event(f"all day {zone} {days}", (today + days * DAY).replace(tzinfo=zone), DAY, all_day=True)
            for zone in (BERLIN, UTC, TOKYO, LOS_ANGELES)
            for days in range(-8, 9)
        ),
    ]
    return {"mine": mine, "team": team}


class Strict:
    """A connector that gives what overlaps the window, as the contract says, and notes what it was asked."""

    def __init__(self, held: dict[str, list[Event]]) -> None:
        self.held = held
        self.lists = 0
        self.read: list[tuple[str, Window]] = []
        self.failing: set[str] = set()
        self.lock = threading.Lock()

    def calendars(self) -> list[CalendarSource]:
        with self.lock:
            self.lists += 1
        return [CalendarSource(id=name, title=name, primary=name == "mine") for name in self.held]

    def events_for(self, calendar: str, window: Window) -> Iterator[Event]:
        with self.lock:
            self.read.append((calendar, window))
        since, until = window.since.astimezone(UTC), window.until.astimezone(UTC)
        for number, one in enumerate(sorted(self.held[calendar], key=lambda each: each.start.astimezone(UTC))):
            if calendar in self.failing and number == 3:
                msg = "the line went dead"
                raise HeinzelError(msg)
            if one.start.astimezone(UTC) < until and one.end.astimezone(UTC) > since:
                yield one

    def events(self, window: Window) -> Iterator[Event]:
        return self.events_for("mine", window)

    def free_busy(self, people: str, window: Window) -> list[object]:
        return []


class Single(Strict):
    def calendars(self) -> list[CalendarSource]:
        with self.lock:
            self.lists += 1
        raise NotSupportedError("calendar", "calendars")  # noqa: EM101 - its two arguments are names


def of(calendar: Strict, now: datetime) -> CalendarRound:
    beside = countdown_window(now.astimezone(UTC))  # its clock is in UTC
    return CalendarRound(calendar, [week_window(now), beside, agenda_window(now)], reading)


def answers(calendar: object, now: datetime) -> list[object]:
    """The agenda, the week and the countdown's events, asked at the same time."""
    asks = [
        lambda: read_agenda(calendar, Bindings(), now),
        lambda: read_week(calendar, Bindings(), now, 0),
        lambda: read_events(calendar, Bindings(), None, "Europe/Berlin", LastGood(None)),
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        asked = [pool.submit(ask) for ask in asks]
        return [str(answer.exception(scaled(20)) or "") or answer.result() for answer in asked]


NOWS = [
    datetime(2026, 12, 7, 0, 10, tzinfo=BERLIN),  # the countdown begins before the week
    datetime(2026, 12, 9, 12, 0, tzinfo=BERLIN),
    datetime(2026, 12, 13, 23, 30, tzinfo=BERLIN),  # it ends after the week
    datetime(2027, 3, 28, 1, 30, tzinfo=BERLIN),  # half an hour before the clocks go forward
    datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN, fold=1),  # in the hour that comes twice
    datetime(2026, 12, 13, 20, 0, tzinfo=LOS_ANGELES),
    datetime(2026, 12, 7, 6, 0, tzinfo=TOKYO),
]


@pytest.mark.parametrize("now", NOWS, ids=str)
@pytest.mark.parametrize("kind", [Strict, Single])
# Names written out: the text of a set differs from one process to the next, and so would the names of the tests.
@pytest.mark.parametrize("failing", [set(), {"team"}, {"mine"}, {"mine", "team"}], ids=["none", "team", "mine", "both"])
def test_a_round_answers_as_separate_reads_and_asks_once(monkeypatch, now, kind, failing) -> None:
    monkeypatch.setattr(_attention_service, "clock", lambda: now.astimezone(UTC))
    held = awkward(now)
    apart, shared = kind(held), kind(held)
    apart.failing = shared.failing = failing
    separate = answers(apart, now)
    assert answers(of(shared, now), now) == separate
    names = ["mine"] if kind is Single else ["mine", "team"]
    assert (shared.lists, sorted(name for name, _ in shared.read)) == (1, names)
    assert (apart.lists, len(apart.read)) == (3, 3 * len(names))


def test_windows_that_do_not_touch_are_read_one_by_one() -> None:
    now = NOWS[1]
    near, later = Window(since=now, until=now + HOUR), Window(since=now + 3 * DAY, until=now + 4 * DAY)
    calendar = Strict(
        {"mine": [event("near", now, HOUR), event("far", now + DAY, HOUR), event("later", now + 3 * DAY, HOUR)]}
    )
    once = CalendarRound(calendar, [later, near], reading)
    for _ in range(2):
        assert [one.id for one in once.events_for("mine", near)] == ["near"]
        assert [one.id for one in once.events_for("mine", later)] == ["later"]
    assert calendar.read == [("mine", near), ("mine", later)]


def test_the_fewest_windows_cover_what_is_needed_and_nothing_between() -> None:
    now = NOWS[1]

    def window(since: int, until: int, zone: ZoneInfo = BERLIN) -> Window:
        return Window(since=(now + since * HOUR).astimezone(zone), until=(now + until * HOUR).astimezone(zone))

    assert joined([window(5, 9), window(1, 2, TOKYO), window(2, 3), window(6, 7)]) == [window(1, 3), window(5, 9)]
    assert joined([window(5, 9), window(1, 2, TOKYO)])[0].since.tzinfo is BERLIN
    assert joined([]) == []


def test_a_window_nobody_planned_is_read_on_its_own() -> None:
    """Midnight passed between the plan and the read: the new week is read, not the part of the old one."""
    now = NOWS[2]
    monday = now + HOUR
    calendar = Strict({"mine": [event("friday", monday + 4 * DAY, HOUR)]})
    once = CalendarRound(calendar, [week_window(now)], reading)
    assert [one.id for one in once.events_for("mine", week_window(monday))] == ["friday"]
    assert calendar.read == [("mine", week_window(monday))]


def test_only_the_one_that_reads_takes_a_turn() -> None:
    """Three answers over more calendars than turns: were those that wait to hold turns too, fewer would be read."""
    now = datetime(2026, 12, 7, 14, 5, tzinfo=BERLIN)
    calendar = ManyCalendars(2 * READERS, together=READERS)  # raises unless as many reads run at the same time
    once = CalendarRound(calendar, [week_window(now)], reading)
    with ThreadPoolExecutor(max_workers=3) as pool:
        weeks = [pool.submit(read_week, once, Bindings(), now, 0) for _ in range(3)]
    assert [week.result().warnings for week in weeks] == [[], [], []]
    assert sorted(name for name, _ in calendar.read) == sorted(str(n) for n in range(2 * READERS))
    assert calendar.most == READERS
    assert _agenda._READING._value == READERS


def test_a_list_that_fails_is_asked_once_and_told_to_all(monkeypatch) -> None:
    now = NOWS[1]
    monkeypatch.setattr(_attention_service, "clock", lambda: now)
    calendar = Strict({})

    def refused() -> list[CalendarSource]:
        calendar.lists += 1
        msg = "Your sign-in expired."
        raise HeinzelError(msg)

    monkeypatch.setattr(calendar, "calendars", refused)
    agenda, week, events = answers(of(calendar, now), now)
    assert (agenda.problem, week.problem, events) == ("Your sign-in expired.",) * 3
    assert (calendar.lists, calendar.read) == (1, [])


def test_whatever_else_the_connector_has_stays_its_own() -> None:
    class Known(Strict):
        def has_working_locations(self) -> bool:
            return False

    now = NOWS[1]
    assert read_week(of(Known({"mine": []}), now), Bindings(), now, 0).has_working_locations is False
    assert not hasattr(of(Strict({}), now), "web")
