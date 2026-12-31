"""What happens to the meeting display over time: answers, changes in the calendar, a second device, a sleeping Mac.

Each sequence drives the served routes with a settable clock and records every step hz would push to an iPhone, asked
as often as the background service asks. The unit tables say what one instant shows; this says nothing gets lost
between two.
"""

import contextlib
import json
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

from heinzel import Config, Event, HeinzelError, Notifications
from heinzel.kernel import CapabilityView
from heinzel.modules import org
from heinzel.modules.org import _agenda, _meetings_cache, _steady
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_service import push_due, serve_read
from heinzel.modules.org._steady import LastGood
from heinzel.modules.system.notify._action_port import DeviceActionPort
from heinzel.services.core._attention import CalendarEvents, CountdownAlert
from heinzel.spec._calendar import Invitee
from heinzel.spec._contacts import Participant
from heinzel.testing import scaled
from tests.integration.web_attention_test import BOUNDARY, TOKEN, World, _drafted, _meeting

pytestmark = pytest.mark.integration


class Phone(Notifications):
    """Takes each step once, like the push ledger: by object, step and time."""

    def __init__(self) -> None:
        self.rung: dict[tuple[str, int, int], str] = {}

    def countdown_push_ready(self) -> bool:
        return True

    def push_countdown(self, alert: CountdownAlert) -> int:
        self.rung.setdefault((alert.object, alert.offset, alert.due), f"{alert.offset} {alert.body}")
        return 1


@pytest.fixture
def day(make_kernel, monkeypatch) -> World:
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    found = World(make_kernel, monkeypatch, writes=True)
    found.register()
    return found


def at(minutes: float) -> datetime:
    return BOUNDARY + timedelta(minutes=minutes)


def runs(world: World, start: float, end: float, steps: dict[float, Callable[[], object]] | None = None) -> list[str]:
    """What the iPhone is told from minute `start` to `end`, asked every 20 seconds; `steps` happen at their minute."""
    phone, waiting = Phone(), dict(steps or {})
    for second in range(int(start * 60), int(end * 60) + 1, 20):
        world.now = BOUNDARY + timedelta(seconds=second)
        for minute in sorted(minute for minute in waiting if minute * 60 <= second):
            waiting.pop(minute)()
        source = CalendarEvents(provider="fixturecalendar", events=world.events, at=world.now)
        push_due(lambda found=source: found, phone, Writes(mail=True, calendar=True))
    return list(phone.rung.values())


def act(world: World, name: str, **fields: object) -> Callable[[], object]:
    return lambda: world.act(world.read(), name, **fields)


def calendar(world: World, **answers: str | None) -> Callable[[], None]:
    """The calendar changes: a new answer by event name, `cancelled`, or None for gone."""

    def change() -> None:
        changed = []
        for event in world.events:
            answer = answers.get(event.id, "same")
            if answer == "cancelled":
                changed.append(event.model_copy(update={"status": "cancelled"}))
            elif answer is not None:
                changed.append(event if answer == "same" else event.model_copy(update={"response": answer}))
        world.events = changed

    return change


def moves(world: World, name: str, minutes: int) -> Callable[[], None]:
    def change() -> None:
        by = timedelta(minutes=minutes)
        world.events = [
            e.model_copy(update={"start": e.start + by, "end": e.end + by}) if e.id == name else e for e in world.events
        ]

    return change


FULL = ["5 minutes.", "Time to get up", "They are waiting.", "now.", "late"]


def said(found: list[str], about: str = "") -> list[str]:
    return [line for line in found if about in line]


@pytest.mark.parametrize("gap", [1, 4, 10, 15])
def test_the_end_before_a_gap_is_always_pushed(day: World, gap: int) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", gap, 60)]
    found = runs(day, -10, gap + 3)
    word = "minute" if gap == 1 else "minutes"
    assert said(found, "Time is up") == [f"0 Time is up. next in {gap} {word}."]
    assert said(found, "now.") == ["0 next now."], "and the next start as always"
    assert not [line for line in found[: found.index("0 next now.")] if "late" in line]


def test_the_end_before_my_own_block_is_pushed_and_the_block_is_silent(day: World) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("Lunch", 10, 60, others=False)]
    found = runs(day, -10, 15)
    assert len(said(found, "Time is up")) == 1
    assert not said(found, "Lunch in 5")
    assert not said(found, "waiting")


def test_muted_or_left_the_end_before_a_gap_is_not_pushed(day: World) -> None:
    for name, fields in (("mute", {"on": True}), ("ended", {}), ("onmyway", {})):
        day.events = [_meeting(f"current {name}", -60, 0), _meeting(f"next {name}", 10, 60)]
        assert not said(runs(day, -4, 3, {-4: act(day, name, **fields)}), "Time is up"), name


@pytest.mark.parametrize("later", ["declined", "tentative"])
def test_a_later_answer_in_the_calendar_beats_the_one_given_here(day: World, later: str) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-9)
    assert day.act(day.read(), "accept").json()["answered"] is True
    assert day.read()["level"] == "full", "at once, though the calendar still says nothing"
    calendar(day, next="accepted")()
    assert day.read()["level"] == "full"
    day.now = at(-8.9)
    calendar(day, next=later)()
    after = day.read()
    assert (None if after is None else after["level"]) == (None if later == "declined" else "soft")
    assert said(runs(day, -8, 3), "waiting") == []


def test_an_answer_in_the_details_beats_the_one_in_the_pop_up_while_the_calendar_lags(day: World) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-9)
    day.act(day.read(), "accept")
    body = {"event": "next", "response": "declined", "confirmed": True}
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 200
    assert day.read() is None, "declined: nothing, though the calendar still says pending"
    assert runs(day, -8.9, -7.2) == []
    calendar(day, next="declined")()
    assert runs(day, -7, 3) == []


def test_declining_in_the_details_needs_the_preview_confirmed(day: World) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    day.events = [_meeting("next", 60, 90).model_copy(update={"response": "pending"})]
    body: dict[str, object] = {"event": "next", "response": "declined"}
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code >= 400
    assert day.declined == []
    body["confirmed"] = True
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 200
    assert day.declined == ["next"]


def test_an_answer_in_the_details_wakes_the_phones(day: World, monkeypatch: pytest.MonkeyPatch) -> None:
    woken: list[int] = []
    monkeypatch.setattr(DeviceActionPort, "refresh_countdown", lambda self: woken.append(1))
    monkeypatch.setattr(org, "in_background", lambda work: work())
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    session = {"Authorization": f"Bearer {TOKEN}"}
    body = {"event": "next", "response": "accepted"}
    assert day.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 200
    assert woken == [1]


@pytest.mark.parametrize("refreshed", [False, True], ids=["old revision", "read again meanwhile"])
def test_two_devices_answer_one_invitation_once(day: World, monkeypatch: pytest.MonkeyPatch, refreshed: bool) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    item = day.read()
    entered, leave = threading.Event(), threading.Event()
    real = day.client.app  # the second request runs while the first waits for the calendar
    assert real is not None
    kernel_call = org.serve_act

    def slow(source, body, writes, deliver, *rest):
        def waits(draft):
            entered.set()
            assert leave.wait(scaled(10))
            return deliver(draft)

        return kernel_call(source, body, writes, waits if '"accept"' in body else deliver, *rest)

    monkeypatch.setattr(org, "serve_act", slow)
    answers: list[int] = []
    first = threading.Thread(target=lambda: answers.append(day.act(item, "accept").status_code))
    first.start()
    assert entered.wait(scaled(10))
    second = day.act(day.read() if refreshed else item, "tentative")
    leave.set()
    first.join(scaled(10))
    assert (answers, second.status_code, day.declined) == ([200], 409, ["next"]), "one write to the calendar"


