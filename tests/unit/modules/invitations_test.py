"""New, changed and cancelled invitations: what waits, what pops up and what your day looks like then (ADR 0190)."""

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from heinzel.services.core._invitations import Card, Known, card, day_line, key, listed, remember
from heinzel.spec._calendar import Event
from heinzel.spec._contacts import Participant

pytestmark = pytest.mark.unit

TEN = datetime(2026, 12, 9, 10, 0, tzinfo=ZoneInfo("Europe/Berlin"))  # a Wednesday
HOURS = (9, 18)
ADA = Participant(email="ada@example.com", name="Ada Example")


def event(name: str, start: float, minutes: int = 30, answer: str | None = "pending", **fields: Any) -> Event:
    begins = TEN + timedelta(minutes=start)
    base = Event(
        id=name,
        title=name,
        start=begins,
        end=begins + timedelta(minutes=minutes),
        organizer=ADA,
        attendees=[Participant(email="me@example.com"), ADA],
        response=answer,  # type: ignore[arg-type]
    )
    return base.model_copy(update=fields)


def known(*events: Event, first: bool = False, now: datetime = TEN) -> dict[str, Known]:
    return remember(None if first else {}, events, now, "p")


def shown(
    events: list[Event], *, held: dict[str, Known] | None = None, now: datetime = TEN, **more: Any
) -> Card | None:
    given = {"provider": "p", "hours": HOURS} | more
    return card(known(*events) if held is None else held, events, now, **given)


def titles(found: Card | None) -> list[str | None]:
    return [] if found is None else [item.title for item in found.invitations]


def test_the_first_read_ever_makes_nothing_new_and_a_later_one_does() -> None:
    old = [event(f"old {n}", 60 * n) for n in range(1, 9)]
    held = known(*old, first=True)
    assert shown(old, held=held) is None, "no storm at the first start"
    assert len(listed(held, old, TEN, "p")) == 8, "and nothing is lost"
    found = [*old, event("Supplier review", 240)]
    held = remember(held, found, TEN, "p")
    assert titles(shown(found, held=held)) == ["Supplier review"]


@pytest.mark.parametrize(
    ("beside", "expected"),
    [
        ([], ("free", None)),
        ([event("Roadmap sync", 235, 30, "accepted")], ("overlaps", "Roadmap sync")),
        ([event("Roadmap sync", 210, 30, "accepted")], ("right_after", "Roadmap sync")),
        ([event("Roadmap sync", 270, 30, "accepted")], ("right_before", "Roadmap sync")),
        ([event("Roadmap sync", 200, 30, "accepted")], ("free", None)),
        ([event("Roadmap sync", 235, 30, "declined")], ("free", None)),
        ([event("Roadmap sync", 235, 30, "tentative")], ("free", None)),
        ([event("Secret", 235, 30, "accepted", private=True)], ("overlaps", None)),
    ],
)
def test_one_line_says_what_the_day_looks_like(beside: list[Event], expected: tuple[str, str | None]) -> None:
    asked = event("Supplier review", 240)
    line = day_line(asked, [asked, *beside], HOURS)
    assert (line.kind, line.title) == expected


@pytest.mark.parametrize("start", [8 * 60, 3 * 24 * 60], ids=["evening", "saturday"])
def test_outside_the_working_hours_is_said(start: int) -> None:
    assert day_line(event("Late one", start), [], HOURS).kind == "outside_hours"


def test_in_a_meeting_nothing_pops_up_and_what_starts_soon_comes_first_after_it() -> None:
    running = event("Roadmap sync", -10, 60, "accepted")
    later, soon = event("Later", 120), event("Soon", 65)
    events = [running, later, soon]
    held = known(later) | known(soon, now=TEN + timedelta(minutes=5))
    assert shown(events, held=held) is None
    assert shown(events, held=held, now=TEN + timedelta(minutes=45)) is None, "twenty minutes before it, still in one"
    assert titles(shown(events, held=held, now=TEN + timedelta(minutes=50))) == ["Soon"], "though Later waits longer"
    before = event("Next one", 4, 30, "accepted")
    assert shown([before, later]) is None, "a meeting starts within five minutes"


def test_what_starts_soon_leads_several_and_the_morning() -> None:
    mine = event("Roadmap sync", 180, 60, "accepted")
    events = [mine, event("overlaps", 190), event("later", 120), event("soon", 20)]
    assert titles(shown(events)) == ["soon", "overlaps", "later"]
    assert titles(shown(events, morning_done=False)) == ["soon", "overlaps", "later"]


@pytest.mark.parametrize("kind", ["focus_time", "out_of_office"])
@pytest.mark.parametrize("all_day", [False, True])
def test_focus_time_and_time_off_are_not_free(kind: str, all_day: bool) -> None:
    block = event("Mine", -30, 60, None, kind=kind, organized_by_user=True, attendees=[], all_day=all_day)
    asked = event("Supplier review", 120)
    assert shown([block, asked]) is None
    assert titles(shown([block, asked], now=TEN + timedelta(minutes=31))) == ["Supplier review"], "over"
    theirs = block.model_copy(update={"organized_by_user": False})
    assert shown([theirs, asked]) is not None, "a colleague's in a shared calendar"


def test_outside_the_working_hours_nothing_pops_up() -> None:
    late = TEN + timedelta(hours=9)
    asked = event("Soon", 9 * 60 + 20)
    assert shown([asked], now=late) is None


def test_dates_without_their_first_time_never_share_a_name() -> None:
    dates = [event(f"s{n}", 60 + n * 24 * 60, ical_uid="series") for n in range(2)]
    assert len({key(date, "p") for date in dates}) == 2


