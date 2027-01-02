"""An elapsed-time alert is bound to the local person's own request, even across a restart."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from heinzel import HeinzelError, Notifications, SessionEvent
from heinzel.modules.heinzel import _alert_timer
from heinzel.modules.heinzel._alert_controls import AlertScreenOptions
from heinzel.modules.heinzel._alert_timer import timer_reply
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._own_tools import OwnTools
from heinzel.modules.system.notify import NotifySettings
from heinzel.modules.system.notify._push_payload import payload
from tests.unit.modules.heinzel_alert_test import NOON, desk
from tests.unit.modules.heinzel_own_end_test import answers, writes
from tests.unit.modules.heinzel_owner_cases_test import world

__all__ = ["desk", "world"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FOCUS = "I want you to alert me in 90 minutes that my focus time is up."


def say(desk, words=FOCUS, *, turn="test-turn", key="message-1", **fields):
    accepted = SessionEvent(
        seq=1, ts=NOON, prev=None, kind="message.accepted", key=key, data={"origin": "web-device"} | fields
    )
    return timer_reply(
        desk.house.kernel, desk.house.crud, desk.helmi, turn, accepted=accepted, text=words, now=desk.now
    )


def test_one_focus_timer_for_one_request_restarts_and_snoozes(desk):
    assert "alert at" in say(desk)
    desk.later(minutes=12)
    assert "alert at" in say(desk)
    assert len(desk.alerts.allowed(desk.helmi)) == 1
    assert desk.alerts.up().next == NOON + timedelta(minutes=90)
    desk.later(minutes=77, seconds=59)
    assert desk.alerts.come_back() == 0
    assert not desk.lines()
    assert not desk.notices.recent()
    desk.later(seconds=1)
    desk.alerts = Alerts(desk.house.kernel, desk.house.crud, clock=lambda: desk.now)
    assert desk.alerts.come_back() == 1
    assert desk.alerts.come_back() == 0
    assert desk.lines() == ["my focus time is up"]
    [notice] = desk.notices.recent()
    assert notice.where == "both"
    words = json.loads(payload(notice, notice.route, desk.now))
    assert "focus" not in str(words)
    assert words["important"]
    assert words["actions"] == []
    [alert] = desk.alerts.up().up
    assert alert.route == f"/heinzel?chat={desk.helmi}"
    desk.alerts.answer([alert.alert_id], "later")
    desk.later(minutes=9)
    assert not desk.lines()
    desk.later(minutes=1)
    assert desk.alerts.come_back() == 1
    assert desk.lines() == ["my focus time is up"]
    [back] = desk.alerts.up().up
    assert back.alert_id != alert.alert_id
    with pytest.raises(HeinzelError, match="changed"):
        desk.alerts.answer([alert.alert_id], "got-it")
    assert desk.alerts.up().up == [back]
    desk.alerts.answer([back.alert_id], "got-it")
    with pytest.raises(HeinzelError, match="changed"):
        desk.alerts.answer([back.alert_id], "open")
    assert not desk.alerts.allowed(desk.helmi)
    assert not desk.lines()


def test_timer_in_a_real_chat_uses_no_follow_up_model_call(world, desk, monkeypatch):
    world.services[Notifications] = desk.notices
    writes(world, "Hello")

    class Clock(_alert_timer.datetime):
        @classmethod
        def now(cls, tz=None):
            return world.now.astimezone(tz)

    monkeypatch.setattr(_alert_timer, "datetime", Clock)
    monkeypatch.setattr(world, "model", lambda *_args, **_kwargs: pytest.fail("No model needed for a timer"))
    writes(world, FOCUS)
    assert "alert at" in answers(world)[-1]
    pending = Alerts(world.kernel, world.crud, clock=lambda: world.now)
    assert pending.up().next == world.now + timedelta(minutes=90)
    writes(world, "Cancel my timer")
    assert "cancelled" in answers(world)[-1]
    assert not pending.allowed(world.session)
    assert pending.up().next is None


def test_cancel_is_final_and_a_revoked_timer_does_not_send(desk):
    assert "Hinweis" in say(desk, "Alarmiere mich in 90 Minuten, dass die Fokuszeit vorbei ist")
    assert "gestoppt" in say(desk, "Stoppe den Timer", turn="stop")
    assert "couldn't confirm" in say(desk)
    assert not desk.alerts.allowed(desk.helmi)
    say(desk, turn="next")
    [right] = desk.alerts.rights(desk.helmi).rights
    desk.alerts.end_right(desk.helmi, right.right_id)
    desk.later(minutes=91)
    assert desk.alerts.come_back() == 0
    assert not desk.lines()
    assert not desk.notices.recent()


@pytest.mark.parametrize(
    "fields",
    [
        {"origin": "api-bearer"},
        {"origin": "cli"},
        {"origin": "agent"},
        {"through": "peer"},
        {"sent_by": "another"},
        {"key": "message-link-1"},
        {"key": "message-share-1"},
        {"key": "message-run-auto"},
    ],
)
def test_only_the_person_here_can_order_a_timer(desk, fields):
    assert say(desk, **fields) is None
    assert not desk.alerts.allowed(desk.helmi)


@pytest.mark.parametrize(
    "words",
    [
        "Do not alert me in 90 minutes",
        "She says alert me in 90 minutes",
        "Alert me in 90 minutes?",
        "Alert me in 0 minutes",
        "Alert me in 90 minutes every day",
        "> Alert me in 90 minutes",
        '"Alert me in 90 minutes"',
        "Alert me in 90 minutes that I should go.\nCancel my timer",
    ],
)
def test_no_speculative_timers(desk, words):
    assert say(desk, words) is None
    assert not desk.alerts.allowed(desk.helmi)


def test_timer_cannot_be_fired_by_a_caller_or_when_disabled(desk, monkeypatch):
    say(desk)
    [right] = desk.alerts.allowed(desk.helmi)
    assert desk.alert(key=right.key) == "no right"
    monkeypatch.setattr(desk.notices, "_refresh_settings", lambda: NotifySettings(enabled=False))
    assert "Timer not set" in say(desk, turn="off")
    desk.later(minutes=91)
    assert desk.alerts.come_back() == 0
    assert not desk.lines()
    assert not desk.notices.recent()


def test_late_start_never_shifts_the_deadline_and_a_stale_alarm_does_not_fire(desk):
    assert "24 hours" in say(desk, "Start a timer for 25 hours")
    say(desk)
    desk.later(hours=26)
    assert "already passed" in say(desk)
    assert desk.alerts.come_back() == 0
    assert not desk.alerts.allowed(desk.helmi)
    assert not desk.notices.recent()


@pytest.mark.parametrize("settings", [{"enabled": False}, {"quiet": True}])
def test_snoozed_timer_needs_current_permission(desk, monkeypatch, settings):
    say(desk)
    desk.later(minutes=90)
    desk.alerts.come_back()
    [alert] = desk.alerts.up().up
    desk.alerts.answer([alert.alert_id], "later")
    monkeypatch.setattr(desk.notices, "_refresh_settings", lambda: NotifySettings.model_validate(settings))
    assert "Timer not set" in say(desk, "Alert me in 120 minutes", turn="other")
    desk.later(minutes=10)
    assert not desk.lines()
    assert desk.alerts.come_back() == 0
    assert not desk.lines()
    assert not desk.alerts.allowed(desk.helmi)


def test_temporary_settings_failure_preserves_the_deadline_and_deduplicates(desk, monkeypatch):
    say(desk)
    desk.later(minutes=90)

    def unavailable():
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(desk.notices, "_refresh_settings", unavailable)
        assert desk.alerts.come_back() == 0
        assert not desk.lines()
        assert not desk.notices.recent()
    desk.later(minutes=1)
    assert desk.alerts.come_back() == 1
    assert desk.alerts.come_back() == 0
    assert len(desk.notices.recent()) == 1


def test_a_write_after_expiry_keeps_the_cleanup_record(desk):
    say(desk)
    desk.later(hours=26)
    desk.allow()
    desk.alert()
    assert desk.alerts.come_back() == 0
    assert [r.key for r in desk.alerts.allowed(desk.helmi)] == ["topic:mood"]


def test_cancel_between_retry_and_grant_cannot_be_overwritten(desk, monkeypatch):
    say(desk)
    [right] = desk.alerts.rights(desk.helmi).rights
    original = Alerts.allow

    def interleaved(own, *args, **kwargs):
        desk.alerts.end_right(desk.helmi, right.right_id)
        return original(own, *args, **kwargs)

    monkeypatch.setattr(Alerts, "allow", interleaved)
    assert "couldn't confirm" in say(desk)
    desk.later(minutes=90)
    assert desk.alerts.come_back() == 0
    assert not desk.alerts.allowed(desk.helmi)
    assert not desk.notices.recent()


def test_heinzel_configures_an_authorized_timer_only_in_its_chat(desk):
    assert "alert at" in say(desk)
    args = (desk.house.crud, desk.helmi, desk.house.kernel)
    tools = OwnTools(*args, words="Customize my timer")
    list_screens = {"do": "screen"}
    entry, kind, *_ = tools.dispatch("wake_me", list_screens).split()
    assert kind == "Timer"
    select = {
        "do": "screen",
        "entry": entry,
        "screen": {"detail": "Stretch\u202e now", "show_open": False, "choose_snooze": True},
    }
    for other in (
        OwnTools(*args),
        OwnTools(*args, words="change", heard=lambda: True),
        OwnTools(*args, words="change", of="own-run"),
    ):
        with pytest.raises(HeinzelError):
            other.dispatch("wake_me", select)
    for bad in ({"action": "open-url"}, {"detail": "x" * 161}, {"show_open": "true"}):
        with pytest.raises(ValidationError):
            tools.dispatch("wake_me", select | {"screen": bad})
    with pytest.raises(HeinzelError):
        tools.dispatch("wake_me", select | {"entry": "another-right"})
    assert tools.dispatch("wake_me", select) == "Alert screen updated."
    with pytest.raises(HeinzelError):
        tools.dispatch("wake_me", select | {"screen": {}})
    desk.later(minutes=90)
    desk.alerts.come_back()
    [view] = desk.alerts.up().up
    assert view.screen.detail == "Stretch now"
    assert not view.screen.show_open
    assert view.screen.choose_snooze
    assert "Stretch" not in str(payload(desk.notices.recent()[0], view.route, desk.now))
    desk.alerts.answer([view.alert_id], "later", 5)
    assert desk.alerts.up().next == desk.now + timedelta(minutes=5)
    desk.later(minutes=5)
    desk.alerts.come_back()
    [again] = desk.alerts.up().up
    assert again.alert_id != view.alert_id
    with pytest.raises(HeinzelError):
        desk.alerts.answer([view.alert_id], "later", 30)
    for answer, minutes in (("got-it", 5), ("later", 180)):
        with pytest.raises(HeinzelError):
            desk.alerts.answer([again.alert_id], answer, minutes)
    assert desk.alerts.up().up == [again]
    desk.alerts.answer([again.alert_id], "got-it")
    assert not desk.alerts.allowed(desk.helmi)
    assert tools.dispatch("wake_me", list_screens) == "No authorized alerts or timers."


def test_custom_alert_cannot_snooze_a_replacement_or_change_what_was_granted(desk):
    desk.allow(at_night=False, with_sound=False)
    desk.alert()
    [original] = desk.alerts.up().up
    tools = OwnTools(desk.house.crud, desk.helmi, desk.house.kernel, words="Customize my alert")
    listed = tools.dispatch("wake_me", {"do": "screen"}).split()[0]
    tools.dispatch("wake_me", {"do": "screen", "entry": listed, "screen": {"detail": "A note"}})
    [view] = desk.alerts.up().up
    [right] = desk.alerts.allowed(desk.helmi)
    assert right.awake_until is None
    assert not right.at_night
    assert not right.with_sound
    with pytest.raises(HeinzelError):
        desk.alerts.answer([original.alert_id], "got-it")
    with pytest.raises(HeinzelError):
        desk.alerts.answer([view.alert_id], "later", 15)
    desk.alert(line="changed")
    with pytest.raises(HeinzelError):
        desk.alerts.answer([view.alert_id], "open")
    assert desk.lines() == ["changed"]
    desk.alerts.end(desk.helmi, original.key)
    desk.allow()
    with pytest.raises(HeinzelError):
        tools.dispatch("wake_me", {"do": "screen", "entry": listed, "screen": {"choose_snooze": True}})
    assert desk.alerts.allowed(desk.helmi)[0].screen is None


def test_the_model_can_find_and_customize_an_existing_alert_in_a_chat(world):
    writes(world, "Hello")
    alerts = Alerts(world.kernel, world.crud, clock=lambda: world.now)
    alerts.allow(world.session, "topic:focus", "Focus", watched=True, stranger=False)
    world.steps = [("wake_me", {"do": "screen"})]
    writes(world, "Which of my alerts can you customize?")
    [listing] = alerts.screen_entries(world.session)
    assert listing in world.heard
    entry = listing.split()[0]
    world.steps = [("wake_me", {"do": "screen", "entry": entry, "screen": {"detail": "Stretch now"}})]
    writes(world, "Show Stretch now on my alert.")
    assert "Alert screen updated" in world.heard
    assert alerts.allowed(world.session)[0].screen.detail == "Stretch now"


@pytest.mark.parametrize("changed", ["topic:focus", "topic:other"])
def test_open_checks_its_target_and_displayed_siblings_before_acting(desk, changed):
    for key in ("topic:focus", "topic:other"):
        desk.allow(key)
        desk.alert(key)
    before = {item.key: item.alert_id for item in desk.alerts.up().up}
    desk.alert(changed, line="Updated")
    with pytest.raises(HeinzelError, match="changed"):
        desk.alerts.answer([before["topic:focus"]], "open", also_later=[before["topic:other"]])
    after = {item.key: item.alert_id for item in desk.alerts.up().up}
    assert after.keys() == before.keys()
    assert after[changed] != before[changed]
    assert not desk.alerts.answer([after["topic:focus"]], "open", also_later=[after["topic:other"]]).up
    desk.later(minutes=10)
    assert [item.key for item in desk.alerts.up().up] == ["topic:other"]


def test_press_a_custom_counter_without_ending_the_timer_or_replaying_a_press(desk):
    assert "alert at" in say(desk)
    tools = OwnTools(desk.house.crud, desk.helmi, desk.house.kernel, words="Count each glass on my alert")
    entry = tools.dispatch("wake_me", {"do": "screen"}).split()[0]
    counter = {
        "label": "Glasses",
        "start": 2,
        "buttons": [
            {"label": "Drink", "by": 1},
            {"label": "Undo", "by": -1},
            {"label": "Reset", "mode": "set", "by": 0},
        ],
    }
    change = {"do": "screen", "entry": entry}
    for bad in [
        counter | {"label": " "},
        counter | {"buttons": []},
        counter | {"buttons": [counter["buttons"][0]] * 2},
        counter | {"start": True},
        counter | {"buttons": [{"label": "More", "by": 1, "url": "https://example.invalid"}]},
        counter | {"buttons": [{"label": "More", "by": 1, "mode": "call"}]},
    ]:
        with pytest.raises(ValidationError):
            tools.dispatch("wake_me", change | {"screen": {"counters": [bad]}})
    tools.dispatch(
        "wake_me",
        change
        | {"screen": {"counters": [counter, {"label": "At limit", "start": 1000000, "buttons": counter["buttons"]}]}},
    )
    desk.later(minutes=90)
    desk.alerts.come_back()
    [first] = desk.alerts.up().up
    assert first.counts.values == [2, 1000000]
    assert "Glasses" not in str(payload(desk.notices.recent()[0], first.route, desk.now))
    press = desk.alerts.press
    for indices in [(0, 3), (2, 0), (-1, 0), (0, -1), (1, 0)]:
        with pytest.raises(HeinzelError):
            press(first.alert_id, *indices, 0)
    [after] = press(first.alert_id, 0, 0, 0).up
    assert after.counts.values == [3, 1000000]
    assert after.notice == first.notice
    with pytest.raises(HeinzelError):
        press(first.alert_id, 0, 0, 0)
    assert press(first.alert_id, 0, 1, 1).up[0].counts.values[0] == 2
    with pytest.raises(HeinzelError):
        press(first.alert_id, 0, 0, 0)
    assert press(first.alert_id, 0, 2, 2).up[0].counts.values[0] == 0
    desk.alerts.answer([first.alert_id], "later")
    [right] = desk.alerts.rights(desk.helmi).rights
    desk.alerts.sound(desk.helmi, right.right_id, on=not right.with_sound)
    desk.later(minutes=10)
    desk.alerts.come_back()
    [again] = desk.alerts.up().up
    assert again.counts.values == [0, 1000000]
    with pytest.raises(HeinzelError):
        press(first.alert_id, 0, 0, 3)
    assert press(again.alert_id, 0, 0, 3).up[0].counts.values[0] == 1
    desk.alerts.answer([again.alert_id], "got-it")
    with pytest.raises(HeinzelError):
        press(again.alert_id, 0, 0, 4)


def test_html_report_from_chat_appears_at_the_timer_deadline(world, desk, monkeypatch):
    world.services[Notifications] = desk.notices
    writes(world, "Hello")

    class Clock(_alert_timer.datetime):
        @classmethod
        def now(cls, tz=None):
            return world.now.astimezone(tz)

    monkeypatch.setattr(_alert_timer, "datetime", Clock)
    writes(world, FOCUS)
    alerts = Alerts(world.kernel, world.crud, clock=lambda: world.now)
    deadline = alerts.up().next
    assert deadline == world.now + timedelta(minutes=90)
    entry = alerts.screen_entries(world.session)[0].split()[0]
    html = (Path(__file__).parents[3] / "apple/tests/fixtures/alert-report.html").read_text()
    world.steps = [
        (
            "wake_me",
            {
                "do": "screen",
                "entry": entry,
                "screen": {
                    "html": html,
                    "detail": "45 focus minutes",
                    "counters": [{"label": "Sessions", "buttons": [{"label": "Completed", "by": 1}]}],
                },
            },
        )
    ]
    writes(world, "Add my focus chart, picture and totals to the timer.")
    assert "Alert screen updated" in world.heard
    assert not alerts.up().up
    world.now = desk.now = deadline
    assert alerts.come_back() == 1
    [view] = alerts.up().up
    assert view.screen.detail == "45 focus minutes"
    [pressed] = alerts.press(view.alert_id, 0, 0, view.counts.version).up
    assert pressed.counts.values == [1]
    assert pressed.screen.html == view.screen.html
    assert all(part in view.screen.html for part in ("<table>", "<svg", "<img", "data:image/png;base64,"))
    [notice] = desk.notices.recent()
    assert "Session totals" not in notice.model_dump_json()
    assert "Session totals" not in str(payload(notice, view.route, deadline))
    assert "Session totals" not in str([e.data for e in world.crud.repository.control_read(world.session).events])
    alerts.answer([view.alert_id], "got-it")
    assert not alerts.up().up


@pytest.mark.parametrize(
    "html",
    [
        "<script></script>",
        "<form></form>",
        "<meta>",
        "<iframe></iframe>",
        "<section>status</input>",
        "<div>status</body>",
        "<untrusted-data-x>status</untrusted-data-x>",
        '<a href="https://example.invalid">Go</a>',
        '<img src="https://example.invalid/photo.png">',
        '<img src="file:///example.png">',
        '<img src="data:image/svg+xml;base64,AA==">',
        '<div style="background:url(example.png)">note</div>',
        '<style>@import "example.css";</style>',
        '<div onload="unused">note</div>',
        "<section>" * 33,
        "é" * 32769,
    ],
)
def test_alert_html_rejects_non_display_content(html):
    with pytest.raises(ValidationError):
        AlertScreenOptions(html=html)


def test_full_alert_document_has_the_same_safe_fragment_after_reload():
    source = '<!doctype html><html lang="en"><head><meta charset="utf-8"></head><body><p>Hi</p></body></html>'
    canonical = AlertScreenOptions(html=source).html
    assert canonical == "<div><p>Hi</p></div>"
    assert AlertScreenOptions(html=canonical).html == canonical