@pytest.mark.parametrize("change", ["cancelled", "declined", "moved"])
def test_on_my_way_to_a_meeting_that_goes_away_never_silences_the_next_one(day: World, change: str) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("first", 0, 20), _meeting("second", 10, 60)]
    gone = moves(day, "first", 120) if change == "moved" else calendar(day, first=change)
    found = runs(day, -9, 13, {-8: act(day, "onmyway"), -6: gone})
    assert [line.split(" ", 1)[1] for line in found] == [
        "second in 5 minutes.",
        "2 minutes. Time to get up for second.",
        "One minute to second. They are waiting.",
        "second now.",
        "2 min late for second.",
    ], "the running meeting stays left; the second one is counted down to in full"


@pytest.mark.parametrize("name", ["onmyway", "ended", "join"])
def test_left_for_a_meeting_that_is_cancelled_with_nothing_after_stays_left(day: World, name: str) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", 0, 60)]
    assert runs(day, -9, 5, {-8: act(day, name), -6: calendar(day, next="cancelled")}) == []


def test_a_small_move_keeps_the_way(day: World) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", 0, 60)]
    assert runs(day, -9, 8, {-8: act(day, "onmyway"), -6: moves(day, "next", 5)}) == []
    assert day.read()["mode"] == "going"


def test_ended_with_nothing_after_and_then_a_meeting_is_put_there(day: World) -> None:
    day.events = [_meeting("current", -60, 0)]

    def invite() -> None:
        day.events = [*day.events, _meeting("next", 5, 60)]

    found = runs(day, -9, 8, {-8: act(day, "ended"), -6: invite})
    assert len(found) == 5, "it is counted down to in full"
    assert not said(found, "Time is up")


def _maybe(name: str, start: int, end: int):
    return _meeting(name, start, end).model_copy(update={"response": "tentative"})


def test_a_maybe_never_shortens_or_softens_the_end_of_an_accepted_meeting(day: World) -> None:
    day.events = [_meeting("current", -40, 20), _maybe("perhaps", 0, 30)]
    assert said(runs(day, -10, 23), "Time is up") == ["0 Time is up."]
    day.now = at(20)
    assert (day.read()["target"], day.read()["level"]) == (int(at(20).timestamp()), "full")


def test_a_maybe_never_hides_an_accepted_meeting_beside_it(day: World) -> None:
    day.events = [_maybe("perhaps", 0, 30), _meeting("agreed", 3, 60)]
    found = runs(day, -10, 6)
    assert [line for line in found if "You said maybe" not in line] == [
        "-5 agreed in 5 minutes.",
        "-2 2 minutes. Time to get up for agreed.",
        "-1 One minute to agreed. They are waiting.",
        "0 agreed now.",
        "2 2 min late for agreed.",
    ]


def test_a_maybe_i_go_to_has_an_end_again(day: World) -> None:
    day.events = [_maybe("perhaps", 0, 30)]
    found = runs(day, -5, 32, {-4: act(day, "join")})
    assert said(found, "Time is up") == ["0 Time is up."]


def test_two_declines_in_a_row_with_a_calendar_that_lags(day: World) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("first", 0, 30), _meeting("second", 5, 60)]
    day.now = at(-6)
    for name in ("first", "second"):
        item = day.read()
        assert item["next"]["title"] == name
        draft = _drafted(day, item, "decline")
        assert day.act(item, "approve", draft=draft["id"]).json()["declined"] is True
        day.declined.clear()
    assert day.read()["next"] is None


def test_after_sleep_no_old_step_is_said(day: World) -> None:
    day.events = [_meeting("morning", -180, -120), _meeting("current", -60, 0), _meeting("next", 0, 60)]
    found = runs(day, 1, 3)
    assert found == ["2 2 min late for next."], "awake again: what is true now, nothing from before"


def test_an_app_from_before_the_gap_is_never_told_somebody_is_late(day: World) -> None:
    """It reads `mode` alone: with a gap it sees a meeting that ends, then the countdown to the next start."""
    day.events = [_meeting("current", -60, 0), _meeting("next", 15, 60)]
    for minute in range(-10, 15):
        day.now = at(minute)
        item = day.read()
        assert item["mode"] == ("meet-none" if minute < 0 else "free"), minute
        assert item["target"] >= day.now.timestamp()
    day.events = [_meeting("current b", -60, 0), _meeting("next b", 0, 60)]
    day.now = at(-4)
    assert day.read()["mode"] == "meet-follow", "back to back stays as it was"


def three(world: World) -> None:
    world.events = [_meeting("current", -60, 0), _meeting("first", 0, 20), _meeting("second", 10, 60)]


def drops(world: World, name: str) -> tuple[Callable[[], None], Callable[[], None]]:
    """One read misses a meeting, and the next one has it again."""
    whole = list(world.events)

    def gone() -> None:
        world.events = [event for event in whole if event.id != name]

    def back() -> None:
        world.events = whole

    return gone, back


@pytest.mark.parametrize("name", ["onmyway", "join"])
def test_one_read_without_the_next_meeting_never_takes_back_what_was_said(day: World, name: str) -> None:
    three(day)
    gone, back = drops(day, "first")
    found = runs(day, -9, 4, {-8: act(day, name), -7: gone, -6.9: day.read, -6.6: back})
    assert not [line for line in found if "first" in line or "waiting" in line or "late" in line]