def test_a_countdown_always_wins() -> None:
    assert shown([event("Supplier review", 60)], counting=True) is None


def test_more_than_two_become_one_card_with_the_overlaps_first() -> None:
    mine = event("Roadmap sync", 180, 60, "accepted")
    found = shown([mine, event("a", 60), event("b", 120), event("c", 190)])
    assert found is not None
    assert (found.shows, found.overlaps, titles(found)) == ("several", 1, ["c", "a", "b"])
    pair = shown([event("a", 60), event("b", 120)])
    assert pair is not None
    assert (pair.shows, len(pair.invitations)) == ("one", 1)


def test_the_morning_reviews_today_and_tomorrow_once() -> None:
    events = [event("today", 60), event("tomorrow", 24 * 60), event("in three days", 5 * 24 * 60)]
    held = known(*events, first=True)
    review = shown(events, held=held, morning_done=False)
    assert review is not None
    assert (review.shows, titles(review)) == ("morning", ["today", "tomorrow"])
    assert shown(events, held=held) is None
    early = TEN.replace(hour=7)
    assert shown(events, held=held, morning_done=False, now=early) is None, "not before the working day"
    assert shown(events, held=held, morning_done=False, now=TEN + timedelta(days=3)) is None, "nor on a Saturday"


def test_far_ahead_never_pops_up_and_is_listed() -> None:
    far = event("Offsite", 8 * 24 * 60)
    held = known(far)
    assert shown([far], held=held) is None
    assert [item.title for item in listed(held, [far], TEN, "p")] == ["Offsite"]


def test_a_moved_meeting_that_asks_again_says_what_changed() -> None:
    held = known(event("Supplier review", 240, 30, "accepted", ical_uid="u"))
    moved = event("Supplier review", 300, 30, "pending", ical_uid="u")
    held = remember(held, [moved], TEN, "p")
    found = shown([moved], held=held)
    assert found is not None
    item = found.invitations[0]
    assert (item.kind, item.start - (item.was or 0)) == ("changed", 3600)
    quiet = known(event("Supplier review", 240, 30, "accepted", ical_uid="u"))
    still = event("Supplier review", 300, 30, "accepted", ical_uid="u")
    assert shown([still], held=remember(quiet, [still], TEN, "p")) is None, "moved, and nobody asks: nothing"


def test_a_cancelled_meeting_is_said_once_and_an_unread_calendar_cancels_nothing() -> None:
    accepted = event("Supplier review", 240, 30, "accepted")
    held = known(accepted)
    assert remember(held, [], TEN, "p") == held, "missing is not cancelled"
    gone = accepted.model_copy(update={"status": "cancelled"})
    after = remember(held, [gone], TEN, "p")
    found = shown([gone], held=after)
    assert found is not None
    assert (found.invitations[0].kind, found.invitations[0].day.kind) == ("cancelled", "free")
    name = key(gone, "p")
    said = {**after, name: after[name].model_copy(update={"standing": "folded"})}
    assert shown([gone], held=remember(said, [gone], TEN, "p")) is None
    asked = event("Never answered", 240).model_copy(update={"status": "cancelled"})
    assert remember(known(event("Never answered", 240)), [asked], TEN, "p") == {}


def test_a_folded_one_stays_away_until_it_moves() -> None:
    asked = event("Supplier review", 240, ical_uid="u")
    name = key(asked, "p")
    held = {name: known(asked)[name].model_copy(update={"standing": "folded"})}
    assert shown([asked], held=remember(held, [asked], TEN, "p")) is None
    moved = event("Supplier review", 300, ical_uid="u")
    assert titles(shown([moved], held=remember(held, [moved], TEN, "p"))) == ["Supplier review"]


def test_a_series_is_one_entry_and_a_private_one_has_no_title() -> None:
    dates = [
        event(f"s{n}", 60 + n * 24 * 60, ical_uid="series", original_start=TEN + timedelta(days=n)) for n in range(4)
    ]
    found = listed(known(*dates), dates, TEN, "p")
    assert [(item.repeats, item.title) for item in found] == [(True, "s0")]
    assert [entry.kind for entry in known(*dates).values()] == ["new"] * 4
    secret = event("Secret", 60, private=True, location="Room Linde")
    hidden = listed(known(secret), [secret], TEN, "p")[0]
    assert (hidden.title, hidden.where, hidden.who) == (None, None, "Ada Example")


def test_an_answer_ends_it() -> None:
    asked = event("Supplier review", 240)
    held = known(asked)
    for answer in ("accepted", "tentative", "declined"):
        answered = asked.model_copy(update={"response": answer})
        after = remember(held, [answered], TEN, "p")
        assert after[key(asked, "p")].standing == "done"
        assert shown([answered], held=after) is None
        assert listed(after, [answered], TEN, "p") == []


@pytest.mark.parametrize(("kind", "line"), [("focus_time", "focus"), ("out_of_office", "away")])
def test_the_day_line_never_calls_focus_time_or_time_off_free(kind: str, line: str) -> None:
    asked = event("Supplier review", 240)
    block = event("Mine", 220, 120, None, kind=kind, organized_by_user=True, attendees=[])
    found = day_line(asked, [asked, block], HOURS)
    assert (found.kind, found.start) == (line, int(block.start.timestamp()))
    meeting = event("Roadmap sync", 235, 30, "accepted")
    assert day_line(asked, [asked, block, meeting], HOURS).kind == "overlaps", "a meeting with others weighs more"
    earlier = event("Mine", 100, 120, None, kind=kind, organized_by_user=True, attendees=[])
    assert day_line(asked, [asked, earlier], HOURS).kind == "free"
