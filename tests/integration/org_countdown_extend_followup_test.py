"""Extending the running meeting in the countdown also tells the next meeting on chat and moves your own meetings.

Both behind `[org.countdown]` switches, off by default (ADR 0185), and only after the person saw what goes out (ADR
0191). The follow-up runs in the background: the extend's answer never waits for it, and a chat or calendar failure
never changes that answer.
"""

import json
import logging
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from heinzel import (
    Config,
    DraftedMail,
    Event,
    EventCancellation,
    EventChange,
    EventDraft,
    FreeBusy,
    HeinzelError,
    MailContent,
    MailDraft,
    MailMessage,
    Module,
    Participant,
    PostedMessage,
    SentMail,
    Window,
)
from heinzel.modules import org
from heinzel.modules.org import _extend_run
from heinzel.modules.org._attention_service import FEATURE
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ACT = "/api/org/attention-web-act"
ME = "me@example.com"


OUTSIDE = 'No user ada@example.com for "Salary round" in Room Birke'
"""What a vendor's error may say: it belongs in no log, no notice and on no card."""


class RefusedError(HeinzelError):
    """What the test connectors raise."""

    def __init__(self) -> None:
        super().__init__(OUTSIDE)


class BrokenError(RuntimeError):
    """The same from a connector that breaks."""

    def __init__(self) -> None:
        super().__init__(OUTSIDE)


class Diary:
    """A writable test calendar: your standup ends in three minutes, Ada's design review starts then."""

    now = datetime.now(UTC).replace(microsecond=0)
    moved: ClassVar[list[tuple[str, EventChange]]] = []
    fails = False
    review_starts = 3
    review_is_mine = False
    review_has_a_twin = False
    standup: ClassVar[dict[str, object]] = {}
    answers: ClassVar[list[tuple[str, str]]] = []

    def events(self, window: Window) -> list[Event]:
        now = Diary.now
        guests = [
            {"email": ME, "response": "accepted"},
            {"email": "bo@example.com", "name": "Bo Secret", "response": "accepted"},
        ]
        found = [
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
                | Diary.standup
            ),
            Event.model_validate(
                {
                    "id": "review",
                    "title": "Design review",
                    "start": now + timedelta(minutes=Diary.review_starts),
                    "end": now + timedelta(minutes=33),
                    "organizer": {"email": ME if Diary.review_is_mine else "ada@example.com"},
                    "organized_by_user": Diary.review_is_mine,
                    "response": "accepted",
                    "attendees": [*guests, {"email": "ada@example.com", "response": "accepted"}],
                }
            ),
        ]
        twin = found[1].model_copy(update={"id": "twin", "title": "Zeta review"})
        return [*found, twin] if Diary.review_has_a_twin else found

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
        Diary.answers.append((event, response))
        found = self.events(Window(since=Diary.now, until=Diary.now))
        return next(one for one in found if one.id == event).model_copy(update={"response": response})


class Talk:
    """A test chat connector that only messages people."""

    unsupported = ("messages", "post", "notify_self", "ask_self")
    sent: ClassVar[list[tuple[str, str]]] = []
    fails = False
    unknown: ClassVar[set[str]] = set()

    def message_person(self, email: str, text: str) -> PostedMessage | None:
        if Talk.fails:
            raise RefusedError
        if email in Talk.unknown:
            return None
        Talk.sent.append((email, text))
        return PostedMessage(channel="D0123456", id="1.2")


class Post:
    """A test mailbox that sends."""

    sent: ClassVar[list[tuple[list[str], str]]] = []
    held: ClassVar[MailDraft | None] = None
    fails = False

    def messages(self, *_: object) -> list[MailMessage]:
        return []

    read = thread = draft = relabel = messages

    def create_draft(self, draft: MailDraft) -> DraftedMail:
        Post.held = draft
        message = MailMessage(id="m-1", sender=Participant(email=ME), subject=draft.subject, received_at=Diary.now)
        return DraftedMail(id="draft-1", content=MailContent(message=message, text=draft.text))

    def send_draft(self, draft: str, seen: str) -> SentMail:
        if Post.fails:
            raise RefusedError
        assert Post.held is not None
        Post.sent.append((list(Post.held.to), Post.held.text))
        return SentMail(id="sent-1")