def test_a_failing_calendar_keeps_its_last_events(make_kernel, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two calendars; the one with the next meeting fails for a while after On my way."""
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    world.register()
    three(world)
    world.held = {"first": "team"}
    world.now = at(-8)
    world.done(world.read(), "onmyway")
    world.failing = {"team"}
    world.now = at(-6)
    kept = world.read()
    assert (kept["mode"], kept["next"]["title"]) == ("going", "first"), "the promise and its meeting stay"
    world.failing = set()
    world.now = at(-5)
    assert world.read()["mode"] == "going"


def test_the_cards_write_nothing_from_events_read_a_while_ago(day: World, monkeypatch: pytest.MonkeyPatch) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    monkeypatch.setattr(org, "local_now", lambda _: day.now)
    day.events = [_meeting("current", -60, 0), _meeting("second", 10, 60)]
    day.now = at(-9)
    assert day.client.get("/api/org/meetings", headers=session).status_code == 200  # kept from here on
    three(day)
    assert day.done(day.read(), "onmyway")["next"]["title"] == "first"
    assert day.client.get("/api/org/meetings", headers=session).status_code == 200
    assert day.read()["mode"] == "going"
    assert runs(day, -8, 4) == []


def decline(world: World) -> Callable[[], object]:
    def do() -> object:
        item = world.read()
        draft = _drafted(world, item, "decline")
        answer = world.act(item, "approve", draft=draft["id"])
        assert answer.json()["declined"] is True
        return answer

    return do


@pytest.mark.parametrize("inside", [True, False], ids=["in a meeting", "free"])
@pytest.mark.parametrize("seen", [True, False], ids=["confirmed in between", "changed between two reads"])
def test_declined_here_and_accepted_again_in_the_calendar_is_announced(day: World, inside: bool, seen: bool) -> None:
    day.events = [*([_meeting("current", -60, 0)] if inside else []), _meeting("next", 3, 60)]
    day.now = at(-6.5)
    decline(day)()
    if seen:
        day.now = at(-6.2)
        calendar(day, next="declined")()
        day.read()
        day.now = at(-5.9)
        assert (day.read() or {}).get("next") is None
    calendar(day, next="accepted")()
    found = runs(day, -5.5 if seen else -4.4, 6)
    assert said(found, "waiting"), found
    assert said(found, "now.")


def test_accepted_here_and_back_to_maybe_in_the_calendar_is_maybe(day: World) -> None:
    day.events = [_maybe("next", 0, 60)]
    day.now = at(-9)
    assert day.act(day.read(), "accept").json()["answered"] is True
    calendar(day, next="accepted")()
    day.now = at(-8.5)
    assert day.read()["level"] == "full"
    calendar(day, next="tentative")()
    day.now = at(-8)
    assert day.read()["level"] == "soft"


def answer_in_details(world: World, name: str, response: str):
    session = {"Authorization": f"Bearer {TOKEN}"}
    body = {"event": name, "response": response, "confirmed": True}
    return world.client.post("/api/org/calendar-answer", headers=session, json=body)


def test_declined_in_the_pop_up_and_accepted_in_the_details_is_announced(day: World) -> None:
    day.events = [_meeting("next", 0, 60)]
    day.now = at(-9)
    decline(day)()
    assert answer_in_details(day, "next", "accepted").status_code == 200
    assert day.read()["done"] is None
    assert said(runs(day, -8.8, 1), "waiting")


def test_an_answer_that_went_out_is_a_success_whatever_happens_after(
    day: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    woken: list[int] = []
    monkeypatch.setattr(DeviceActionPort, "refresh_countdown", lambda self: woken.append(1))
    monkeypatch.setattr(org, "in_background", lambda work: work())
    day.events = [_meeting("next", 30, 60).model_copy(update={"response": "pending"})]
    day.unreadable = True
    assert answer_in_details(day, "next", "accepted").status_code == 200
    assert (day.declined, woken) == (["next"], [1])
    assert answer_in_details(day, "next", "accepted").status_code == 200
    assert day.declined == ["next", "next"], "written again while nobody can read whether it stands"
    day.unreadable = False
    calendar(day, next="accepted")()
    assert answer_in_details(day, "next", "accepted").status_code == 200
    assert day.declined == ["next", "next"], "the same answer again writes nothing once the calendar says it"
    assert answer_in_details(day, "next", "tentative").status_code == 200
    assert day.declined == ["next", "next", "next"], "another answer does"


@pytest.mark.parametrize("second", ["tentative", "decline", "details"])
def test_every_way_to_answer_goes_through_the_same_claim(
    day: World, monkeypatch: pytest.MonkeyPatch, second: str
) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    item = day.read()
    draft = _drafted(day, item, "decline")
    entered, leave = threading.Event(), threading.Event()
    day.slow = (entered, leave)
    answers: list[int] = []
    first = threading.Thread(target=lambda: answers.append(answer_in_details(day, "next", "accepted").status_code))
    first.start()
    assert entered.wait(scaled(10))
    day.slow = None
    if second == "tentative":
        status = day.act(day.read(), "tentative").status_code
    elif second == "decline":
        status = day.act(item, "approve", draft=draft["id"]).status_code
    else:
        status = answer_in_details(day, "next", "tentative").status_code
    leave.set()
    first.join(scaled(10))
    assert answers == [200]
    assert status >= 400
    assert day.declined == ["next"], "one write to the calendar"


def test_the_other_of_two_joined_stays_joined_when_the_first_is_cancelled(day: World) -> None:
    day.events = pair()
    day.now = at(-6)
    day.done(day.read(), "join", other=True)
    calendar(day, one="cancelled")()
    assert runs(day, -5, 4) == []


class _OldDone(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["joined", "declined", "ended", "missed"]
    at: int


class _OldState(BaseModel):
    """`State` of 0.9.99rc27, as released: it refuses what it does not know."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    rev: int = 0
    mode: Literal["free", "going"] | None = None
    target: int | None = None
    muted: bool = False
    skip: bool = False
    told: bool = False
    done: _OldDone | None = None


class _OldDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    act: Literal["late", "decline", "extend", "onmyway"]
    minutes: int | None = None
    rev: int
    effect: Literal["message", "decline"]
    event: str
    address: str | None = None
    to: str = "organiser"
    subject: str = ""
    text: str


class _OldRecord(BaseModel):
    state: _OldState
    seen: str
    touched: datetime
    draft: _OldDraft | None = None
    anchor: str = ""
    start: int = 0


def test_an_older_hz_reads_what_this_one_wrote_and_this_one_reads_it_back(day: World, settings) -> None:
    folder = settings.state_dir / "calendar-reminders"
    old = TypeAdapter(dict[str, _OldRecord])
    three(day)
    day.now = at(-9)
    steps: list[Callable[[], object]] = [
        act(day, "mute", on=True),
        lambda: _drafted(day, day.read(), "late", minutes=5),
        act(day, "onmyway"),
        lambda: _drafted(day, day.read(), "tell"),
        act(day, "back"),
        lambda: _drafted(day, day.read(), "decline"),
        act(day, "extend", minutes=5),
        act(day, "ended"),
        act(day, "join"),
    ]
    for step in steps:
        step()
        old.validate_json((folder / "attention.json").read_bytes())
    day.events = [_meeting("asked", 60, 90).model_copy(update={"response": "pending"})]
    day.now = at(52)
    assert day.act(day.read(), "accept").json()["answered"] is True
    read = old.validate_json((folder / "attention.json").read_bytes())
    # The older one goes on alone and raises a revision: its word counts, the newer facts of that object are dropped.
    name = day.read()["id"]
    changed = read[name].model_copy(update={"state": read[name].state.model_copy(update={"rev": 90, "muted": True})})
    (folder / "attention.json").write_bytes(old.dump_json({**read, name: changed}))
    back = day.read()
    assert (back["rev"], back["muted"]) == (90, True)


def test_facts_of_a_newer_hz_never_stop_the_countdown(day: World, settings) -> None:
    day.events = [_meeting("next", 0, 60)]
    day.done(day.read(), "mute", on=True)
    more = settings.state_dir / "calendar-reminders/attention-more.json"
    more.write_text('{"records": 7, "answers": "?"}', encoding="utf-8")
    assert day.read()["muted"] is True


ADR = Path(__file__).parents[2] / "docs/adr/0181-a-paired-devices-action-key-signs-background-actions.md"


def _worth() -> dict[tuple[str, str], list[str]]:
    """The table of the ADR: by click and by what the calendar does after it."""
    lines = [line for line in ADR.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    begin = next(number for number, line in enumerate(lines) if line.startswith("| Click |"))
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[begin:]]
    heads = [head.removeprefix("Calendar ") for head in rows[0][1:]]
    return {(row[0], head): cell.split() for row in rows[2:] for head, cell in zip(heads, row[1:], strict=True)}


WORTH = _worth()
CLICKED = -9


def _click(world: World, name: str, *, unread: bool = False) -> None:
    """`unread`: the meeting's calendar can't be read at the click, and no Decline goes out by what it said before."""
    world.refuse = "the calendar said no" if name.startswith("Decline, ") else None
    refused = world.refuse is not None or unread
    if name.startswith("Decline"):
        item = world.read()
        draft = _drafted(world, item, "decline")
        assert world.act(item, "approve", draft=draft["id"]).status_code == (502 if refused else 200)
        world.refuse = None
        return
    act_name = {"Accept": "accept", "Maybe": "tentative"}.get(name.split(" and ", maxsplit=1)[0])
    act_name = act_name or ("join" if name.startswith("Join") else "onmyway")
    accepting = {"accept": True} if name.endswith("and accept") else {}
    assert world.act(world.read(), act_name, **accepting).status_code == 200


def _restart(world: World) -> None:
    """What hz forgets when it starts again: everything it did not write down."""
    last = world.kernel.resolve(LastGood)
    last._held, last._written = None, {}


def _calendar_after(world: World, name: str, reads: str) -> Callable[[], CalendarEvents]:
    """How the calendar is read after the click `name`."""
    answer = {"Maybe": "tentative", "Decline": "declined"}.get(name, "accepted")
    other = "tentative" if name.startswith("Decline") else "declined"
    if reads.startswith("says it"):
        calendar(world, next=answer)()
    elif reads in {"says something else", "read before the click"}:
        calendar(world, next=other)()
    elif reads.startswith("moved"):
        moves(world, "next", 20)()
    world.failing = _failing(reads)
    if reads.endswith("restarted"):
        _restart(world)
    early = reads == "read before the click"

    def read() -> CalendarEvents:
        found = world.kernel.call(org.attention_events)
        return found.model_copy(update={"at": at(CLICKED - 0.1)}) if early else found

    return read


def _failing(reads: str) -> set[str]:
    return {"work"} if "another one fails" in reads else {"team"} if "fails" in reads else set()


def _shown_now(source: Callable[[], CalendarEvents], writes: Writes) -> str:
    try:
        item = serve_read(source, writes).object
    except HeinzelError:
        return "own"
    if item is None or item.done is not None or item.mode != "free" or item.level == "silent":
        return "quiet"
    return "loud" if item.level == "full" else "soft"


def _rung(source: Callable[[], CalendarEvents], world: World, writes: Writes, start: float, end: float) -> str:
    phone, unsure = Phone(), False
    for second in range(int(start * 60), int(end * 60) + 1, 20):
        world.now = BOUNDARY + timedelta(seconds=second)
        try:
            push_due(source, phone, writes)
        except HeinzelError:
            unsure = True
    said = [line for line in phone.rung.values() if line.startswith("0 ")]
    if unsure:
        return "own"
    return "soft" if any("maybe" in line for line in said) else "loud" if said else "quiet"


@pytest.mark.parametrize(("click", "reads"), WORTH, ids=lambda text: text.replace(" ", "-"))
def test_what_a_click_is_worth_against_the_calendar(
    make_kernel, monkeypatch: pytest.MonkeyPatch, click: str, reads: str
) -> None:
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    world.register()
    before = "pending" if click in {"Accept", "Maybe"} or click.endswith("and accept") else "accepted"
    world.events = [_meeting("earlier", -50, -30), _meeting("next", 0, 20).model_copy(update={"response": before})]
    world.held = {"next": "team"}
    if "over 1 h" in reads:  # read once more than an hour before, and failing since
        world.now = at(-75)
        world.read()
        world.failing = _failing(reads)
    world.now = at(CLICKED)
    _click(world, click, unread="team" in world.failing)
    source, writes = _calendar_after(world, click, reads), Writes(mail=True, calendar=True)
    start = 20 if reads.startswith("moved") else 0
    found = []
    for minute in (-8, -4):
        world.now = at(minute)
        found.append(_shown_now(source, writes))
    found += [
        _rung(source, world, writes, start - 3, start + 1),
        _rung(source, world, writes, start + 14, start + 21),
    ]
    assert found == WORTH[click, reads]


def test_the_table_of_clicks_is_whole() -> None:
    assert len(WORTH) == 88
    assert {len(cell) for cell in WORTH.values()} == {4}


def decline_twice(day: World) -> list[int]:
    day.refuse = "the calendar said no"
    item = day.read()
    draft = _drafted(day, item, "decline")
    first = day.act(item, "approve", draft=draft["id"])
    day.refuse = None
    again = day.act(first.json()["object"], "approve", draft=draft["id"])
    item = day.read()
    second = day.act(item, "approve", draft=_drafted(day, item, "decline")["id"])
    return [first.status_code, again.status_code, second.status_code]


def test_a_decline_the_calendar_refused_is_shown_again_before_it_goes_out(day: World) -> None:
    """Nobody knows whether the calendar took it: the same button sends nothing more, a new preview does."""
    day.events = [_meeting("next", 0, 60)]
    day.now = at(-9)
    assert decline_twice(day) == [502, 409, 200]
    assert day.declined == ["next"]


def test_a_refused_answer_leaves_the_one_before_it(day: World) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-9)
    assert day.act(day.read(), "accept").json()["answered"] is True
    day.refuse = "the calendar said no"
    assert answer_in_details(day, "next", "declined").status_code >= 400
    assert day.read()["level"] == "full"


