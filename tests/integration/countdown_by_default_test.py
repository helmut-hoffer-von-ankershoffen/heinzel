"""The meeting countdown is on in an hz nobody has set up, one switch turns it off, and nobody loses a reminder.

The reminders run as the background service runs them, over a made-up calendar; nothing is stood in for but the clock.
"""

import json
import os
import re
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import Config, Delivery, Event, JobInactive, NothingDue, NoticeKind, Notifications
from heinzel.heads.web._attention import countdown
from heinzel.modules import org
from heinzel.modules.org import _countdown_shown, _reminder_reads, _reminder_worker
from heinzel.modules.org._attention_service import countdown_enabled
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._service import _calendar_keys
from heinzel.services.core._calendar_reminders import _names_all
from tests.integration.web_attention_test import ACT, BOUNDARY, READ, TOKEN, World, _meeting

pytestmark = pytest.mark.integration
SESSION = {"Authorization": f"Bearer {TOKEN}"}


class Day(World):
    """A day with calendar reminders on, and the background service looking at it."""

    def __init__(self, make_kernel, monkeypatch, settings) -> None:
        super().__init__(make_kernel, monkeypatch, writes=True)
        self.slept = 0.0
        self.pushed = False
        chosen = NotifySettings(calendar=True, native=False, working_hours=False)
        self.notices = NotifyService(settings, chosen, {}, clock=lambda: self.now)
        self.notices.calendar_valid = lambda now: _calendar_keys(self.kernel, now)
        self.kernel.bind(Notifications, self.notices)
        monkeypatch.setattr(self.notices, "countdown_push_ready", lambda: self.pushed)
        monkeypatch.setattr(self.notices, "push_countdown", lambda _alert: 1)
        awake = SimpleNamespace(monotonic=lambda: 1e6 + (self.now - BOUNDARY).total_seconds() - self.slept)
        monkeypatch.setattr(_countdown_shown, "SYSTEM_CLOCK", awake)
        for module in (org, _reminder_reads):
            monkeypatch.setattr(module, "local_now", lambda _: self.now)
        monkeypatch.setattr(org, "retire", lambda _profile: "absent")
        monkeypatch.setattr(org, "lifecycle", nullcontext)  # no update runs beside a test
        monkeypatch.setattr(org, "run_reminders", self._once)

    def _once(self, reads, notices) -> None:
        left = iter([0.0, 0.0, 0.0, 0.0, 0.0])
        _reminder_worker.run(
            reads, notices, monotonic=lambda: next(left, 1000.0), sleep=lambda _: None, clock=lambda: self.now
        )

    def looks(self) -> object:
        """One look of the background service."""
        return self.kernel.call(org.calendar_reminders)

    def told(self, start: float, end: float, *, app: tuple[float, float] | None = None) -> list[tuple[float, str]]:
        """The notices a browser shows from minute `start` to `end`, and when; an `app` asks in its own minutes."""
        found: list[tuple[float, str]] = []
        for second in range(int(start * 60), int(end * 60) + 1, 30):
            self.now = BOUNDARY + timedelta(seconds=second)
            if app is not None and app[0] * 60 <= second <= app[1] * 60:
                self.read()
            self.looks()
            shown = self.notices.deliver([notice.id for notice in self.notices.due()], Delivery.WEB)
            found += [(second / 60, f"{notice.title}: {notice.body}") for notice in shown]
        return found

    def card(self, act: str, on: dict | None = None) -> None:
        """A press on the meeting card in the browser, or on the one of several meetings `on` it."""
        item = on or self.shown()
        body = {"id": item["id"], "rev": item["rev"], "act": act} | ({"on": True} if act in {"mute", "skip"} else {})
        said = {"body": json.dumps(body)}
        answer = self.client.post("/api/org/attention-web-act", headers=SESSION, json=said)
        assert (answer.status_code, answer.json()["status"]) == (200, 200), answer.text

    def choose(self, title: str) -> None:
        """ "I'll go to this one" on the card that shows several meetings at once."""
        found = countdown(self.kernel)
        assert found is not None
        assert found.overlap is not None
        (option,) = [option for option in found.overlap.options if option.title == title]
        self.card("choose", option.model_dump(mode="json"))

    def shown(self) -> dict:
        """The countdown as hz looks at it itself; no app reads it."""
        found = countdown(self.kernel)
        assert found is not None
        assert found.object is not None
        return found.object.model_dump(mode="json")


