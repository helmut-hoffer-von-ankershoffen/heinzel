"""A signed-in web session may do what a paired device's signed request does to the meeting countdown (ADR 0181).

The web path is an operation of the web head, so the head's own authentication, origin and host checks stand in front
of it; the paired device's signed route and its checks are untouched. The same serving code answers both.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, Event, FreeBusy, Module, Window
from heinzel.heads import api, mcp, web
from heinzel.heads._exposure import exposed
from heinzel.modules.org._attention_service import FEATURE
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ACT = "/api/org/attention-web-act"


class Diary:
    """A test-only calendar: a meeting with another guest that ends in three minutes."""

    now = datetime.now(UTC).replace(microsecond=0)  # fixed: a meeting that moves each read is a new countdown object
    reads = 0

    def events(self, window: Window) -> list[Event]:
        Diary.reads += 1
        now = Diary.now
        return [
            Event(
                id="1",
                title="Standup",
                start=now - timedelta(minutes=27),
                end=now + timedelta(minutes=3),
                attendees=[{"name": "Mira", "email": "mira@example.com", "response": "accepted"}],  # type: ignore[list-item]
            )
        ]

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []


def diary() -> Module:
    module = Module("diary", "Provides a calendar for tests.")
    module.provides("calendar", modes={"read"})(Diary)
    return module


@pytest.fixture
def client(make_kernel, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setattr(Diary, "now", datetime.now(UTC).replace(microsecond=0))
    monkeypatch.setattr(Diary, "reads", 0)
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path))
    kernel = make_kernel(
        builtins=True, diary=diary(), config=Config(files=(), data={"capabilities": {"calendar": "diary"}})
    )
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def say(client: TestClient, act: dict[str, object], headers: dict[str, str] | None = None):
    return client.post(ACT, headers=AUTH if headers is None else headers, json={"body": json.dumps(act)})


def test_a_web_session_mutes_the_countdown_and_the_meeting_answer_names_the_object(client, tmp_path):
    cards = client.get("/api/org/meetings", headers=AUTH).json()
    countdown = cards["countdown"]
    assert cards["first"]["kind"] == "now"
    assert {"ended", "extend"} <= set(cards["first"]["can"])
    assert countdown["muted"] is False

    answer = say(client, {"id": countdown["id"], "rev": countdown["rev"], "act": "mute", "on": True})

    assert answer.status_code == 200
    assert answer.json()["status"] == 200
    assert answer.json()["body"]["object"]["muted"] is True
    assert client.get("/api/org/meetings", headers=AUTH).json()["countdown"]["muted"] is True


def test_the_meetings_answer_comes_from_kept_reads_and_still_shows_an_act_at_once(client, monkeypatch):
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__INVITATIONS", "off")  # their own read runs in the background
    countdown = client.get("/api/org/meetings", headers=AUTH).json()["countdown"]
    read = Diary.reads
    assert read == 3  # the agenda, the week and the countdown's events, read side by side

    assert say(client, {"id": countdown["id"], "rev": countdown["rev"], "act": "mute", "on": True}).status_code == 200
    acted = Diary.reads
    assert client.get("/api/org/meetings", headers=AUTH).json()["countdown"]["muted"] is True
    assert Diary.reads == acted  # served from the kept reads: no calendar call while the menu bar waits


def test_a_stale_revision_is_refused_like_on_the_signed_path(client):
    countdown = client.get("/api/org/meetings", headers=AUTH).json()["countdown"]
    act = {"id": countdown["id"], "rev": countdown["rev"], "act": "mute", "on": True}
    assert say(client, act).json()["status"] == 200
    assert say(client, act).json()["status"] == 409  # a replay of the same revision changes nothing


def test_ending_the_meeting_is_recorded_as_a_web_session_act(client, tmp_path):
    countdown = client.get("/api/org/meetings", headers=AUTH).json()["countdown"]
    answer = say(client, {"id": countdown["id"], "rev": countdown["rev"], "act": "ended"})
    assert answer.json()["status"] == 200
    lines = (tmp_path / "calendar-reminders" / "attention-history.jsonl").read_text().splitlines()
    assert [json.loads(line)["via"] for line in lines] == ["web"]


def test_anonymous_and_foreign_origin_requests_are_refused(client):
    countdown = client.get("/api/org/meetings", headers=AUTH).json()["countdown"]
    act = {"id": countdown["id"], "rev": countdown["rev"], "act": "mute", "on": True}
    assert say(client, act, headers={}).status_code == 401
    assert say(client, act, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert say(client, act, headers={**AUTH, "Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/org/meetings", headers={}).status_code == 401
    assert client.get("/api/org/meetings", headers=AUTH).json()["countdown"]["muted"] is False


def test_the_web_act_is_for_the_web_head_alone(make_kernel):
    kernel = make_kernel(builtins=True)
    assert "org_attention_web_act" in {item.name for item in exposed(kernel, web.HEAD)}
    assert "org_attention_web_act" not in {item.name for item in exposed(kernel, api.HEAD)}
    assert "org_attention_web_act" not in {item.name for item in exposed(kernel, mcp.HEAD)}
    for head in (web.HEAD, api.HEAD, mcp.HEAD):  # the signed action stays reachable only through its own route
        assert "org_attention_act" not in {item.name for item in exposed(kernel, head)}