def test_accepted_again_after_a_decline_in_the_calendar_is_written(day: World) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-9)
    assert answer_in_details(day, "next", "accepted").status_code == 200
    calendar(day, next="declined")()
    day.now = at(-8.8)
    assert answer_in_details(day, "next", "accepted").status_code == 200
    assert day.declined == ["next", "next"]


@pytest.mark.parametrize("raw", [False, True], ids=["refuses", "breaks"])
def test_the_end_and_the_next_start_are_pushed_while_the_calendar_fails(
    make_kernel, monkeypatch: pytest.MonkeyPatch, raw: bool
) -> None:
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    world.register()
    world.events = [_meeting("current", -60, 0), _meeting("next", 10, 60)]
    world.held = {"next": "team"}
    world.now = at(-40)
    world.read()
    world.failing, world.unreadable = {"work", "team"}, raw
    phone = Phone()

    def source() -> CalendarEvents:
        return world.kernel.call(org.attention_events)

    for second in range(-40 * 60, 13 * 60, 20):
        world.now = BOUNDARY + timedelta(seconds=second)
        push_due(source, phone, Writes(mail=True, calendar=True))
    rung = list(phone.rung.values())
    assert [line.partition(" (as of ")[0] for line in rung if line.startswith("0 ")] == [
        "0 Time is up. next in 10 minutes.",
        "0 next now.",
    ]


@pytest.fixture
def two(make_kernel, monkeypatch: pytest.MonkeyPatch) -> World:
    """A person's own calendar `work` and a shared one, `team`."""
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
    world.register()
    return world


def _rings(world: World, start: float, end: float) -> list[str]:
    phone = Phone()
    for second in range(int(start * 60), int(end * 60) + 1, 20):
        world.now = BOUNDARY + timedelta(seconds=second)
        push_due(lambda: world.kernel.call(org.attention_events), phone, Writes(mail=True, calendar=True))
    return list(phone.rung.values())


@pytest.mark.parametrize("restarted", [False, True])
def test_a_calendar_failing_for_hours_still_says_every_start_and_end(two: World, restarted: bool) -> None:
    two.events = [_meeting("first", 0, 30), _meeting("later", 40, 60)]
    two.held = {"first": "team", "later": "team"}
    two.now = at(-130)
    two.read()
    two.failing = {"team"}
    if restarted:
        _restart(two)
    found = _rings(two, -100, 45)
    assert (len(said(found, "now.")), len(said(found, "Time is up"))) == (2, 1), found
    two.now = at(-60)
    body = two.client.get("/api/_web/attention", headers=two.widget).json()
    assert (body["object"], body["unread"]) == (None, {"since": int(at(-130).timestamp()), "every": False})


def test_a_meeting_beside_it_never_takes_the_steps_of_one_in_a_failing_calendar(two: World) -> None:
    two.events = [_meeting("next", 0, 30), _meeting("later", 8, 60)]
    two.held = {"next": "team"}
    two.now = at(-20)
    two.read()
    two.failing = {"team"}
    _restart(two)
    found = _rings(two, -15, 1)
    assert len(said(found, "now.")) == 1
    assert said(found, "next in 5 minutes")


def test_a_copy_in_a_failing_calendar_never_hides_what_my_own_calendar_says(two: World) -> None:
    mine = _meeting("next", 0, 60).model_copy(update={"ical_uid": "uid-1"})
    copied = mine.model_copy(update={"id": "copy", "response": None, "organized_by_user": False})
    two.events, two.held = [mine, copied], {"copy": "team"}
    two.now = at(-30)
    two.read()
    assert answer_in_details(two, "next", "declined").status_code == 200
    calendar(two, next="declined")()
    two.now = at(-25)
    assert two.read() is None
    calendar(two, next="accepted")()
    two.failing = {"team"}
    assert said(_rings(two, -12, 1), "now.") == ["0 next now."]


@pytest.mark.parametrize("before", ["accepted", "tentative"])
def test_answered_hours_ahead_and_changed_later_in_the_calendar(day: World, before: str) -> None:
    day.events = [_meeting("next", 0, 60).model_copy(update={"response": "pending"})]
    day.now = at(-60 * 30)
    assert answer_in_details(day, "next", before).status_code == 200
    calendar(day, next="declined")()
    assert runs(day, -12, 3) == []
    assert day.declined == ["next"]


def test_without_a_single_good_read_there_is_no_answer(two: World) -> None:
    two.unreadable = True
    assert two.client.get("/api/_web/attention", headers=two.widget).status_code == 503


def _kept_file(settings) -> Path:
    return settings.state_dir / "calendar-reminders/attention-calendars.json"


def _read_and_kept(world: World, *events: Event) -> None:
    world.events = list(events) or [_meeting("next", 0, 60)]
    world.held = {event.id: "team" for event in world.events}
    world.now = at(-30)
    world.read()