@pytest.fixture
def day(make_kernel, monkeypatch, settings) -> Day:
    return Day(make_kernel, monkeypatch, settings)


def own_file(text: str) -> None:
    own = Path(os.environ["HZ_CONFIG_HOME"]) / "config.toml"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text(f"[hz]\n{text}\n")


START = "Meeting starts soon: next"


def test_a_new_hz_counts_down_with_its_choices_and_nobody_switched_anything_on(day) -> None:
    day.events, day.now = [_meeting("next", 0, 30)], BOUNDARY - timedelta(minutes=5)
    item = day.read()
    assert item["next"]["title"] == "next"
    assert [choice["act"] for choice in item["choices"]][:3] == ["join", "onmyway", "late"]
    day.card("onmyway")
    assert day.read()["mode"] == "going"


@pytest.mark.parametrize("named", ["", 'features = ["attention_countdown"]\n'])
def test_one_switch_turns_it_off_and_the_reminder_comes_as_before(day, monkeypatch, tmp_path, named: str) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "hz.toml").write_text("[hz]\nattention_countdown = true\n")
    monkeypatch.chdir(project)
    own_file(f"{named}attention_countdown = false")
    assert day.client.get(READ, headers=day.widget).status_code == 404
    assert day.client.post(ACT, content=b"{}").status_code == 404
    assert countdown(day.kernel) is None
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-10, 0) == [(-5, START)]


@pytest.mark.parametrize("kind", [NoticeKind.DRAFT, NoticeKind.PLUGIN])
def test_a_notice_with_a_key_of_another_form_holds_no_reminder_up(day, kind: NoticeKind) -> None:
    day.now = BOUNDARY - timedelta(minutes=30)
    assert day.notices.emit_once(kind, "Ready", "Look at it.", route="/", command="hz", key="0f3a")
    assert day.notices.deliver([notice.id for notice in day.notices.due()], Delivery.WEB)
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-8, 0) == [(-5, START)]


@pytest.mark.parametrize("key", ["", "0f3a", "calendar:0f3a", "ready:0f3a:b1"])
def test_a_key_of_another_form_names_no_meeting(key: str) -> None:
    assert not _names_all(key, "calendar:0f3a:b1")
    assert _names_all("calendar:0f3a:a2:b1", "calendar:0f3a:b1")


def test_a_project_cannot_switch_it_off(day, monkeypatch, tmp_path) -> None:
    (tmp_path / "hz.toml").write_text("[hz]\nattention_countdown = false\n")
    monkeypatch.chdir(tmp_path)
    assert countdown_enabled()
    assert day.client.get(READ, headers=day.widget).status_code == 200