def post() -> Module:
    module = Module("post", "Provides a mailbox for tests.")
    module.provides("mail", modes={"read", "write"})(Post)
    return module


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
    monkeypatch.setattr(Diary, "answers", [])
    monkeypatch.setattr(Talk, "sent", [])
    monkeypatch.setattr(Talk, "unknown", set())
    monkeypatch.setattr(Post, "sent", [])
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    kernel = make_kernel(
        builtins=True,
        diary=diary(),
        talk=talk(),
        post=post(),
        config=Config(files=(), data={"capabilities": {"calendar": "diary", "chat": "talk", "mail": "post"}}),
    )
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def switch(monkeypatch: pytest.MonkeyPatch, *, slack: bool, calendar: bool) -> None:
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_NOTIFY_SLACK", str(slack).lower())
    monkeypatch.setenv("HZ_ORG_COUNTDOWN__EXTEND_UPDATES_CALENDAR", str(calendar).lower())


def without_slack(monkeypatch: pytest.MonkeyPatch) -> None:
    """No chat connector is connected, whoever asks."""
    for module in (org, _extend_run):
        monkeypatch.setattr(module, "sender", lambda _: None)


def act(
    client: TestClient, started: list[threading.Thread], target: str | None = None, **fields: object
) -> dict[str, object]:
    """One act on the countdown, or on the one of several meetings with the title `target`."""
    cards = client.get("/api/org/meetings", headers=AUTH).json()
    options = [option for option in (cards["overlap"] or {"options": []})["options"] if option["title"] == target]
    countdown = options[0] if target is not None else cards["countdown"]
    if target is not None and fields.get("act") == "late":
        fields["minutes"] = countdown["late"]
    request = {"id": countdown["id"], "rev": countdown["rev"], **fields}
    answer = client.post(ACT, headers=AUTH, json={"body": json.dumps(request)}).json()
    for thread in started:
        thread.join(timeout=scaled(10))
    return answer


def extend(client: TestClient, started: list[threading.Thread], minutes: int = 10) -> dict[str, object]:
    """Stay longer, and approve what hz shows first where it does anything for others."""
    answer = act(client, started, act="extend", minutes=minutes)
    body = answer["body"]
    assert isinstance(body, dict)
    if "draft" not in body:
        return answer
    assert (Talk.sent, Diary.moved) == ([], []), "nothing goes out before the person saw it"
    return {**act(client, started, act="approve", draft=body["draft"]["id"]), "shown": body["draft"]["text"]}


def test_with_the_switches_on_the_plain_case_goes_out_at_once_and_the_display_says_so(client, started, monkeypatch):
    switch(monkeypatch, slack=True, calendar=True)

    answer = extend(client, started)

    assert answer["status"] == 200
    assert "shown" not in answer, "the switches are the standing yes"
    text = "I'm running 10 min late for Design review."
    body = answer["body"]
    assert isinstance(body, dict)
    lines = str(body["object"]["followed"]).splitlines()
    assert lines[0] == f'Slack, else mail, to the organiser: "{text}"'
    assert lines[1].startswith("Standup ends at ")
    assert Talk.sent == [("ada@example.com", text)]
    assert [(event, change.end, change.start) for event, change in Diary.moved] == [
        ("standup_20261208", Diary.now + timedelta(minutes=13), None)
    ]  # the occurrence you organize; Ada's review is hers


def test_the_price_says_what_goes_out_at_once_before_the_click(client, started, monkeypatch):
    """Never "Nobody is told" above a button that tells someone."""
    switch(monkeypatch, slack=True, calendar=True)
    before = act(client, started, act="mute", on=False)["body"]["object"]
    said = {price["minutes"]: price["says"] for price in before["prices"]}
    assert [choice["tells"] for choice in before["choices"] if choice["act"] == "extend"] == [False]

    answer = extend(client, started)

    assert said[10] == answer["body"]["object"]["followed"], "what was announced is what went out"
    assert said[5] != said[10]


def test_the_price_leaves_a_preview_to_say_it(client, started, monkeypatch):
    switch(monkeypatch, slack=False, calendar=False)
    item = act(client, started, act="mute", on=False)["body"]["object"]
    assert {price["says"] for price in item["prices"]} == {""}
    assert [choice["tells"] for choice in item["choices"] if choice["act"] == "extend"] == [True]