def test_of_the_calendars_only_what_the_countdown_needs_is_kept_for_the_owner(two: World, settings) -> None:
    guests = [Invitee(name="Ada Guest", email="ada@example.com"), Invitee(email="me@example.com")]
    asking = {"response": "pending", "organizer": Participant(name="Ben Asks", email="ben@example.com")}
    more = {"description": "secret notes", "ical_uid": "uid-1", "attendees": guests}
    settled = _meeting("next", 0, 60).model_copy(update=more)
    _read_and_kept(two, settled, _meeting("asked", 5, 60).model_copy(update={**more, **asking, "ical_uid": "uid-2"}))
    path = _kept_file(settings)
    assert path.stat().st_mode & 0o777 == 0o600
    text = path.read_text(encoding="utf-8")
    assert "uid-1" in text
    assert "Ben Asks" in text, "who asks is served while the invitation is unanswered"
    for hidden in ("secret notes", "Ada Guest", "@example.com", "team"):
        assert hidden not in text, hidden
    two.failing = {"team"}
    _restart(two)
    two.now = at(-8)
    item = two.read()
    assert (item["next"]["title"], item["level"], item["also"]) == ("next", "full", None)


@pytest.mark.parametrize("mine", [False, True], ids=["invited", "organiser"])
def test_running_late_returns_after_a_fresh_read_of_a_restarted_calendar(two: World, settings, mine: bool) -> None:
    _read_and_kept(two, _meeting("next", 0, 60, mine=mine))
    two.now = at(-4)
    seen = two.read()
    assert {"join", "late"} <= set(seen["can"])
    two.failing = {"team"}
    _restart(two)
    cold = two.read()
    assert cold["id"] == seen["id"]
    assert "join" in cold["can"]
    assert "late" not in cold["can"]
    assert all(choice["act"] != "late" for choice in cold["choices"])
    assert "as of " in cold["next"]["where"]
    rejected = two.act(seen, "late", minutes=5)
    assert rejected.status_code == 409
    assert rejected.json().get("draft") is None
    assert two.mailed == []
    assert two.drafted is None
    assert "@example.com" not in _kept_file(settings).read_text(encoding="utf-8")

    two.failing.clear()
    fresh = two.read()
    assert {"join", "late"} <= set(fresh["can"])
    assert "as of " not in fresh["next"]["where"]


def test_what_is_kept_is_gone_after_twelve_hours_and_at_once_without_a_calendar(
    two: World, settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _kept_file(settings)
    _read_and_kept(two)
    two.failing = {"work", "team"}
    two.now = at(-31 + 12 * 60)
    two.read()
    assert path.exists()
    two.now = at(-30 + 12 * 60)
    assert two.read() is None
    assert not path.exists()
    two.failing = set()
    for gone in ("disconnected", "off", "signed out"):
        _read_and_kept(two)
        assert path.exists(), gone
        with monkeypatch.context() as patch:
            if gone == "disconnected":
                patch.setattr(CapabilityView, "serves", lambda *_: (None, "not connected"))
            elif gone == "off":
                patch.setenv("HZ_ATTENTION_COUNTDOWN", "false")
            else:
                patch.setattr(_steady, "_signed_out", lambda *_: True)
                two.failing = {"work", "team"}
            with contextlib.suppress(HeinzelError):
                two.kernel.call(org.attention)
        assert not path.exists(), gone
        two.failing = set()


def test_a_calendar_switched_off_is_not_kept(two: World, settings) -> None:
    _read_and_kept(two)
    assert "next" in _kept_file(settings).read_text(encoding="utf-8")
    session = {"Authorization": f"Bearer {TOKEN}"}
    chosen = {"adapter": "fixturecalendar", "excluded": ["team"]}
    assert two.client.post("/api/org/calendar-choose", headers=session, json=chosen).status_code == 200
    two.read()
    assert "next" not in _kept_file(settings).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "damage",
    [
        lambda entry: {**entry, "at": "2026-12-07T10:00:00"},
        lambda entry: {**entry, "at": "2999-01-01T00:00:00Z"},
        lambda entry: {**entry, "events": [{**entry["events"][0], "start": "soon"}]},
        lambda entry: {**entry, "events": [{**entry["events"][0], "start": "2026-12-07T10:00:00"}]},
        lambda entry: {**entry, "events": [{**entry["events"][0], "others": "many", "kind": "later"}]},
        lambda entry: {**entry, "events": 7},
        lambda entry: {**entry, "more": 1},
        lambda _: None,
    ],
    ids=["no zone", "from the future", "no time", "event without zone", "wrong kinds", "no list", "unknown", "null"],
)
def test_a_damaged_entry_is_nothing_kept_and_the_healthy_calendar_goes_on(two: World, settings, damage) -> None:
    two.events = [_meeting("mine", 0, 60), _meeting("shared", 2, 60)]
    two.held = {"shared": "team"}
    two.now = at(-30)
    two.read()
    path = _kept_file(settings)
    kept = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(
        json.dumps({k: damage(v) if v["events"] and v["events"][0]["id"] == "shared" else v for k, v in kept.items()}),
        encoding="utf-8",
    )
    _restart(two)
    two.failing = {"team"}
    two.now = at(-8)
    assert two.read()["next"]["title"] == "mine"


def test_a_meeting_from_an_old_read_says_so_wherever_it_is_shown(two: World) -> None:
    two.events = [_meeting("current", -60, 0), _meeting("next", 10, 60)]
    two.held = {"current": "team", "next": "team"}
    two.now = at(-9)
    two.read()
    two.failing = {"team"}
    two.now = at(-8)
    body = two.client.get("/api/_web/attention", headers=two.widget).json()
    zone = two.kernel.call(org.attention_events).home
    since = at(-9).astimezone(ZoneInfo(zone) if zone else None)
    line = f"as of {since:%H:%M} \u00b7 Video call"
    assert body["object"]["next"]["where"] == body["coming"]["where"] == body["running"]["where"] == line
    assert body["object"]["current"]["title"] == f"current \u00b7 as of {since:%H:%M}", (
        "its place line is the next one's"
    )
    draft = _drafted(two, body["object"], "late", minutes=5)
    assert "as of" not in draft["text"] + draft["subject"]
    assert all(line.endswith(f" (as of {since:%H:%M})") for line in _rings(two, -7, 1))
    two.events = [_meeting("alone", 60, 120)]
    two.held, two.failing = {"alone": "team"}, set()
    two.now = at(62)
    two.read()
    two.failing = {"team"}
    two.now = at(115)
    assert two.read()["current"]["title"].startswith("alone \u00b7 as of ")


@pytest.mark.parametrize("calendars", [(), ("work", "team")], ids=["one calendar", "two calendars"])
def test_a_read_that_began_first_and_fails_last_never_wipes_the_good_one(
    make_kernel, monkeypatch: pytest.MonkeyPatch, settings, calendars: tuple[str, ...]
) -> None:
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch, writes=True, calendars=calendars)
    world.register()
    world.events, world.held = [_meeting("current", -60, 0), _meeting("next", 10, 60)], {"next": "team"}
    world.now = at(-20)
    world.read()
    world.now = at(-20) - timedelta(seconds=5)  # it began first, hung, and fails now
    world.unreadable, world.failing = not calendars, set(calendars)
    world.read()
    assert _kept_file(settings).exists()
    found = _rings(world, -19, 13)
    _restart(world)
    assert world.read()["mode"] == "free"
    assert [line.partition(" (as of ")[0] for line in found] == [
        "-5 5 minutes left. Decide, and who does what. next is next.",
        "-2 2 minutes. Wrap up, then next.",
        "-1 One minute, then next.",
        "0 Time is up. next in 10 minutes.",
        "-5 next in 5 minutes.",
        "-2 2 minutes. Time to get up for next.",
        "-1 One minute to next. They are waiting.",
        "0 next now.",
        "2 2 min late for next.",
    ]


