"""What happens to the meeting display over time: answers, changes in the calendar, a second device, a sleeping Mac.

Each sequence drives the served routes with a settable clock and records every step hz would push to an iPhone, asked
as often as the background service asks. The unit tables say what one instant shows; this says nothing gets lost
between two.
"""

import threading
from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

from heinzel import Notifications
from heinzel.modules import org
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_service import FEATURE, push_due
from heinzel.modules.system.notify._action_port import DeviceActionPort
from heinzel.services.core._attention import CalendarEvents, CountdownAlert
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
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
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
        source = CalendarEvents(provider="fixturecalendar", events=world.events)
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


FULL = ["5 minutes.", "Time to get up.", "They are waiting.", "Now.", "late."]


def said(found: list[str], about: str = "") -> list[str]:
    return [line for line in found if about in line]


@pytest.mark.parametrize("gap", [1, 4, 10, 15])
def test_the_end_before_a_gap_is_always_pushed(day: World, gap: int) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("next", gap, 60)]
    found = runs(day, -10, gap + 3)
    word = "minute" if gap == 1 else "minutes"
    assert said(found, "Time is up") == [f"0 Time is up. next in {gap} {word}."]
    assert said(found, "Now.") == ["0 Now."], "and the next start as always"
    assert not [line for line in found[: found.index("0 Now.")] if "late" in line]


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
    assert runs(day, -8, 3) == []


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
            assert leave.wait(10)
            return deliver(draft)

        return kernel_call(source, body, writes, waits if '"accept"' in body else deliver, *rest)

    monkeypatch.setattr(org, "serve_act", slow)
    answers: list[int] = []
    first = threading.Thread(target=lambda: answers.append(day.act(item, "accept").status_code))
    first.start()
    assert entered.wait(10)
    second = day.act(day.read() if refreshed else item, "tentative")
    leave.set()
    first.join(10)
    assert (answers, second.status_code, day.declined) == ([200], 409, ["next"]), "one write to the calendar"


@pytest.mark.parametrize("change", ["cancelled", "declined", "moved"])
def test_on_my_way_to_a_meeting_that_goes_away_never_silences_the_next_one(day: World, change: str) -> None:
    day.events = [_meeting("current", -60, 0), _meeting("first", 0, 20), _meeting("second", 10, 60)]
    gone = moves(day, "first", 120) if change == "moved" else calendar(day, first=change)
    found = runs(day, -9, 13, {-8: act(day, "onmyway"), -6: gone})
    assert [line.split(" ", 1)[1] for line in found] == [
        "second in 5 minutes.",
        "2 minutes. Time to get up.",
        "One minute. They are waiting.",
        "Now.",
        "2 min late.",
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
        "-2 2 minutes. Time to get up.",
        "-1 One minute. They are waiting.",
        "0 Now.",
        "2 2 min late.",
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