def test_with_the_switches_off_extending_only_shows_the_mail(client, started, monkeypatch):
    switch(monkeypatch, slack=False, calendar=False)

    answer = act(client, started, act="extend", minutes=10)

    assert answer["status"] == 200
    assert Post.sent == []
    assert Talk.sent == []
    assert Diary.moved == []


def test_a_meeting_set_aside_hears_nothing_and_stays_where_it_is(client, started, monkeypatch):
    """You stay in Standup; Design review, which you organize here, is not where you go."""
    switch(monkeypatch, slack=True, calendar=True)
    monkeypatch.setattr(Diary, "review_starts", 1)
    monkeypatch.setattr(Diary, "review_is_mine", True)
    assert act(client, started, act="stay")["status"] == 200

    answer = extend(client, started)

    assert "Design review" not in str(answer["body"]["object"]["followed"])
    assert Talk.sent == []
    assert [event for event, _ in Diary.moved] == ["standup_20261208"]


def test_a_meeting_that_has_begun_hears_nothing_from_a_stay_longer(client, started, monkeypatch):
    switch(monkeypatch, slack=True, calendar=True)
    monkeypatch.setattr(Diary, "review_starts", -1)

    extend(client, started)

    assert Talk.sent == []


LATE = "I'm running 10 min late for Design review."


@pytest.mark.parametrize(
    ("slack", "way"),
    [("knows her", "Slack"), ("knows her not", "Mail"), ("fails", None)],
)
def test_one_person_gets_one_message_and_the_display_names_its_way(client, started, monkeypatch, slack, way):
    switch(monkeypatch, slack=True, calendar=False)
    monkeypatch.setattr(Talk, "unknown", {"ada@example.com"} if slack == "knows her not" else set())
    monkeypatch.setattr(Talk, "fails", slack == "fails")

    answer = extend(client, started)

    assert "shown" not in answer
    assert Talk.sent == ([("ada@example.com", LATE)] if way == "Slack" else [])
    assert Post.sent == ([(["ada@example.com"], LATE)] if way == "Mail" else []), (
        "never both, nor beside a failed Slack"
    )
    again = act(client, started, act="mute", on=True)["body"]
    assert isinstance(again, dict)
    line = None if way is None else f'{way}, to the organiser: "{LATE}"'
    assert (again["object"]["followed"] or None) == line


def test_with_the_switch_off_the_mail_is_shown_first(client, started, monkeypatch):
    switch(monkeypatch, slack=False, calendar=False)

    answer = extend(client, started)

    assert answer["shown"] == "I'll join Design review about 10 min late."
    assert (Talk.sent, len(Post.sent)) == ([], 1)


@pytest.mark.parametrize("unclear", ["review_is_mine", "review_has_a_twin"])
def test_where_it_is_not_plain_the_preview_comes_and_one_meeting_at_most_hears(client, started, monkeypatch, unclear):
    switch(monkeypatch, slack=True, calendar=True)
    monkeypatch.setattr(Diary, unclear, True)

    answer = extend(client, started)

    assert "Design review" in str(answer["shown"])
    assert len(Talk.sent) == 1
    assert len([event for event, _ in Diary.moved if event != "standup_20261208"]) <= 1


def test_what_was_shown_is_what_goes_out_or_it_is_shown_again(client, started, monkeypatch):
    switch(monkeypatch, slack=True, calendar=False)
    monkeypatch.setattr(Diary, "review_has_a_twin", True)
    body = act(client, started, act="extend", minutes=10)["body"]
    assert isinstance(body, dict)
    monkeypatch.setattr(Diary, "review_starts", 6)  # moved since the preview: another delay, and another text
    again = act(client, started, act="approve", draft=body["draft"]["id"])
    assert again["status"] == 502
    body = again["body"]
    assert isinstance(body, dict)
    assert "sent" in body
    assert body["draft"]["text"] != "", "the message as it would go out now"
    assert Talk.sent == []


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