def test_an_older_read_that_ends_last_never_replaces_the_newer_one(two: World) -> None:
    two.now = at(-20)
    two.events, two.held = [_meeting("next", 0, 60)], {"next": "team"}
    two.read()
    two.events, two.now = [], at(-20) - timedelta(seconds=5)
    two.read()
    two.failing, two.now = {"team"}, at(-9)
    assert two.read()["next"]["title"] == "next"


def test_guest_addresses_are_never_written_down_and_a_changed_list_is_not_written_to(day: World, settings) -> None:
    folder = settings.state_dir / "calendar-reminders"
    day.events = [_meeting("next", 0, 60, mine=True)]
    day.now = at(-9)
    draft = _drafted(day, day.read(), "late", minutes=5)
    for path in folder.iterdir():
        assert b"other@example.com" not in path.read_bytes(), path.name
    whole = list(day.events)
    more = [*whole[0].attendees, Invitee(email="new@example.com")]
    day.events = [whole[0].model_copy(update={"attendees": more})]
    again = day.act(day.read(), "approve", draft=draft["id"]).json()
    assert (again["sent"], again["draft"]["to"], day.mailed) == (False, "2 guests", [])
    day.events = whole
    again = day.act(day.read(), "approve", draft=again["draft"]["id"]).json()
    assert (again["sent"], again["draft"]["to"], day.mailed) == (False, "1 guest", [])
    assert day.act(day.read(), "approve", draft=again["draft"]["id"]).json()["sent"] is True
    assert day.mailed[0][0] == ["other@example.com"]
    for path in folder.iterdir():
        assert b"other@example.com" not in path.read_bytes(), path.name


def test_a_file_nobody_can_read_goes_with_the_next_read(two: World, settings) -> None:
    _read_and_kept(two)
    path = _kept_file(settings)
    path.write_text(
        '{"calendars": {"old": {"at": "2026-12-07T09:00:00Z", "guest": "ada@example.com"}}}', encoding="utf-8"
    )
    _restart(two)
    two.failing = {"work", "team"}
    two.client.get("/api/_web/attention", headers=two.widget)
    assert not path.exists()


def elsewhere(name: str, start: int, end: int, **fields: object) -> Event:
    """A meeting with a call of its own."""
    return _meeting(name, start, end).model_copy(
        update={"conference_url": f"https://meet.example.com/{name}", **fields}
    )


def pair() -> list[Event]:
    """Two accepted meetings that start together."""
    return [elsewhere("one", 0, 60), elsewhere("two", 0, 60)]


def test_a_break_is_silent_until_it_is_time_to_go_and_then_counts_down(day: World) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", 12, 60)]
    found = runs(day, -9, 15, {-2: act(day, "break")})
    assert found[:1] == ["-5 5 minutes left. Decide, and who does what. next is next."]
    assert found[1:] == [
        "-2 2 minutes. Time to get up for next.",
        "-1 One minute to next. They are waiting.",
        "0 next now.",
        "2 2 min late for next.",
    ], "a call: time to go two minutes before"


def test_ending_early_gives_minutes_back_and_is_said_once(day: World) -> None:
    day.events = [_meeting("current", -60, 0)]
    day.now = at(-7)
    done = day.act(day.read(), "ended").json()["object"]
    assert (done["saved"]["minutes"], done["saved"]["people"], done["done"]["kind"]) == (7, 2, "ended")
    day.now = at(-6)
    assert day.read() is None


def test_starting_focus_ends_the_meeting_and_says_one_soft_line_at_its_end(day: World) -> None:
    focus = _meeting("Deep work", 0, 60, others=False).model_copy(update={"kind": "focus_time", "conference_url": None})
    day.events = [_meeting("current", -60, 0), focus]
    found = runs(day, -4, 63, {-3: act(day, "focus")})
    assert found == ["0 Focus time is over."]


def test_longer_counts_how_often_and_takes_fifteen_minutes(day: World) -> None:
    day.events = [_meeting("current", -60, 0)]
    day.now = at(-4)
    once = day.act(day.read(), "extend", minutes=15).json()["object"]
    assert (once["extended"], once["target"]) == (1, int(at(15).timestamp()))
    day.now = at(14)
    assert day.act(day.read(), "extend", minutes=5).json()["object"]["extended"] == 2
    assert day.act(day.read(), "extend", minutes=7).status_code == 400


def test_the_way_a_device_found_moves_the_time_to_leave(day: World) -> None:
    street = {"location": "1 Example Street, Exampleton"}
    day.events = [_meeting("next", 0, 60).model_copy(update=street)]
    day.now = at(-55)
    body = day.client.get("/api/_web/attention", headers=day.widget).json()
    assert body["object"] is None
    way = {"id": body["coming"]["id"], "rev": 0}
    assert body["coming"]["address"] == street["location"]
    assert day.act(way, "travel", minutes=32).status_code == 200
    assert day.read() is None, "knowing the way shows nothing"
    found = runs(day, -40, -30)
    assert found == ["-37 Time to leave for next."]


@pytest.mark.parametrize("change", ["moved", "cancelled"])
def test_a_change_of_the_meeting_shown_is_said_once(day: World, change: str) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", 0, 30)]
    day.now = at(-6)
    day.read()

    def notice() -> dict | None:
        return day.client.get("/api/_web/attention", headers=day.widget).json()["notice"]

    assert notice() is None
    (moves(day, "next", 20) if change == "moved" else calendar(day, next="cancelled"))()
    said_now = notice()
    assert said_now is not None
    assert (said_now["kind"], said_now["title"], said_now["was"]) == (change, "next", int(BOUNDARY.timestamp()))
    assert said_now["start"] == (int(at(20).timestamp()) if change == "moved" else None)
    day.now = at(-4.9)
    assert notice() is None


def body_of(world: World) -> dict:
    return world.client.get("/api/_web/attention", headers=world.widget).json()


def option(world: World, title: str) -> dict:
    return next(one for one in body_of(world)["overlap"]["options"] if one["title"] == title)


def _drafted_for(world: World, title: str, act: str, **fields: object) -> dict:
    """The preview of an act on one of several meetings; nothing is sent by it."""
    before = (list(world.declined), list(world.mailed))
    answer = world.act(option(world, title), act, **fields)
    assert answer.status_code == 200, answer.text
    assert (world.declined, world.mailed) == before
    return answer.json()["draft"]


def goes_to(world: World, title: str) -> Callable[[], object]:
    def do() -> object:
        answer = world.act(option(world, title), "choose")
        assert answer.status_code == 200, answer.text
        return answer

    return do


def test_the_choice_made_in_the_morning_counts_at_the_start_and_tells_nobody(day: World) -> None:
    day.events = pair()
    day.now = at(-40)
    asked = body_of(day)["overlap"]
    assert (asked["ask"], asked["decided"], [one["title"] for one in asked["options"]]) == (
        "quiet",
        False,
        ["one", "two"],
    )
    goes_to(day, "two")()
    assert (day.declined, day.mailed) == ([], [])
    found = runs(day, -12, 3)
    assert said(found, "two in 5 minutes")
    assert not said(found, "one in")
    day.now = at(-3)
    item = day.read()
    assert (item["next"]["title"], item["also"]["title"], item["also"]["aside"]) == ("two", "one", True)
    goes_to(day, "one")()
    assert day.read()["next"]["title"] == "one", "changeable until the end"


def test_joining_one_of_two_is_the_choice(day: World) -> None:
    day.events = pair()
    day.now = at(-3)
    assert day.read()["either"]
    joined = day.act(option(day, "two"), "join")
    assert joined.json()["object"]["done"]["kind"] == "joined"
    assert joined.json()["object"]["next"]["title"] == "two"
    assert body_of(day)["overlap"]["decided"] is True
    found = runs(day, -2, 62)
    assert not said(found, "one")
    assert len(said(found, "Time is up")) == 1, "the end of the one joined, and only that"


