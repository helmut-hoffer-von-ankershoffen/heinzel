"""An elapsed-time alert is bound to the local person's own request, even across a restart."""

import json
from datetime import timedelta

import pytest

from heinzel import Notifications, SessionEvent
from heinzel.modules.heinzel import _alert_timer
from heinzel.modules.heinzel._alert_timer import timer_reply
from heinzel.modules.heinzel._alerts import Alerts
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
    desk.alerts.answer([alert.alert_id], "got-it")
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