def test_with_only_a_browser_the_reminder_comes(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    day.now = BOUNDARY - timedelta(minutes=11)
    assert day.client.get("/api/org/meetings", headers=SESSION).status_code == 200
    assert countdown(day.kernel) is not None  # what holds a restart off asks too, and shows nobody anything
    assert day.told(-10, 0) == [(-5, START)]


def test_a_mac_whose_app_reads_the_countdown_gets_no_second_alarm(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-10, 27, app=(-10, 27)) == []


def test_once_the_app_is_quit_the_reminder_comes_after_all(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    ((minute, said),) = day.told(-10, 0, app=(-10, -5.5))
    assert said == START
    assert -5 < minute <= -2.5


def test_a_mac_that_wakes_gives_its_app_the_time_to_ask_again(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-60, -50, app=(-60, -50)) == []
    day.slept = 46 * 60.0
    assert day.told(-4, 1, app=(-3.5, 1)) == []


def test_after_a_restart_of_the_computer_an_old_mark_counts_for_nothing(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    day.told(-10, -8, app=(-10, -8))
    day.slept = 1e6  # its clock starts anew
    assert day.told(-6, 0) == [(-5, START)]


@pytest.mark.parametrize("pushed", [False, True])
def test_beside_a_pushed_countdown_the_notice_stays_on_the_computer(day, pushed: bool) -> None:
    day.events, day.pushed = [_meeting("next", 0, 30)], pushed
    assert day.told(-6, 0) == [(-5, START)]
    (notice,) = day.notices.recent(5)
    assert notice.where == ("here" if pushed else None)


def test_on_my_way_from_the_card_is_quiet_until_the_start(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    day.now = BOUNDARY - timedelta(minutes=8)
    day.card("onmyway")
    assert day.told(-8, 24) == []
    assert day.told(24, 30) == [(25, "Meeting ends soon: next")]


def test_not_going_yet_brings_the_reminder_back(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    day.now = BOUNDARY - timedelta(minutes=8)
    day.card("onmyway")
    day.card("back")
    assert day.told(-7, 0) == [(-5, START)]


def test_a_meeting_said_to_be_over_ends_no_second_time(day) -> None:
    day.events = [_meeting("now", -30, 0)]
    day.now = BOUNDARY - timedelta(minutes=6)
    day.card("ended")
    assert day.told(-6, 0) == []


def test_two_accepted_meetings_at_once_are_both_named(day) -> None:
    day.events = [_meeting("Budget", 0, 30), _meeting("Hiring", 0, 45), _meeting("Later", 30, 60)]
    day.now = BOUNDARY - timedelta(minutes=5)
    item = day.read()
    assert {item["next"]["title"], item["also"]["title"]} == {"Budget", "Hiring"}
    day.slept -= 3600  # no app any more
    assert day.told(-5, 0) == [(-5, "Meeting starts soon: Budget and Hiring")]


def two_at_once() -> list[Event]:
    """Two accepted meetings with a call each, as two invitations have."""
    calls = {"Budget": "https://meet.example.com/b", "Hiring": "https://meet.example.com/h"}
    return [_meeting(name, 0, 30).model_copy(update={"conference_url": call}) for name, call in calls.items()]


@pytest.mark.parametrize("chosen", ["Budget", "Hiring"])
def test_the_chosen_one_of_two_already_named_is_not_said_again(day, chosen: str) -> None:
    day.events = two_at_once()
    assert day.told(-8, -4) == [(-5, "Meeting starts soon: Budget and Hiring")]
    day.choose(chosen)
    assert day.told(-4, 24) == []


@pytest.mark.parametrize("chosen", ["Budget", "Hiring"])
def test_the_one_chosen_early_is_the_one_that_is_named(day, chosen: str) -> None:
    day.events = two_at_once()
    day.now = BOUNDARY - timedelta(minutes=8)
    day.choose(chosen)
    assert day.told(-8, 24) == [(-5, f"Meeting starts soon: {chosen}")]


def test_two_named_together_are_not_said_late_after_a_pause(day) -> None:
    day.events = two_at_once()
    assert day.told(-8, -4) == [(-5, "Meeting starts soon: Budget and Hiring")]
    assert day.told(3, 9) == []


LATE = "A meeting started 3 minutes ago: Open Today to see it."


def taken_away(events: list[Event], title: str, how: str) -> list[Event]:
    """`events` after the one called `title` was cancelled, declined in the calendar or moved by an hour."""
    hour = timedelta(hours=1)
    (one,) = [event for event in events if event.title == title]
    changed = {
        "gone": [],
        "declined": [one.model_copy(update={"response": "declined"})],
        "moved": [one.model_copy(update={"start": one.start + hour, "end": one.end + hour})],
    }
    return [event for event in events if event is not one] + changed[how]


@pytest.mark.parametrize(("chosen", "other"), [("Budget", "Hiring"), ("Hiring", "Budget")])
@pytest.mark.parametrize("how", ["gone", "declined", "moved"])
def test_without_the_one_chosen_early_the_other_one_is_said(day, chosen: str, other: str, how: str) -> None:
    day.events = two_at_once()
    day.now = BOUNDARY - timedelta(minutes=8)
    day.choose(chosen)
    assert day.told(-8, -4.5) == [(-5, f"Meeting starts soon: {chosen}")]
    day.events = taken_away(day.events, chosen, how)
    assert day.told(-4, 24) == [(-4, f"Meeting starts soon: {other}")]


@pytest.mark.parametrize("chosen", ["Budget", "Hiring"])
def test_without_the_one_chosen_early_the_other_one_is_said_late_after_a_pause(day, chosen: str) -> None:
    day.events = two_at_once()
    day.now = BOUNDARY - timedelta(minutes=8)
    day.choose(chosen)
    assert day.told(-8, -4.5) == [(-5, f"Meeting starts soon: {chosen}")]
    day.events = taken_away(day.events, chosen, "gone")
    assert day.told(3, 9) == [(3, LATE)]


@pytest.mark.parametrize(("first", "then"), [("Budget", "Hiring"), ("Hiring", "Budget")])
def test_another_choice_after_the_reminder_names_the_new_one(day, first: str, then: str) -> None:
    day.events = two_at_once()
    day.now = BOUNDARY - timedelta(minutes=8)
    day.choose(first)
    assert day.told(-8, -4.5) == [(-5, f"Meeting starts soon: {first}")]
    day.choose(then)
    assert day.told(-4, 24) == [(-4, f"Meeting starts soon: {then}")]


@pytest.mark.parametrize("chosen", ["Budget", "Hiring"])
def test_a_choice_before_the_notice_of_both_is_shown_loses_nothing(day, chosen: str) -> None:
    day.events, day.now = two_at_once(), BOUNDARY - timedelta(minutes=5)
    day.looks()  # recorded, and no browser has fetched it yet
    day.choose(chosen)
    assert day.told(-4.5, 24) == [(-4.5, "Meeting starts soon: Budget and Hiring")]


@pytest.mark.parametrize("known", ["Budget", "Hiring"])
def test_a_second_meeting_accepted_after_the_reminder_is_named_too(day, known: str) -> None:
    both = two_at_once()
    day.events = [event for event in both if event.title == known]
    assert day.told(-8, -4.5) == [(-5, f"Meeting starts soon: {known}")]
    day.events = both
    assert day.told(-4, 24) == [(-4, "Meeting starts soon: Budget and Hiring")]


def and_a_third(title: str) -> Event:
    return _meeting(title, 0, 30).model_copy(update={"conference_url": "https://meet.example.com/t"})


@pytest.mark.parametrize("third", ["Audit", "Travel"])
def test_a_third_meeting_accepted_after_the_reminder_is_named_too(day, third: str) -> None:
    day.events = two_at_once()
    assert day.told(-8, -4.5) == [(-5, "Meeting starts soon: Budget and Hiring")]
    day.events = [*day.events, and_a_third(third)]
    ((minute, said),) = day.told(-4, 24)
    assert (minute, sorted(re.findall(r"Audit|Budget|Hiring|Travel", said))) == (
        -4,
        sorted(["Budget", "Hiring", third]),
    )


def test_a_third_meeting_in_place_of_the_second_is_named_too(day) -> None:
    day.events = two_at_once()
    assert day.told(-8, -4.5) == [(-5, "Meeting starts soon: Budget and Hiring")]
    day.events = [*taken_away(day.events, "Hiring", "gone"), and_a_third("Travel")]
    assert day.told(-4, 24) == [(-4, "Meeting starts soon: Budget and Travel")]


@pytest.mark.parametrize("left", ["Budget", "Hiring"])
def test_the_one_left_of_two_already_named_is_not_said_again(day, left: str) -> None:
    day.events = two_at_once()
    assert day.told(-8, -4.5) == [(-5, "Meeting starts soon: Budget and Hiring")]
    day.events = [event for event in day.events if event.title == left]
    assert day.told(-4, 24) == []


@pytest.mark.parametrize(("first", "then"), [("Budget", "Hiring"), ("Hiring", "Budget")])
def test_a_reminder_nobody_has_seen_outlasts_a_choice_and_back(day, first: str, then: str) -> None:
    day.events, day.now = two_at_once(), BOUNDARY - timedelta(minutes=8)
    day.choose(first)
    for minute, title in ((-5, None), (-4.5, then), (-4, first)):
        day.now = BOUNDARY + timedelta(minutes=minute)
        if title is not None:
            day.choose(title)
        day.looks()  # and no browser fetches what it records
    assert day.told(-3.5, 24) == [(-3.5, f"Meeting starts soon: {first}")]


def test_a_reminder_nobody_has_seen_outlasts_on_my_way_and_back(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    for minute, act in ((-5, None), (-4.5, "onmyway"), (-4, "back")):
        day.now = BOUNDARY + timedelta(minutes=minute)
        if act is not None:
            day.card(act)
        day.looks()
    assert day.told(-3.5, 0) == [(-3.5, START)]


@pytest.mark.parametrize("act", ["onmyway", "join", "skip"])
def test_a_pause_over_the_start_of_an_answered_meeting_brings_no_late_notice(day, act: str) -> None:
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-9, -8) == []
    day.card(act)
    assert day.told(-8, -6) == []
    assert day.told(3, 9) == []


def test_a_pause_over_the_start_of_two_names_only_the_chosen_one(day) -> None:
    day.events = two_at_once()
    assert day.told(-9, -8) == []
    day.choose("Hiring")
    assert day.told(-8, -6) == []
    assert day.told(3, 9) == [(3, LATE)]


def test_a_pause_over_the_start_of_a_card_nobody_pressed_is_still_said(day) -> None:
    day.events = [_meeting("next", 0, 30)]
    assert day.told(-9, -6) == []
    assert day.told(3, 9) == [(3, LATE)]


def test_a_card_hz_itself_marked_as_missed_is_no_answer(day) -> None:
    day.events, day.now = [_meeting("next", 0, 30)], BOUNDARY - timedelta(minutes=1)
    day.card("mute")  # no answer either
    assert day.told(-1, 5.5, app=(-1, 5.5)) == []
    assert day.shown()["done"]["kind"] == "missed"
    day.events = [_meeting("next", 14, 44)]  # moved, and the app was quit
    assert day.told(8.5, 14) == [(9, START)]


def test_a_private_one_of_two_keeps_its_title(day) -> None:
    secret = _meeting("Salary round", 0, 45).model_copy(update={"private": True})
    day.events = [_meeting("Budget", 0, 30), secret]
    ((_, said),) = day.told(-5, 0)
    assert "Budget" in said
    assert "Salary" not in said


@pytest.mark.parametrize("kind", ["focus_time", "out_of_office"])
def test_focus_time_and_out_of_office_are_no_meetings(day, kind: str) -> None:
    block = Event(id="b", title="Block", start=BOUNDARY, end=BOUNDARY + timedelta(minutes=30), kind=kind)
    day.events, day.now = [block], BOUNDARY - timedelta(minutes=5)
    answer = day.client.get(READ, headers=day.widget).json()
    assert (answer["object"], answer["coming"]) == (None, None)
    day.slept -= 3600
    assert day.told(-5, 29) == []


def test_a_longer_outage_is_said_with_only_a_browser_too(day, monkeypatch) -> None:
    monkeypatch.setattr(_reminder_reads, "online", lambda: True)
    day.events = [_meeting("next", 0, 30)]
    day.told(-40, -39)
    day.unreadable = True
    said = [line for _, line in day.told(-38, 0)]
    assert len(said) == 2
    assert "can't be read since" in said[0]
    assert said[1].startswith(START)


@pytest.mark.parametrize("reminders", [False, True])
def test_without_a_calendar_nothing_shows_and_the_background_service_has_no_more_to_do(
    make_kernel, monkeypatch, settings, reminders: bool
) -> None:
    kernel = make_kernel(builtins=True, config=Config(files=(), data={}))
    kernel.bind(Notifications, NotifyService(settings, NotifySettings(calendar=reminders, native=False), {}))
    read = countdown(kernel)
    assert read is not None
    assert (read.object, read.coming, read.overlap, read.invitation) == (None, None, None, None)
    done = kernel.call(org.calendar_reminders)
    assert isinstance(done, JobInactive if reminders else NothingDue)  # as with the countdown switched off
    own_file("attention_countdown = false")
    assert kernel.call(org.calendar_reminders) == done