def test_the_one_set_aside_is_declined_or_told_only_after_its_preview(day: World) -> None:
    day.events = [elsewhere("one", 0, 30), elsewhere("two", 0, 60), elsewhere("three", 0, 60)]
    day.now = at(-20)
    goes_to(day, "one")()
    late = option(day, "two")
    assert (late["late"], [choice["word"] for choice in late["choices"]]) == (
        30,
        ["decline", "join_late", "leave", "choose_instead"],
    )
    assert day.act(late, "late", minutes=17).status_code == 400
    draft = _drafted_for(day, "two", "late", minutes=30)
    assert "30 min late" in draft["text"]
    assert day.mailed == []
    assert day.act(option(day, "two"), "approve", draft=draft["id"]).json()["sent"] is True
    assert len(day.mailed) == 1
    assert [choice["word"] for choice in option(day, "two")["choices"] if not choice["more"]] == ["choose_instead"]
    draft = _drafted_for(day, "three", "decline")
    assert day.act(option(day, "three"), "approve", draft=draft["id"]).json()["declined"] is True
    assert day.declined == ["three"]
    assert [one["title"] for one in body_of(day)["overlap"]["options"]] == ["one", "two"]


def test_left_as_it_is_sends_nothing_and_asks_no_more(day: World) -> None:
    day.events = pair()
    day.now = at(-20)
    goes_to(day, "one")()
    assert day.act(option(day, "two"), "leave").status_code == 200
    assert [choice["word"] for choice in option(day, "two")["choices"] if not choice["more"]] == ["choose_instead"]
    assert (day.declined, day.mailed) == ([], [])


@pytest.mark.parametrize("change", ["cancelled", "moved"])
def test_the_chosen_one_falls_away_the_other_counts_again_and_hz_says_why(day: World, change: str) -> None:
    day.events = pair()
    day.now = at(-20)
    goes_to(day, "two")()
    day.now = at(-15)
    (calendar(day, two="cancelled") if change == "cancelled" else moves(day, "two", 90))()
    notice = body_of(day)["notice"]
    assert (notice["kind"], notice["title"], notice["instead"]) == (change, "two", "one")
    found = runs(day, -14, 3)
    assert said(found, "one in 5 minutes")
    assert body_of(day)["notice"] is None


def test_staying_in_the_running_one_moves_its_end_back_to_where_it_was(day: World) -> None:
    day.events = [elsewhere("current", -60, 20), elsewhere("next", 0, 60)]
    day.now = at(-4)
    item = day.read()
    assert (item["mode"], item["runs_until"]) == ("meet-follow", int(at(20).timestamp()))
    assert day.act(item, "stay").status_code == 200
    found = runs(day, -3, 25)
    assert said(found, "Time is up") == ["0 Time is up."]
    assert not said(found, "late")
    day.now = at(16)
    ends = day.read()
    assert (ends["target"], ends["after"]["kind"], ends["after"]["title"]) == (
        int(at(20).timestamp()),
        "still",
        "next",
    )
    joined = day.done(ends, "join")
    assert joined is None or joined["done"]["kind"] == "joined"
    assert len(said(runs(day, 50, 62), "Time is up")) == 1, "joined late: its end counts"


def test_stepping_out_and_back_says_both_ends(day: World) -> None:
    day.events = [elsewhere("long", -60, 60), elsewhere("short", 0, 15)]
    found = runs(day, -9, 63, {-1: act(day, "join"), 14: act(day, "join")})
    assert len(said(found, "Time is up")) == 1, "the long one's; joining it again ended the short one"
    assert said(found, "Leave in 5 minutes for short.")
    day.events = [elsewhere("long2", -60, 60), elsewhere("short2", 0, 15)]
    found = runs(day, -9, 63, {-1: act(day, "onmyway")})
    assert len(said(found, "Time is up")) == 2, "both ends when nothing more is said"