@pytest.mark.parametrize("raised", [RefusedError, BrokenError])
def test_no_log_and_no_notice_repeats_what_a_vendor_said(client, started, monkeypatch, caplog, raised):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(sys.modules[__name__], "RefusedError", raised)
    notices: list[str] = []
    monkeypatch.setattr(_extend_run, "teller", lambda _: lambda title, line: notices.append(f"{title}: {line}"))
    switch(monkeypatch, slack=True, calendar=True)
    monkeypatch.setattr(Talk, "fails", True)
    monkeypatch.setattr(Diary, "fails", True)
    monkeypatch.setattr(Post, "fails", True)

    assert extend(client, started)["status"] == 200
    monkeypatch.setattr(Talk, "fails", False)
    monkeypatch.setattr(Talk, "unknown", {"ada@example.com"})
    assert extend(client, started)["status"] == 200

    assert [line.partition(":")[0] for line in notices] == [
        "Slack message not confirmed",
        "Calendar not updated",
        "Message not confirmed",
        "Calendar not updated",
    ]
    logged = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    assert logged.count(f"problem={raised.__name__}") > 0 or f"'{raised.__name__}'" in logged
    for secret in ("ada@example.com", "Salary round", "Room Birke"):
        assert secret not in logged + "".join(notices)


def test_a_follow_up_that_breaks_leaves_its_kind_in_the_log(client, started, monkeypatch, caplog):
    def broken(*_: object, **__: object) -> None:
        raise BrokenError

    monkeypatch.setattr(_extend_run, "plan", broken)
    switch(monkeypatch, slack=True, calendar=True)
    assert extend(client, started)["status"] == 200
    logged = caplog.text + "".join(str(record.__dict__) for record in caplog.records)
    assert "BrokenError" in logged
    assert "ada@example.com" not in logged


SECRET = ("Layoff plan", "Bo Secret", "bo@example.com", "Room Birke")
"""The running meeting's title, a guest of it and its room: nobody who gets a message may read them."""


@pytest.mark.parametrize("slack", ["on", "on, unknown", "on, not connected", "off"])
@pytest.mark.parametrize("step", ["extend", "late", "tell", "decline", "join late", "decline aside"])
def test_no_message_names_the_running_meeting_its_guests_or_its_room(client, started, monkeypatch, slack, step):
    monkeypatch.setattr(Diary, "standup", {"title": "Layoff plan", "private": True, "location": "Room Birke"})
    monkeypatch.setattr(Diary, "review_starts", 2)
    monkeypatch.setattr(Talk, "unknown", {"ada@example.com"} if slack == "on, unknown" else set())
    if slack == "on, not connected":
        without_slack(monkeypatch)
    switch(monkeypatch, slack=slack != "off", calendar=True)
    sent: list[str] = []

    def do(**fields: object) -> None:
        """One act and, where hz shows a text first, its approval; the text shown to others is searched too."""
        body = act(client, started, **fields)["body"]
        assert isinstance(body, dict)
        if "draft" in body:
            others = [
                line for line in body["draft"]["text"].splitlines() if " in the calendar, for its guests." not in line
            ]
            sent.extend([body["draft"]["subject"], *others])
            target = {"target": fields["target"]} if "target" in fields else {}
            act(client, started, act="approve", draft=body["draft"]["id"], **target)

    if step == "extend":
        do(act="extend", minutes=10)
    elif step in {"late", "decline"}:
        do(act=step, **({"minutes": 5} if step == "late" else {}))
    elif step == "tell":
        do(act="onmyway")
        do(act="tell")
    else:
        do(act="stay")
        do(act="late" if step == "join late" else "decline", target="Design review")
    sent += (
        [text for _, text in Talk.sent] + [text for _, text in Post.sent] + [str(change) for _, change in Diary.moved]
    )
    assert sent or step.startswith("decline"), "the path was walked"
    if step.startswith("decline"):
        assert Diary.answers == [("review", "declined")]
    assert not [(text, secret) for text in sent for secret in SECRET if secret in text]
    assert len(Talk.sent) + len(Post.sent) <= 1, "one message for one click"


@pytest.mark.parametrize("mine", [False, True])
def test_the_switch_without_a_connected_slack_is_one_mail_with_its_preview(client, started, monkeypatch, mine):
    switch(monkeypatch, slack=True, calendar=True)
    without_slack(monkeypatch)
    monkeypatch.setattr(Diary, "review_is_mine", mine)

    answer = extend(client, started)

    assert "shown" in answer
    assert len(Post.sent) == (0 if mine else 1), "a guest is told by the calendar, nobody twice"
    assert all(text in str(answer["shown"]) for _, text in Post.sent)
