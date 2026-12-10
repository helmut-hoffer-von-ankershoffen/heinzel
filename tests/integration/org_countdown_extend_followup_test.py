"""Extending the running meeting in the countdown also tells the next meeting on chat and moves your own meetings.

Both behind `[org.countdown]` switches, off by default (ADR 0185). The follow-up runs in the background: the extend's
answer never waits for it, and a chat or calendar failure never changes that answer.
"""

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from heinzel import (
    Config,
    Event,
    EventCancellation,
    EventChange,
    EventDraft,
    FreeBusy,
    HeinzelError,
    Module,
    PostedMessage,
    Window,
)
from heinzel.modules import org
from heinzel.modules.org._attention_service import FEATURE
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ACT = "/api/org/attention-web-act"
ME = "me@example.com"


class RefusedError(HeinzelError):
    """What the test connectors raise."""


class Diary:
    """A writable test calendar: your standup ends in three minutes, Ada's design review starts then."""

    now = datetime.now(UTC).replace(microsecond=0)
    moved: ClassVar[list[tuple[str, EventChange]]] = []
    fails = False

    def events(self, window: Window) -> list[Event]:
        now = Diary.now
        guests = [{"email": ME, "response": "accepted"}, {"email": "bo@example.com", "response": "accepted"}]
        return [
            Event.model_validate(
                {
                    "id": "standup_20261208",
                    "title": "Standup",
                    "start": now - timedelta(minutes=27),
                    "end": now + timedelta(minutes=3),
                    "organizer": {"email": ME},
                    "organized_by_user": True,
                    "response": "accepted",
                    "attendees": guests,
                }
            ),
            Event.model_validate(
                {
                    "id": "review",
                    "title": "Design review",
                    "start": now + timedelta(minutes=3),
                    "end": now + timedelta(minutes=33),
                    "organizer": {"email": "ada@example.com"},
                    "response": "accepted",
                    "attendees": [*guests, {"email": "ada@example.com", "response": "accepted"}],
                }
            ),
        ]

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []

    def create_event(self, event: EventDraft) -> Event:
        raise RefusedError

    def update_event(self, event: str, change: EventChange) -> Event:
        if Diary.fails:
            raise RefusedError
        Diary.moved.append((event, change))
        return self.events(Window(since=Diary.now, until=Diary.now))[0]

    def cancel_event(self, event: str, notify: bool) -> EventCancellation:
        raise RefusedError

    def respond(self, event: str, response: str) -> Event:
        raise RefusedError


class Talk:
    """A test chat connector that only messages people."""

    unsupported = ("messages", "post", "notify_self", "ask_self")
    sent: ClassVar[list[tuple[str, str]]] = []
    fails = False

    def message_person(self, email: str, text: str) -> PostedMessage | None:
        if Talk.fails:
            raise RefusedError
        Talk.sent.append((email, text))
        return PostedMessage(channel="D0123456", id="1.2")


def diary() -> Module:
    module = Module("diary", "Provides a calendar for tests.")
    module.provides("calendar", modes={"read", "write"})(Diary)
    return module


def talk() -> Module:
    module = Module("talk", "Provides a chat for tests.")
    module.provides("chat", modes={"read", "write"})(Talk)
    return module


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[threading.Thread]:
    """The follow-up threads started, to wait for them."""
    threads: list[threading.Thread] = []
    real = org.in_background
    monkeypatch.setattr(org, "in_background", lambda work: threads.append(real(work)) or threads[-1])
    return threads


@pytest.fixture
def client(make_kernel, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, started) -> TestClient:
    monkeypatch.setattr(Diary, "now", datetime.now(UTC).replace(microsecond=0))
    monkeypatch.setattr(Diary, "moved", [])
    monkeypatch.setattr(Talk, "sent", [])
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    kernel = make_kernel(
        builtins=True,
        diary=diary(),
        talk=talk(),
        config=Config(files=(), data={"capabilities": {"calendar": "diary", "chat": "talk"}}),
    )
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def switch(monkeypatch: pytest.MonkeyPatch, *, slack: bool, calendar: bool) -> None:
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", str(slack).lower())
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR", str(calendar).lower())


def extend(client: TestClient, started: list[threading.Thread]) -> dict[str, object]:
    cards = client.get("/api/org/meetings", headers=AUTH).json()
    countdown = cards["countdown"]
    assert "extend" in cards["first"]["can"], cards
    act = {"id": countdown["id"], "rev": countdown["rev"], "act": "extend", "minutes": 10}
    answer = client.post(ACT, headers=AUTH, json={"body": json.dumps(act)}).json()
    for thread in started:
        thread.join(timeout=scaled(10))
    return answer


def test_extending_tells_the_next_organizer_and_moves_only_your_own_meeting(client, started, monkeypatch):
    switch(monkeypatch, slack=True, calendar=True)

    answer = extend(client, started)

    assert answer["status"] == 200
    assert Talk.sent == [("ada@example.com", "I'm stuck in Standup, will be 10 min late for Design review.")]
    assert [(event, change.end, change.start) for event, change in Diary.moved] == [
        ("standup_20261208", Diary.now + timedelta(minutes=13), None)
    ]  # the occurrence you organize; Ada's review is hers


def test_with_the_switches_off_extending_tells_and_moves_nothing(client, started, monkeypatch):
    switch(monkeypatch, slack=False, calendar=False)

    assert extend(client, started)["status"] == 200
    assert Talk.sent == []
    assert Diary.moved == []


def test_a_chat_or_calendar_failure_doesnt_touch_the_extend(client, started, monkeypatch):
    switch(monkeypatch, slack=True, calendar=True)
    monkeypatch.setattr(Talk, "fails", True)
    monkeypatch.setattr(Diary, "fails", True)

    answer = extend(client, started)

    assert answer["status"] == 200
    body = answer["body"]
    assert isinstance(body, dict)
    assert body["object"]["target"] == int((Diary.now + timedelta(minutes=13)).timestamp())
    assert Talk.sent == []
    assert Diary.moved == []