def test_an_older_hz_keeps_reading_the_state_with_a_choice_in_it(day: World, settings) -> None:
    day.events = pair()
    day.now = at(-9)
    goes_to(day, "two")()
    day.read()
    folder = settings.state_dir / "calendar-reminders"
    TypeAdapter(dict[str, _OldRecord]).validate_json((folder / "attention.json").read_bytes())
    assert "picks" in (folder / "attention-more.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("fails", ["chosen", "aside"])
def test_the_choice_holds_while_one_of_the_calendars_fails_and_hz_restarts(two: World, fails: str) -> None:
    two.events, two.held = pair(), {"one": "team"}
    two.now = at(-40)
    goes_to(two, "two" if fails == "aside" else "one")()
    chosen, other = ("two", "one") if fails == "aside" else ("one", "two")
    two.failing = {"team"}
    _restart(two)
    found = _rings(two, -12, 62)
    assert said(found, f"{chosen} in 5 minutes")
    assert not said(found, f"{other} in 5 minutes")
    assert len(said(found, "Time is up")) == 1
    two.now = at(-15)
    assert option(two, "one")["where"].startswith("as of ")
    assert not option(two, "two")["where"].startswith("as of ")


@pytest.mark.parametrize("name", ["join", "onmyway"])
def test_going_to_one_of_two_never_silences_a_later_one(day: World, name: str) -> None:
    day.events = [elsewhere("a", 0, 120), elsewhere("b", 0, 30), elsewhere("c", 90, 150)]
    found = runs(day, -9, 93, {-3: act(day, name)})
    assert found[-5:] == [
        "-5 Leave in 5 minutes for c.",
        "-2 2 minutes. Say goodbye, then c.",
        "-1 One minute, then c.",
        "0 c now. a is still on.",
        "2 2 min late for c.",
    ]


def test_staying_asks_again_at_the_next_start_inside_the_same_meeting(day: World) -> None:
    day.events = [elsewhere("long", -60, 120), elsewhere("one", 0, 20), elsewhere("two", 60, 90)]
    found = runs(day, -9, 65, {-3: act(day, "stay")})
    assert not said(found, "one now")
    assert "0 two now. long is still on." in found
    assert "2 2 min late for two." in found


def test_an_iphone_keeps_the_next_starts_steps_during_a_break(day: World) -> None:
    day.events = [elsewhere("current", -60, 0), elsewhere("next", 12, 60)]
    day.now = at(-2)
    item = day.done(day.read(), "break")
    assert (item["pause"], item["level"], item["quiet"]) == (True, "full", False), "an app plans from the level"
    assert runs(day, -1, 15) == [
        "-2 2 minutes. Time to get up for next.",
        "-1 One minute to next. They are waiting.",
        "0 next now.",
        "2 2 min late for next.",
    ], "silent until it is time to go"


def test_my_own_appointment_during_a_meeting_is_announced(day: World) -> None:
    doctor = _meeting("Doctor", 0, 40, others=False).model_copy(
        update={"conference_url": None, "location": "1 Example Street, Exampleton", "organized_by_user": True}
    )
    day.events = [elsewhere("current", -60, 30), doctor]
    assert [line.split()[0] for line in runs(day, -9, 3)] == ["-5", "-2", "-1", "0", "2"]


def _read_at_once(day: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The cards go by the day's clock, and read the calendar each time."""
    monkeypatch.setattr(_agenda, "local_now", lambda _: day.now)
    monkeypatch.setattr(org, "local_now", lambda _: day.now)
    monkeypatch.setattr(_meetings_cache, "FRESH", 0.0)
    monkeypatch.setattr(_meetings_cache, "STALE_LIMIT", 0.0)


def test_the_cards_and_the_week_show_the_same_choice(day: World, monkeypatch: pytest.MonkeyPatch) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    _read_at_once(day, monkeypatch)

    def cards() -> dict:
        return day.client.get("/api/org/meetings", headers=session).json()

    def week() -> dict[str, str | None]:
        found = day.client.get("/api/org/calendar", headers=session).json()["events"]
        return {event["title"]: event["choice"] for event in found}

    day.events = [*pair(), elsewhere("later", 90, 120)]
    day.now = at(-8)
    asked = cards()
    assert (asked["overlap"]["ask"], asked["first"]["event"]["title"]) == ("now", "one")
    assert "join" not in asked["first"]["can"], "each of the two has its own Join in the question"
    assert week() == {"one": "open", "two": "open", "later": None}
    goes_to(day, "two")()
    shown = cards()
    assert (shown["overlap"]["decided"], shown["first"]["event"]["title"]) == (True, "two")
    assert "join" in shown["first"]["can"]
    assert shown["then"]["event"]["title"] == "later", "the one set aside is no next meeting"
    assert week() == {"one": "aside", "two": None, "later": None}
    calendar(day, two="cancelled")()
    day.now = at(-7)
    back = cards()
    assert (back["first"]["event"]["title"], back["notice"]["instead"]) == ("one", "one")


def test_joining_the_other_one_from_inside_a_meeting_works_with_its_own_revision(day: World) -> None:
    day.events = [_meeting("current", -60, 0), *pair()]
    day.now = at(-5)
    day.done(day.read(), "mute", on=True)  # the running meeting's object is a revision ahead
    joined = day.act(option(day, "two"), "join")
    assert joined.status_code == 200, joined.text
    assert joined.json()["object"]["next"]["title"] == "two"
    assert joined.json()["object"]["done"]["kind"] == "joined"


def test_asked_early_about_a_later_start_the_answer_is_about_that_start_only(day: World) -> None:
    day.events = [elsewhere("one", 0, 60), elsewhere("two", 45, 75), elsewhere("three", 55, 90)]
    day.now = at(-20)
    asked = body_of(day)["overlap"]
    assert (asked["ask"], asked["start"]) == ("quiet", int(at(45).timestamp()))
    assert day.act(option(day, "one"), "choose", about=asked["start"]).status_code == 200
    assert body_of(day)["overlap"]["start"] == int(at(55).timestamp()), "the next one is asked about by itself"
    found = runs(day, -12, 58)
    assert not said(found, "two")
    assert "0 three now. one is still on." in found
    assert day.act(option(day, "two"), "leave", about=1).status_code == 400
    assert (day.declined, day.mailed) == ([], [])


def test_a_choice_that_names_no_start_silences_no_later_one(day: World) -> None:
    day.events = [elsewhere("one", 0, 60), elsewhere("two", 45, 75)]
    day.now = at(-20)
    for about in ({}, {"about": int(at(44).timestamp())}):
        assert day.act(option(day, "one"), "choose", **about).status_code == 200
        assert not option(day, "two")["aside"]


def test_ending_stands_first_on_the_card_of_the_running_meeting(day: World, monkeypatch: pytest.MonkeyPatch) -> None:
    session = {"Authorization": f"Bearer {TOKEN}"}
    monkeypatch.setattr(org, "local_now", lambda _: day.now)
    monkeypatch.setattr(_meetings_cache, "FRESH", 0.0)
    monkeypatch.setattr(_meetings_cache, "STALE_LIMIT", 0.0)
    after = ([], [elsewhere("next", 0, 30)], [elsewhere("next", 12, 30)], pair())
    for number, events in enumerate(after):
        day.events = [elsewhere(f"current{number}", -60, 0), *events]
        day.now = at(-4)
        first = day.client.get("/api/org/meetings", headers=session).json()["first"]
        assert first["choices"][0]["word"] == "ended", number
        assert first["choices"][-1]["act"] == "extend", number
    either = day.read()["either"]
    assert [choice["word"] for choice in either if not choice["more"]] == ["ended", "stay"]


def _twins(first: str, second: str, answer: str) -> list[Event]:
    """An accepted meeting, and one with the same title and time that was answered `answer`."""
    one, two = _meeting(first, 0, 30), _meeting(second, 0, 30)
    return [
        one.model_copy(update={"title": "Weekly", "response": "accepted"}),
        two.model_copy(update={"title": "Weekly", "response": answer}),
    ]


@pytest.mark.parametrize("answer", ["pending", "tentative"])
@pytest.mark.parametrize("inside", [False, True])
def test_a_card_never_offers_the_acts_of_a_meeting_with_the_same_title_and_time(
    day: World, monkeypatch: pytest.MonkeyPatch, answer: str, inside: bool
) -> None:
    """Decline on the one sent anew declined the accepted one, by its preview too."""
    _read_at_once(day, monkeypatch)
    day.events = [*([_meeting("running", -30, 0)] if inside else []), *_twins("yes", "anew", answer)]
    day.now = at(-5)
    found = day.client.get("/api/org/meetings", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    shown = {card["event"]["id"]: card for card in (found["first"], found["then"], found["asked"]) if card}
    assert (shown["anew"]["can"], shown["anew"]["choices"]) == ([], [])
    assert "decline" in shown["yes"]["can"]


@pytest.mark.parametrize("name", ["late", "decline", "onmyway"])
def test_an_act_shown_for_one_meeting_is_refused_once_another_has_its_title_and_time(day: World, name: str) -> None:
    """Nothing in sight changed: only the name of the next meeting tells them apart."""
    before, after = _twins("before", "after", "accepted")
    day.events, day.now = [_meeting("running", -30, 0), before], at(-5)
    held = day.read()
    assert name in held["can"]
    day.events[1] = after
    again = day.read()
    assert (again["id"], again["next"]["title"]) == (held["id"], held["next"]["title"])
    assert again["next"]["id"] != held["next"]["id"]
    minutes = {"minutes": 5} if name == "late" else {}
    assert day.act(held, name, **minutes).status_code == 409
    assert (day.mailed, day.declined) == ([], [])


def _me(event: Event, *, optional: bool) -> Event:
    guests = [
        Invitee(name="Me", email="me@example.com", response="accepted", optional=optional),
        Invitee(name="Ada", email="ada@example.com", response="accepted"),
    ]
    return event.model_copy(update={"attendees": guests})


@pytest.mark.parametrize("why", ["rooms in two cities", "optional in one of two"])
@pytest.mark.parametrize("name", ["extend", "late", "decline", "ended"])
def test_an_act_from_a_card_read_now_is_never_refused(
    make_kernel, monkeypatch: pytest.MonkeyPatch, why: str, name: str
) -> None:
    """The cards know the person's zone and address as the countdown does: else its revision or its meeting differs."""
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")

    def with_me(*, config: Config, **modules: object):
        return make_kernel(config=Config(files=(), data={**config.data, "org": {"email": "me@example.com"}}), **modules)

    world = World(with_me, monkeypatch, writes=True)
    world.register()
    _read_at_once(world, monkeypatch)
    monkeypatch.setattr(org, "local_now", lambda _: world.now.astimezone(ZoneInfo("Europe/Berlin")))
    if why == "rooms in two cities":
        rooms = {"location": "LHR-1 Thames (5), Berlin-Birke (12)"}
        world.events = [_meeting("running", -30, 0), _meeting("next", 0, 30).model_copy(update=rooms)]
    else:
        world.events = [_me(elsewhere("a", 0, 30), optional=True), _me(elsewhere("b", 0, 30), optional=False)]
        if name in {"extend", "ended"}:
            world.events = [event.model_copy(update={"start": at(-30), "end": at(0)}) for event in world.events]
    world.now = at(-5)
    served = world.read()
    found = world.client.get("/api/org/meetings", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    card = found["countdown"]
    assert (card["id"], card["rev"]) == (served["id"], served["rev"])
    assert name in served["can"]
    minutes = {"minutes": 5} if name in {"extend", "late"} else {}
    assert world.act({"id": card["id"], "rev": card["rev"]}, name, **minutes).status_code == 200


def test_a_calendar_that_never_answered_does_not_hide_a_cancellation_in_a_healthy_one(two: World) -> None:
    """With 503 an app counts on to the cancelled meeting."""
    two.failing = {"team"}
    two.events, two.held = [_meeting("only", 0, 30)], {}
    two.now = at(-5)
    assert two.read()["next"]["title"] == "only"
    two.events = []
    answer = two.client.get("/api/_web/attention", headers=two.widget)
    assert (answer.status_code, answer.json()["object"]) == (200, None)
    assert answer.json()["unread"] == {"since": None, "every": False}  # and it says that one can't be read
    two.failing = {"team", "work"}
    two.now = at(60 * 13)  # nothing known of either any more
    assert two.client.get("/api/_web/attention", headers=two.widget).status_code == 503
