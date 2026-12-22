"""Which of the meeting countdown's steps are pushed and when: the app's steps and quiet rules, never early."""

import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import NoticeKind, Notifications
from heinzel.modules.org import _attention_service, _reminder_worker
from heinzel.services.core._attention import (
    AttentionRead,
    CountdownAlert,
    Current,
    Done,
    Next,
    Object,
    Speaker,
)
from heinzel.services.core._attention_alerts import alerts

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
TARGET = int(NOW.timestamp())
FIXTURE = Path(__file__).parents[3] / "apple/tests/fixtures/attention-alerts.json"


def item(mode: str = "free", **changes: object) -> Object:
    base = Object(
        id="a1b2c3d4e5f60718",
        rev=1,
        mode="free",
        target=TARGET,
        next_start=TARGET,
        current=Current(title="Roadmap sync"),
        next=Next(title="Supplier review"),
        speaker=Speaker(name="Mina"),
        told=False,
        muted=False,
        skip=False,
        quiet=False,
        done=None,
        can=["mute", "skip"],
    )
    return base.model_copy(update={"mode": mode, **changes})


def alert(offset: int = 0, name: str = "a1b2c3d4e5f60718", due: int = TARGET) -> CountdownAlert:
    return CountdownAlert(object=name, offset=offset, due=due, title="Mina", body="Secret line", sound="tap")


def test_the_alerts_are_the_ones_the_apple_probe_expects() -> None:
    for case in json.loads(FIXTURE.read_text(encoding="utf-8")):
        found = alerts(Object.model_validate(case["object"]))
        assert [
            {
                "identifier": f"heinzel.attention.{a.object}.{a.offset}",
                **a.model_dump(include={"due", "title", "body", "sound", "urgent"}),
            }
            for a in found
        ] == case["alerts"]


def test_free_steps_ring_as_the_phone_does() -> None:
    found = alerts(item())
    assert [(a.offset, a.due - TARGET, a.sound) for a in found] == [
        (-5, -300, "standard"),
        (-2, -120, "standard"),
        (-1, -60, "standard"),
        (0, 0, "tap"),
        (2, 120, "standard"),
    ]


def test_the_end_of_a_meeting_rings_at_zero() -> None:
    assert [(a.offset, a.sound, a.body) for a in alerts(item("meet-none"))] == [
        (-5, "tap", "5 minutes left. Decide, and who does what."),
        (-2, "tap", "2 minutes. Wrap up."),
        (0, "standard", "Time is up."),
    ]
    follow = alerts(item("meet-follow"))
    assert [(a.offset, a.sound) for a in follow] == [
        (-5, "tap"),
        (-2, "tap"),
        (-1, "tap"),
        (0, "standard"),
        (2, "tap"),
    ]


@pytest.mark.parametrize(
    "quiet",
    [
        item(muted=True),
        item(skip=True),
        item(quiet=True),
        item(done=Done(kind="joined", at=TARGET)),
        item("going"),
    ],
)
def test_nothing_for_a_muted_skipped_quiet_finished_or_silent_object(quiet: Object) -> None:
    assert alerts(quiet) == []


def test_without_system_notify_nothing_is_pushed() -> None:
    assert not Notifications().countdown_push_ready()
    assert Notifications().push_countdown(alert()) == 0


class Taker(Notifications):
    def __init__(self, ready: bool = True) -> None:
        self.ready = ready
        self.taken: list[int] = []

    def countdown_push_ready(self) -> bool:
        return self.ready

    def push_countdown(self, alert: CountdownAlert) -> int:
        self.taken.append(alert.offset)
        return 1


@pytest.mark.parametrize(
    ("seconds", "taken", "wait"),
    [(-310, [], 10), (-300, [-5], 30), (-250, [-5], 30), (-239, [], 30), (-125, [], 5), (0, [0], 30), (200, [], 30)],
)
def test_a_step_is_pushed_when_due_never_early_or_late(monkeypatch, seconds: int, taken: list[int], wait: int) -> None:
    monkeypatch.setattr(_attention_service, "countdown_enabled", lambda: True)
    monkeypatch.setattr(_attention_service, "serve_read", lambda *_: AttentionRead(object=item()))
    monkeypatch.setattr(_attention_service, "clock", lambda: NOW + timedelta(seconds=seconds))
    notifications = Taker()
    assert _attention_service.push_due(lambda: pytest.fail("not read here"), notifications) == timedelta(seconds=wait)
    assert notifications.taken == taken


@pytest.mark.parametrize(("flag", "ready"), [(False, True), (True, False)])
def test_the_calendar_is_not_read_while_nothing_could_be_pushed(monkeypatch, flag: bool, ready: bool) -> None:
    monkeypatch.setattr(_attention_service, "countdown_enabled", lambda: flag)
    monkeypatch.setattr(_attention_service, "serve_read", lambda *_: pytest.fail("read"))
    _attention_service.push_due(lambda: pytest.fail("read"), Taker(ready))


@pytest.mark.parametrize("broken", [False, True])
def test_the_reminder_task_asks_again_at_the_next_step_and_survives_a_failure(monkeypatch, broken: bool) -> None:
    def push() -> timedelta:
        if broken:
            raise OSError
        return timedelta(seconds=7)

    now = [0.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += _reminder_worker.LIFETIME

    class Off(Notifications):
        def enabled(self, kind: NoticeKind) -> bool:
            return False

    monkeypatch.setattr(_reminder_worker, "cycle", lambda *_, **__: timedelta(seconds=30))
    reads = _reminder_worker.WorkerReads(lambda: pytest.fail("not read"), nullcontext, countdown=push)
    _reminder_worker.run(reads, Off(), monotonic=lambda: now[0], sleep=sleep)
    assert slept == [30.0 if broken else 7.0]


@pytest.mark.parametrize("mode", ["free", "meet-follow", "meet-none"])
def test_a_notification_names_no_private_meeting(mode: str) -> None:
    """It stands on a locked screen; one the calendar does not mark private keeps its title."""
    private = item(
        mode, current=Current(title="Layoff plan", private=True), next=Next(title="Salary round", private=True)
    )
    said = " ".join(a.body for a in alerts(private))
    assert "Layoff" not in said
    assert "Salary" not in said
    assert ("Private meeting" in said) is (mode != "meet-none")
    if mode != "meet-none":
        named = item(mode, current=Current(title="Layoff plan", private=True))
        assert "Supplier review" in " ".join(a.body for a in alerts(named))
