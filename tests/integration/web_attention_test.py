"""The meeting countdown through the web head: widget credential to read, a device's signature to act."""

import fcntl
import hashlib
import json
import os
import threading
import time
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

from heinzel import (
    CalendarSource,
    Config,
    DraftedMail,
    Event,
    HeinzelError,
    MailContent,
    MailMessage,
    Module,
    NoticeKind,
    Participant,
    SentMail,
)
from heinzel.modules import org
from heinzel.modules.org import _attention_service, _attention_store
from heinzel.modules.org._reminder_worker import WorkerReads
from heinzel.modules.org._reminder_worker import run as run_reminders
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.modules.system.notify import _push
from heinzel.modules.system.notify._action_port import DeviceActionPort
from heinzel.modules.system.notify._device_action import signed_headers
from heinzel.modules.system.notify._push import RelayAnswer, b64
from heinzel.services.core._attention import Object
from heinzel.services.core._attention_alerts import alerts
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration
TOKEN = "attention-test-session"
DEVICE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
READ = "/api/_web/attention"
ACT = "/api/_web/device-action/attention"
BOUNDARY = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


class Relay:
    asked: ClassVar[list[str]] = []

    def __init__(self, *_: object) -> None:
        pass

    def put_route(self, route: str, *_: object) -> RelayAnswer:
        self.asked.append(route)
        return RelayAnswer.SENT


def _meeting(name: str, start: int, end: int, *, others: bool = True, mine: bool = False) -> Event:
    people = [Participant(email="me@example.com"), Participant(email="other@example.com")] if others else []
    organiser = "me@example.com" if mine else "other@example.com"
    return Event(
        organizer=Participant(email=organiser) if others else None,
        organized_by_user=mine,
        id=name,
        title=name,
        start=BOUNDARY + timedelta(minutes=start),
        end=BOUNDARY + timedelta(minutes=end),
        attendees=people,
        response="accepted" if others else None,
        conference_url="https://meet.example.com/x",
    )


OUTSIDE = 'No user ada@example.com for "Salary round" in Room Birke'
"""What a vendor's error may say: it belongs in no log and on no card."""


class World:
    """A web head with a fake calendar, a settable clock and one paired device holding both credentials."""

    def __init__(  # noqa: C901 - one fake per provider
        self, make_kernel, monkeypatch, *, scopes=("attention",), writes=False, calendars=()
    ) -> None:
        self.events: list[Event] = []
        self.declined: list[str] = []
        self.mailed: list[tuple[list[str], str, str]] = []
        self.refuse: str | None = None
        self.raises: type[Exception] = HeinzelError
        self.undrafted = False  # the mail refuses before anything is handed over
        self.late: Exception | None = None  # the mail goes out, and this is all hz hears of it
        self.drafted = None
        self.answered: str | None = None
        self.now = BOUNDARY - timedelta(minutes=4)
        self.held: dict[str, str] = {}  # which of `calendars` holds an event, the first unless named
        self.failing: set[str] = set()
        self.unreadable = False
        self.slow: tuple[threading.Event, threading.Event] | None = None
        monkeypatch.setattr(_push, "HttpRelay", Relay)
        monkeypatch.setattr(_attention_service, "clock", lambda: self.now)
        world = self

        class Calendar:
            def events(self, window):
                if world.unreadable:
                    msg = "the calendar does not answer"
                    raise HeinzelError(msg)
                return [e for e in world.events if e.start < window.until and e.end > window.since]

            def free_busy(self, people, window):
                return []

            def create_event(self, event):
                raise AssertionError

            update_event = cancel_event = create_event

            def respond(self, event, response):
                if world.refuse:
                    raise world.raises(world.refuse)
                world.declined.append(event)
                if world.slow is not None:
                    entered, leave = world.slow
                    entered.set()
                    assert leave.wait(scaled(10))
                found = next(e for e in world.events if e.id == event)
                return found.model_copy(update={"response": world.answered or response})

        class Calendars(Calendar):
            def calendars(self):
                return [CalendarSource(id=name, title=name, primary=name == calendars[0]) for name in calendars]

            def events_for(self, calendar, window):
                if calendar in world.failing:
                    msg = "this calendar does not answer"
                    raise HeinzelError(msg)
                return [e for e in self.events(window) if world.held.get(e.id, calendars[0]) == calendar]

        class Mail:
            def messages(self, query, window):
                raise AssertionError

            read = thread = draft = relabel = messages

            def create_draft(self, draft):
                if world.undrafted:
                    raise HeinzelError(OUTSIDE)
                world.drafted = draft
                content = MailContent(
                    message=MailMessage(
                        id="m-1",
                        sender=Participant(email="me@example.com"),
                        subject=draft.subject,
                        received_at=BOUNDARY,
                    ),
                    text=draft.text,
                )
                return DraftedMail(id="draft-1", content=content)

            def send_draft(self, draft, seen):
                if world.refuse:
                    raise world.raises(world.refuse)
                assert (draft, seen) == ("draft-1", "m-1")
                world.mailed.append((world.drafted.to, world.drafted.subject, world.drafted.text))
                if world.late is not None:
                    raise world.late
                return SentMail(id="sent-1")

        self.calendar = Calendars if calendars else Calendar
        modes = {"read", "write"} if writes else {"read"}
        module = Module("fixturecalendar", "Test calendar")
        module.provides("calendar", modes=modes)(self.calendar)
        mail = Module("fixturemail", "Test mail")
        mail.provides("mail", modes=modes)(Mail)
        capabilities = {"calendar": "fixturecalendar", "mail": "fixturemail"}
        kernel = make_kernel(
            builtins=True,
            fixturecalendar=module,
            fixturemail=mail,
            config=Config(files=(), data={"capabilities": capabilities}),
        )
        self.kernel = kernel
        self.client = WebHarness(kernel, token=TOKEN, port=8000).client()
        session = {"Authorization": f"Bearer {TOKEN}"}
        paired = self.client.post("/api/_web/device", headers=session, json={"name": "phone"}).json()
        device = {"Authorization": f"Bearer {paired['token']}"}
        issued = self.client.post("/api/_web/widget-credential", headers=device).json()
        self.widget = {"Authorization": "Bearer " + issued["token"], "X-Hz-Workspace-Id": issued["workspace_id"]}
        self.key = ed25519.Ed25519PrivateKey.generate()
        self.registration = {
            "device": DEVICE,
            "name": "Test iPhone",
            "platform": "ios",
            "environment": "production",
            "topic": "team.example.app",
            "token": "ab" * 32,
            "public_key": b64(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()),
            "action_key": b64(self.key.public_key().public_bytes_raw()),
            "action_scopes": list(scopes),
        }
        self.device = device
        self.sent = 0

    def register(self) -> None:
        answer = self.client.post("/api/system/notify/push-register", headers=self.device, json=self.registration)
        assert answer.status_code == 200, answer.text

    def read(self) -> dict:
        answer = self.client.get(READ, headers=self.widget)
        assert answer.status_code == 200, answer.text
        assert answer.headers["cache-control"] == "no-store"
        body = answer.json()
        assert body["v"] == 1
        return body["object"]

    def act(self, item: dict, act: str, **fields: object):
        body = json.dumps({"id": item["id"], "rev": item["rev"], "act": act, **fields}).encode()
        self.sent += 1
        nonce = b64(hashlib.sha256(str(self.sent).encode()).digest()[:16])
        headers = signed_headers(self.key, DEVICE, "POST", ACT, body, int(time.time()), nonce)
        return self.client.post(ACT, content=body, headers=headers)

    def done(self, item: dict, act: str, **fields: object) -> dict:
        answer = self.act(item, act, **fields)
        assert answer.status_code == 200, answer.text
        assert "draft" not in answer.json()
        return answer.json()["object"]


@pytest.fixture
def world(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")  # push_notices stays off: the countdown works without it
    found = World(make_kernel, monkeypatch)
    found.register()
    return found


def test_the_read_names_the_meeting_running_now_for_its_whole_length(world):
    world.events = [_meeting("Planning", -30, 52)]
    world.now = BOUNDARY + timedelta(minutes=14)  # 38 minutes left: no countdown object yet
    body = world.client.get(READ, headers=world.widget).json()
    assert body["object"] is None
    start, end = (int((BOUNDARY + timedelta(minutes=m)).timestamp()) for m in (-30, 52))
    assert body["running"] == {
        "title": "Planning",
        "start": start,
        "end": end,
        "where": "Video call",
        "id": None,
        "address": None,
    }
    world.now = BOUNDARY + timedelta(minutes=53)
    assert world.client.get(READ, headers=world.widget).json()["running"] is None


def _day_of_blocks() -> list[Event]:
    """A Wednesday at 08:56 as reported, neutral titles: day blocks all around and one real meeting next."""
    berlin = ZoneInfo("Europe/Berlin")

    def at(day: int, hour: int, minute: int = 0) -> datetime:
        return datetime(2026, 12, day, hour, minute, tzinfo=berlin)

    me = Participant(email="me@example.com")
    colleague = Participant(email="colleague@example.com")
    blocks = Participant(email="blocks@group.calendar.example.com")

    def own(name: str, start: datetime, end: datetime) -> Event:
        return Event(id=name, title=name, start=start, end=end, organizer=me, organized_by_user=True)

    return [
        Event(id="week", title="Hackathon week", start=at(7, 0), end=at(12, 0), all_day=True),
        Event(id="home", title="Home", start=at(9, 0), end=at(10, 0), all_day=True, kind="working_location"),
        Event(id="office", title="Office", start=at(9, 0), end=at(10, 0), all_day=True, kind="working_location"),
        own("Sleep", at(8, 23), at(9, 7)),
        Event(id="block", title="[Calendar Block] Deep work", start=at(8, 22), end=at(9, 1), organizer=blocks),
        Event(id="off", title="Colleague - Time Off", start=at(9, 0), end=at(10, 0), organizer=colleague),
        own("Wake-up & Walk the dogs", at(9, 7), at(9, 8)),
        own("PRs", at(9, 9), at(9, 11, 50)),
        own("Walk the dogs", at(9, 12), at(9, 12, 50)),
    ]


def test_the_title_counts_to_the_next_real_meeting_past_a_colleagues_day_off(world):
    world.events = _day_of_blocks()
    off = next(event for event in world.events if event.id == "off")
    assert off.all_day, "00:00 to 00:00 in its own zone lists under All day, never as hours that run NOW"
    world.now = datetime(2026, 12, 9, 8, 56, tzinfo=ZoneInfo("Europe/Berlin"))
    body = world.client.get(READ, headers=world.widget).json()
    assert body["running"] is None, "no day block, colleague's time off or calendar block runs as a meeting"
    start, end = (
        int(datetime(2026, 12, 9, h, m, tzinfo=ZoneInfo("Europe/Berlin")).timestamp()) for h, m in ((9, 0), (11, 50))
    )
    assert body["coming"] == {"title": "PRs", "start": start, "end": end, "where": None, "id": None, "address": None}
    assert start - int(world.now.timestamp()) == 4 * 60  # the Mac shows "4 min" (CountdownPanelTests.timeLeft)


def test_read_needs_the_widget_credential_and_the_action_a_signature(world):
    assert world.read() is None
    assert world.client.get(READ).status_code == 401
    assert world.client.get(READ, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401
    assert world.client.post(ACT, content=b"{}").status_code == 401
    assert world.client.post(ACT, content=b"{}", headers=world.device).status_code == 401


def test_a_paired_devices_own_token_reads_and_answers_until_it_is_removed(world):
    """A phone signed in only through iCloud holds that token alone: no widget credential, no action key."""
    world.events = [_meeting("Design review", 0, 30)]
    read = world.client.get(READ, headers=world.device)
    assert read.status_code == 200, read.text
    assert read.json() == world.client.get(READ, headers=world.widget).json()
    item = read.json()["object"]
    act = {"body": json.dumps({"id": item["id"], "rev": item["rev"], "act": "mute", "on": True})}
    answer = world.client.post("/api/org/attention-web-act", headers=world.device, json=act)
    assert (answer.json()["status"], answer.json()["body"]["object"]["muted"]) == (200, True)
    assert world.client.delete("/api/_web/device", headers=world.device).status_code == 200
    assert world.client.get(READ, headers=world.device).status_code == 401


def test_with_push_off_a_key_gets_only_the_countdown_scope_and_the_relay_is_not_asked(world):
    assert Relay.asked == []
    body = {**world.registration, "action_scopes": ["attention", "notice.reply", "notice.decide"]}
    answer = world.client.post("/api/system/notify/push-register", headers=world.device, json=body)
    assert answer.status_code == 200, answer.text
    assert answer.json()["devices"][0]["actions"] == ["attention"], "only what is on, never the notice scopes"
    body = {**world.registration, "action_scopes": ["notice.reply"]}
    answer = world.client.post("/api/system/notify/push-register", headers=world.device, json=body)
    assert answer.status_code >= 400, "nothing available among what is asked"
    assert "push_notices" in answer.text
    session = {"Authorization": f"Bearer {TOKEN}"}
    body = {**world.registration, "action_scopes": ["attention", "notice.reply"]}
    answer = world.client.post("/api/system/notify/push-register", headers=session, json=body)
    assert answer.status_code >= 400
    assert "paired device" in answer.text
    assert Relay.asked == []
    world.events = [_meeting("current", -30, 0)]
    item = world.read()
    world.client.delete("/api/_web/device", headers=world.device)  # unpaired: the key goes with its parent
    assert world.act(item, "mute", on=True).status_code == 401


PUSH_FIELDS = ("environment", "topic", "token", "public_key")


def _key_only(world, headers=None, **changes):
    body = {k: v for k, v in world.registration.items() if k not in PUSH_FIELDS}
    return world.client.post(
        "/api/system/notify/push-register", headers=headers or world.device, json={**body, **changes}
    )


def test_a_key_alone_answers_the_countdown_with_push_off_and_nothing_goes_to_the_relay(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")  # push_notices off
    world = World(make_kernel, monkeypatch)
    answer = _key_only(world)
    assert answer.status_code == 200, answer.text
    assert answer.json()["devices"] == [], "a key-only device is no push device"
    world.events = [_meeting("current", -30, 0)]
    assert world.done(world.read(), "mute", on=True)["muted"]
    answer = _key_only(world, action_scopes=["notice.reply", "notice.decide"])
    assert answer.status_code >= 400, "notice scopes are never given to a key alone"
    assert "attention_countdown" in answer.text
    assert world.done(world.read(), "mute", on=False), "the registered key still stands"
    answer = _key_only(world, headers={"Authorization": f"Bearer {TOKEN}"})
    assert answer.status_code >= 400, "only a paired device registers a key"
    assert Relay.asked == []


def test_a_key_alone_with_push_on_keeps_no_notice_scope_and_pushes_nothing(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", _push.FEATURE)
    world = World(make_kernel, monkeypatch)
    answer = _key_only(world, action_scopes=["attention", "notice.reply"])
    assert answer.status_code == 200, answer.text
    assert answer.json()["devices"] == []
    assert Relay.asked == []


def test_a_key_alone_never_takes_a_push_devices_route(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    world = World(make_kernel, monkeypatch)
    world.register()
    assert _key_only(world).json()["devices"][0]["actions"] == ["attention"]


def test_a_key_alone_with_the_countdown_off_is_refused_and_the_route_is_404(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "false")
    world = World(make_kernel, monkeypatch)
    assert _key_only(world).status_code >= 400
    assert world.client.post(ACT, content=b"{}").status_code == 404


def test_mute_skip_stale_unknown_and_malformed(world):
    world.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    first = world.read()
    assert (first["mode"], first["rev"]) == ("meet-follow", 0)
    assert first["can"] == ["join", "onmyway", "extend", "ended", "mute", "skip"], "mail can't be written: no late"
    muted = world.done(first, "mute", on=True)
    assert (muted["muted"], muted["rev"]) == (True, 1)
    stale = world.act(first, "skip", on=True)
    assert stale.status_code == 409
    assert stale.json()["object"] == muted == world.read()
    assert world.act(muted, "gonext").status_code == 409, "not offered"
    assert world.act(muted, "late", minutes=5).status_code == 409
    assert world.act(muted, "decline").status_code == 409
    assert world.act({**muted, "id": "0" * 16}, "mute", on=True).status_code == 404
    assert world.act(muted, "extend", minutes=3).status_code == 400
    assert world.act(muted, "mute").status_code == 400
    skipped = world.done(muted, "skip", on=True)
    assert (skipped["skip"], skipped["muted"], skipped["rev"]) == (True, True, 2)
    assert world.done(skipped, "mute", on=False)["muted"] is False


def test_a_second_device_waits_for_the_store_instead_of_failing(world, settings, monkeypatch):
    world.events = [_meeting("current", -30, 0)]
    item = world.read()
    lock = settings.state_dir / "calendar-reminders/attention.lock"
    descriptor = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)  # another device's request holds the store for a moment
        release = threading.Timer(0.3, fcntl.flock, (descriptor, fcntl.LOCK_UN))
        release.start()
        assert world.read() == item
        release.join()
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        release = threading.Timer(0.3, fcntl.flock, (descriptor, fcntl.LOCK_UN))
        release.start()
        assert world.done(item, "mute", on=True)["muted"] is True
        release.join()
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        monkeypatch.setattr(_attention_store, "LOCK_WAIT", 0.05)
        assert world.client.get(READ, headers=world.widget).status_code == 503, "a store held for good still refuses"
    finally:
        os.close(descriptor)


def test_a_calendar_change_raises_the_revision(world):
    world.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    first = world.read()
    world.events = [_meeting("current", -30, 0), _meeting("next", 3, 30)]
    moved = world.read()
    assert (moved["id"], moved["rev"], moved["next_start"] - first["next_start"]) == (first["id"], 1, 180)
    assert world.read()["rev"] == 1
    assert world.act(first, "mute", on=True).status_code == 409


def test_mute_and_not_for_this_event_survive_a_meeting_moved_by_minutes(world):
    world.events = [_meeting("next", 3, 30)]
    quiet = world.done(world.done(world.read(), "mute", on=True), "skip", on=True)
    world.events = [_meeting("next", 5, 30)]
    moved = world.read()
    assert moved["id"] != quiet["id"]
    assert (moved["muted"], moved["skip"], moved["target"] - quiet["target"]) == (True, True, 120)
    assert world.read() == moved
    assert world.done(moved, "skip", on=False)["skip"] is False
    world.events = [_meeting("next", 3, 30)]
    back = world.read()
    assert (back["id"], back["muted"], back["skip"]) == (quiet["id"], True, False), "the latest answer travels"
    assert back["rev"] > quiet["rev"], "a device holding the first object's revision is stale"
    world.events = [_meeting("next", 25, 60)]
    world.now = BOUNDARY + timedelta(minutes=16)
    assert world.read()["muted"] is False, "moved far: a new meeting"
    world.events = [_meeting("other", 25, 60)]
    assert world.read()["muted"] is False


def test_told_survives_a_moved_meeting_and_its_draft_does_not(writable):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=5)
    told = writable.act(item, "approve", draft=draft["id"]).json()["object"]
    pending = _drafted_again(writable, told, "late", minutes=2)
    writable.events = [_meeting("next", 1, 30)]
    moved = writable.read()
    assert moved["id"] != told["id"]
    assert (moved["told"], moved["target"], moved["next_start"]) == (True, told["target"], told["next_start"] - 120)
    assert writable.act(moved, "approve", draft=pending["id"]).status_code == 409
    assert len(writable.mailed) == 1


@pytest.mark.parametrize(("fixture", "mine"), [("world", False), ("writable", True)])
def test_without_a_way_to_tell_the_next_meeting_staying_longer_tells_nobody(request, fixture, mine):
    found = request.getfixturevalue(fixture)  # mail can't be written, or the next meeting is your own
    found.events = [_meeting("current", -30, 0), _meeting("next", 0, 30, mine=mine)]
    item = found.read()
    assert "gonext" not in item["can"]
    assert not next(choice for choice in item["choices"] if choice["act"] == "extend")["tells"]
    longer = found.done(item, "extend", minutes=5)
    assert (longer["target"] - item["target"], longer["told"], longer["mode"]) == (300, False, "meet-follow")
    ended = found.done(longer, "ended")
    assert (ended["mode"], ended["target"], ended["done"]) == ("free", ended["next_start"], None)
    assert (found.mailed, found.declined) == ([], [])


def test_a_stay_longer_draft_is_void_once_mail_can_not_tell(writable):
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "extend", minutes=5)
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30, mine=True)]
    mine = writable.read()
    assert "gonext" not in mine["can"]
    assert writable.act(mine, "approve", draft=draft["id"]).status_code == 409
    assert writable.mailed == []


def test_a_block_of_ones_own_is_quiet(world):
    world.events = [_meeting("focus", 0, 60, others=False)]
    block = world.read()
    assert (block["mode"], block["quiet"], block["can"]) == ("free", True, ["join", "onmyway", "mute", "skip"])
    world.now = BOUNDARY + timedelta(minutes=55)
    ending = world.read()
    assert (ending["mode"], ending["quiet"]) == ("meet-none", False)


def test_gonext_then_join(writable):
    world = writable
    world.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    going = world.done(world.read(), "gonext")
    assert (going["mode"], going["current"], going["told"]) == ("going", None, False)
    world.now = BOUNDARY - timedelta(seconds=30)
    going = world.read()
    assert going["can"] == ["join", "late", "arrived", "tell", "back", "mute", "skip"]
    joined = world.done(going, "join")
    assert (joined["done"]["kind"], joined["can"]) == ("joined", [])
    assert world.read() == joined
    world.now += timedelta(seconds=31)
    assert world.read() is None, "joined: the countdown is gone on every device"


def test_ended_before_a_next_meeting_counts_to_its_start(world):
    world.events = [_meeting("current", -30, 0), _meeting("next", 4, 30)]
    assert world.read()["can"] == ["join", "onmyway", "extend", "ended", "mute", "skip"], "mail can't be written"
    world.events = [_meeting("current", -30, 0, others=False), _meeting("next", 4, 30, others=False)]
    ended = world.done(world.read(), "ended")
    assert (ended["mode"], ended["target"]) == ("free", ended["next_start"])


def test_ended_after_the_next_start_is_on_the_way_not_missed(world):
    world.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    longer = world.done(world.read(), "extend", minutes=10)
    world.now = BOUNDARY + timedelta(minutes=6)
    going = world.done(world.read(), "ended")
    assert (going["mode"], going["done"], going["can"]) == ("going", None, ["join", "arrived", "back", "mute", "skip"])
    assert (going["target"], longer["target"] - going["target"]) == (going["next_start"], 600)
    world.now += timedelta(minutes=2)
    assert world.read() == going, "ended six minutes after its start: still to join, never missed"


def test_extend_and_ended_with_nothing_after(world, settings):
    world.events = [_meeting("current", -30, 0)]
    first = world.read()
    longer = world.done(first, "extend", minutes=10)
    assert longer["target"] - first["target"] == 600
    ended = world.done(longer, "ended")
    assert ended["done"]["kind"] == "ended"
    assert world.read() == ended
    history = (settings.state_dir / "calendar-reminders/attention-history.jsonl").read_text().splitlines()
    assert [json.loads(line)["kind"] for line in history] == ["ended"]


def test_a_second_object_does_not_revive_an_answered_one(world):
    world.events = [_meeting("only", 0, 20)]
    world.now = BOUNDARY
    assert world.done(world.read(), "join")["done"]["kind"] == "joined"
    world.now = BOUNDARY + timedelta(minutes=10)
    ending = world.done(world.read(), "mute", on=True)
    assert ending["mode"] == "meet-none"
    assert world.read() == ending


def test_a_key_without_the_scope_is_refused(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", _push.FEATURE)
    world = World(make_kernel, monkeypatch, scopes=("notice.reply",))
    world.register()
    world.events = [_meeting("current", -30, 0)]
    assert world.act(world.read(), "mute", on=True).status_code == 403


def test_with_the_feature_off_neither_route_is_there(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", _push.FEATURE)
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "false")
    world = World(make_kernel, monkeypatch)
    world.register()
    assert world.client.get(READ, headers=world.widget).status_code == 404
    assert world.client.post(ACT, content=b"{}").status_code == 404


def test_the_countdown_replaces_the_calendar_notices():
    kinds: list[NoticeKind] = []
    withdrawn: list[str] = []
    elapsed = iter([0.0, 0.0, 0.0, 0.0, 0.0, 1000.0])

    class Notifications:
        def enabled(self, kind):
            kinds.append(kind)
            return True

        def recent(self, _limit):
            return []

    def read():
        withdrawn.append("read")
        raise AssertionError

    source = WorkerReads(read, nullcontext, lambda: True)
    run_reminders(source, Notifications(), monotonic=lambda: next(elapsed), sleep=lambda _: None)
    assert (kinds, withdrawn) == ([], [])


@pytest.fixture
def writable(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    found = World(make_kernel, monkeypatch, writes=True)
    found.register()
    return found


def _drafted(world: World, item: dict, act: str, **fields: object) -> dict:
    answer = world.act(item, act, **fields)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["object"] == item, "a draft changes nothing until it is approved"
    assert (world.mailed, world.declined) == ([], [])
    return body["draft"]


def _drafted_again(world: World, item: dict, act: str, **fields: object) -> dict:
    answer = world.act(item, act, **fields)
    assert answer.status_code == 200, answer.text
    assert answer.json()["object"] == item
    return answer.json()["draft"]


def test_running_late_sends_only_the_approved_message(writable):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    assert item["can"] == ["join", "onmyway", "late", "decline", "mute", "skip"]
    draft = _drafted(writable, item, "late", minutes=5)
    assert (draft["to"], draft["effect"]) == ("organiser", "message")
    assert draft["text"] == "I'm running 5 min late for next. Please start without me."
    assert writable.read() == item
    assert writable.act(item, "approve", draft="d-" + "0" * 12).status_code == 409, "only the draft shown"
    answer = writable.act(item, "approve", draft=draft["id"])
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["sent"] is True
    assert body["object"]["told"] is True
    assert body["object"]["target"] - item["target"] == 300
    assert writable.mailed == [(["other@example.com"], "Running 5 min late: next", draft["text"])]
    again = writable.act(body["object"], "approve", draft=draft["id"])
    assert again.status_code == 409, "an approved draft is sent once"
    assert len(writable.mailed) == 1


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("Jonas  Example\u202e", "Jonas Example (organiser)"),
        ("x" * 60, "x" * 40 + " (organiser)"),
        ("someone.else@example.org", "organiser"),
        (None, "organiser"),
    ],
)
def test_the_preview_names_the_organiser_and_never_an_address(writable, name, shown):
    organiser = Participant(email="other@example.com", name=name)
    writable.events = [_meeting("next", 3, 30).model_copy(update={"organizer": organiser})]
    item = writable.read()
    late = _drafted(writable, item, "late", minutes=5)
    assert late["to"] == shown
    assert "other@example.com" not in json.dumps(late)
    assert _drafted_again(writable, item, "decline")["to"] == shown
    assert writable.act(item, "approve", draft=late["id"]).status_code == 409, "the newer draft replaced it"
    late = _drafted_again(writable, item, "late", minutes=5)
    assert writable.act(item, "approve", draft=late["id"]).json()["sent"] is True
    assert [to for to, _, _ in writable.mailed] == [["other@example.com"]]


def test_a_send_that_failed_before_it_went_out_claims_nothing_and_keeps_the_draft(writable):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=2)
    writable.undrafted = True
    answer = writable.act(item, "approve", draft=draft["id"])
    assert answer.status_code == 502
    body = answer.json()
    assert body["sent"] is False
    assert body["error"] == "Not done: your mail could not take it. Check its connection, then try again."
    assert (body["draft"], body["object"]) == (draft, item)
    assert writable.mailed == []
    writable.undrafted = False
    assert writable.act(item, "approve", draft=draft["id"]).json()["sent"] is True


def test_cant_attend_declines_only_after_approval(writable, settings):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "decline")
    assert draft["effect"] == "decline"
    assert draft["text"] == 'Your answer "declined" to next, through the calendar. No message is sent.'
    body = writable.act(item, "approve", draft=draft["id"]).json()
    assert (body["declined"], body["object"]["done"]["kind"]) == (True, "declined")
    assert "sent" not in body
    assert (writable.declined, writable.mailed) == (["next"], [])
    history = (settings.state_dir / "calendar-reminders/attention-history.jsonl").read_text().splitlines()
    assert [json.loads(line)["kind"] for line in history] == ["declined"]


def test_stay_longer_tells_the_next_organiser_after_approval(writable):
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    item = writable.read()
    assert item["can"] == ["join", "onmyway", "extend", "late", "ended", "decline", "gonext", "mute", "skip"]
    draft = _drafted(writable, item, "extend", minutes=10)
    assert draft["text"] == "I'll join next about 10 min late."
    body = writable.act(item, "approve", draft=draft["id"]).json()
    assert body["sent"] is True
    assert (body["object"]["target"] - item["target"], body["object"]["told"]) == (600, True)
    assert writable.mailed == [(["other@example.com"], "Joining 10 min late: next", draft["text"])]


def test_the_message_names_the_whole_delay_after_the_start(writable):
    writable.events = [_meeting("next", 0, 30)]
    writable.now = BOUNDARY + timedelta(minutes=3)
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=5)
    assert draft["subject"] == "Running 8 min late: next", "three minutes are gone already"
    assert draft["text"] == "I'm running 8 min late for next. Please start without me."
    told = writable.act(item, "approve", draft=draft["id"]).json()["object"]
    assert told["target"] - told["next_start"] == 480
    again = _drafted_again(writable, told, "late", minutes=2)
    assert again["text"] == "I'm running 10 min late for next. Please start without me."


def test_staying_into_a_gap_does_not_claim_a_delay(writable):
    writable.events = [_meeting("current", -30, -5), _meeting("next", 0, 30)]
    writable.now = BOUNDARY - timedelta(minutes=8)
    item = writable.read()
    assert (item["mode"], item["follows"], item["next_start"] - item["target"]) == ("meet-none", True, 300)
    draft = _drafted(writable, item, "extend", minutes=5)
    assert (draft["subject"], draft["text"]) == ("", "Nobody is told, and nothing moves."), "it ends before next begins"
    assert _drafted(writable, item, "extend", minutes=10)["text"] == ("I'll join next about 5 min late.")


def test_a_draft_goes_stale_with_the_calendar(writable):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=1)
    writable.events = [_meeting("next", 3, 30).model_copy(update={"location": "Room Linde"})]
    moved = writable.read()
    assert (moved["id"], moved["rev"]) == (item["id"], item["rev"] + 1)
    again = writable.act(moved, "approve", draft=draft["id"])
    assert again.status_code == 502, "shown as it would go out now, not sent"
    assert again.json()["draft"]["id"] != draft["id"]
    assert writable.mailed == []


def test_an_unanswered_invitation_mails_nobody_until_it_is_accepted(writable):
    invited = _meeting("next", 0, 30).model_copy(update={"response": "pending"})
    writable.events = [_meeting("current", -30, 0), invited]
    item = writable.read()
    assert item["can"] == ["ended", "extend", "mute", "skip"]
    assert writable.act(item, "late", minutes=5).status_code == 409
    longer = writable.done(item, "extend", minutes=5)
    assert (longer["target"] - item["target"], longer["told"], writable.mailed) == (300, False, [])
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    accepted = writable.read()
    assert accepted["can"] == ["join", "onmyway", "extend", "late", "ended", "decline", "gonext", "mute", "skip"]
    writable.events = [invited]
    alone = writable.read()
    assert (alone["quiet"], alone["can"]) == (
        True,
        ["accept", "tentative", "decline", "join", "onmyway", "mute", "skip"],
    )
    writable.events = [_meeting("next", 0, 30)]
    assert (writable.read()["quiet"], writable.read()["rev"]) == (False, alone["rev"] + 1)


def test_a_draft_is_void_once_its_act_would_tell_nobody(writable):
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "extend", minutes=5)
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30).model_copy(update={"response": "pending"})]
    unanswered = writable.read()
    assert (unanswered["rev"], "gonext" in unanswered["can"]) == (item["rev"] + 1, False)
    assert writable.act(unanswered, "approve", draft=draft["id"]).status_code == 409
    assert writable.mailed == [], "the sender of an unanswered invitation is not mailed"


def test_your_own_meeting_can_be_late_but_not_declined(writable):
    writable.events = [_meeting("next", 3, 30, mine=True)]
    assert writable.read()["can"] == ["join", "onmyway", "late", "mute", "skip"], "its guests are told"


def test_an_unconfirmed_decline_is_not_claimed(writable):
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "decline")
    writable.answered = "accepted"
    answer = writable.act(item, "approve", draft=draft["id"])
    assert answer.status_code == 502
    body = answer.json()
    assert (body["declined"], body["object"]["done"], body["unsure"]) == (None, None, True)
    assert "draft" not in body, "it may have gone out: nothing sends it again by itself"
    assert body["error"] == "Your answer may have gone out. Look in your calendar before you answer again."


def _attention_health(make_kernel, **modules) -> dict[str, tuple[str, str]]:
    """What the Doctor says about the countdown's own requirements, by check name."""
    bindings = {name: f"fixture{name}" for name in ("calendar", "mail") if f"fixture{name}" in modules}
    kernel = make_kernel(builtins=True, config=Config(files=(), data={"capabilities": bindings}), **modules)
    checks = kernel.resolve(CapabilityService).checks()
    return {c.name: (c.status.value, c.detail) for c in checks if "attention" in c.name}


def _read_only_adapters() -> dict[str, Module]:
    methods = {
        "calendar": ("events", "free_busy", "create_event", "update_event", "cancel_event", "respond"),
        "mail": ("messages", "read", "thread", "draft", "relabel", "create_draft", "send_draft"),
    }
    found = {}
    for capability, names in methods.items():
        module = Module(f"fixture{capability}", f"Test {capability}")
        module.provides(capability, modes={"read"})(type(capability, (), dict.fromkeys(names, print)))
        found[f"fixture{capability}"] = module
    return found


@pytest.mark.parametrize("connected", [False, True])
def test_with_the_feature_off_health_does_not_mention_the_countdown(make_kernel, monkeypatch, connected):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "false")
    assert _attention_health(make_kernel, **(_read_only_adapters() if connected else {})) == {}


@pytest.mark.parametrize("connected", [False, True])
def test_with_the_feature_on_a_missing_write_never_degrades(make_kernel, monkeypatch, connected):
    monkeypatch.setenv("HZ_ATTENTION_COUNTDOWN", "true")
    health = _attention_health(make_kernel, **(_read_only_adapters() if connected else {}))
    assert sorted(health) == [
        "calendar:read for org attention-events",
        "calendar:write for org attention-move",
        "calendar:write for org attention-respond",
        "mail:write for org attention-send",
    ]
    assert {status for status, _ in health.values()} == {"up"}
    wanted = "serves only read" if connected else "optional: not connected"
    assert wanted in health["mail:write for org attention-send"][1]


def _street(name: str, start: int, end: int, **fields: object) -> Event:
    return _meeting(name, start, end, **fields).model_copy(update={"location": "1 Example Street, Exampleton"})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "place", [None, "Room Linde (7) [Video Room]", "https://meet.example.com/x", "1 Example Street"]
)
def test_on_my_way_goes_with_one_click_wherever_it_is_and_tells_nobody(writable, place):
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30).model_copy(update={"location": place})]
    item = writable.read()
    going = writable.done(item, "onmyway")
    assert (going["mode"], going["current"], going["target"]) == ("going", None, going["next_start"])
    assert (writable.mailed, writable.declined) == ([], [])
    back = writable.done(going, "back")
    assert {**back, "rev": 0} == {**item, "rev": 0}, "the countdown as it was"


def test_tell_them_im_coming_is_sent_after_approval_and_offered_once(writable):
    writable.events = [_street("next", 3, 30)]
    going = writable.done(writable.read(), "onmyway")
    draft = _drafted(writable, going, "tell")
    assert (draft["to"], draft["subject"], draft["text"]) == (
        "organiser",
        "On my way: next",
        "I'm on my way to next.",
    )
    body = writable.act(going, "approve", draft=draft["id"]).json()
    assert (body["sent"], body["object"]["mode"], "tell" in body["object"]["can"]) == (True, "going", False)
    assert writable.mailed == [(["other@example.com"], "On my way: next", draft["text"])]


def test_running_late_before_the_running_meeting_ends_counts_from_the_next_start(writable):
    writable.events = [_meeting("current", -30, -2), _meeting("next", 8, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=5)
    assert draft["subject"] == "Running 5 min late: next"
    told = writable.act(item, "approve", draft=draft["id"]).json()["object"]
    assert (told["told"], told["target"] - told["next_start"]) == (True, 300)


def test_running_late_for_a_meeting_you_organise_tells_its_guests(writable):
    mine = _meeting("next", 3, 30, mine=True)
    guests = [Participant(email=f"{name}@example.com") for name in ("me", "one", "two")]
    writable.events = [mine.model_copy(update={"attendees": guests})]
    item = writable.read()
    draft = _drafted(writable, item, "late", minutes=5)
    assert draft["to"] == "2 guests"
    assert "@" not in json.dumps(draft)
    assert writable.act(item, "approve", draft=draft["id"]).json()["sent"] is True
    assert [to for to, _, _ in writable.mailed] == [["one@example.com", "two@example.com"]]


def _invited(name: str, start: int, end: int) -> Event:
    return _street(name, start, end).model_copy(update={"response": "pending"})


@pytest.mark.parametrize(("act", "level"), [("accept", "full"), ("tentative", "soft")])
def test_an_answer_turns_the_quiet_line_into_the_countdown_before_the_calendar_says_so(writable, act, level):
    writable.events = [_invited("next", 3, 30)]
    item = writable.read()
    assert (item["level"], item["answer"]) == ("silent", "pending")
    answered = writable.act(item, act)
    assert answered.status_code == 200, answered.text
    body = answered.json()
    assert (body["answered"], body["object"]["level"], writable.declined) == (True, level, ["next"])
    assert writable.read() == body["object"], "the calendar still says pending; the click holds"
    assert writable.mailed == []


def test_a_refused_answer_claims_nothing(writable):
    writable.events = [_invited("next", 3, 30)]
    item = writable.read()
    writable.refuse = "the sign-in lacks the write scope"
    answer = writable.act(item, "accept")
    assert (answer.status_code, answer.json()["answered"], answer.json()["unsure"]) == (502, None, True)
    assert {**answer.json()["object"], "rev": 0} == {**item, "rev": 0}, "and it can be answered again"
    writable.refuse = None
    assert writable.act(answer.json()["object"], "accept").json()["answered"] is True


def test_accept_and_go_does_both_and_an_older_app_only_goes(writable):
    writable.events = [_meeting("current", -30, 0), _invited("next", 3, 30)]
    writable.done(writable.read(), "ended")
    writable.now += timedelta(seconds=31)
    item = writable.read()
    assert next(choice for choice in item["choices"] if choice["act"] == "onmyway")["accept"]
    body = writable.act(item, "onmyway", accept=True).json()
    assert (body["answered"], body["object"]["mode"], body["object"]["answer"]) == (True, "going", "accepted")
    assert writable.read()["mode"] == "going", "accepted, it follows the running meeting; nothing starts again"
    writable.events = [_invited("other", 3, 30)]
    writable.declined.clear()
    assert writable.done(writable.read(), "onmyway")["mode"] == "going"
    assert writable.declined == [], "a client that says nothing of accepting answers nothing"


def test_declining_the_next_meeting_from_inside_one_keeps_the_running_ones_end(writable):
    writable.events = [_meeting("current", -30, 0), _meeting("next", 0, 30)]
    item = writable.read()
    draft = _drafted(writable, item, "decline")
    body = writable.act(item, "approve", draft=draft["id"]).json()
    assert (body["declined"], body["object"]["mode"], body["object"]["next"]) == (True, "meet-none", None)


def test_the_other_meeting_at_the_same_time_can_be_joined(writable):
    maybe = _meeting("other", 3, 30).model_copy(
        update={"response": "tentative", "conference_url": "https://meet.example.com/y"}
    )
    writable.events = [maybe, _meeting("next", 3, 30)]
    item = writable.read()
    assert (item["next"]["title"], item["also"]["title"]) == ("next", "other")
    joined = writable.done(item, "join", other=True)
    assert (joined["done"]["kind"], joined["next"]["title"]) == ("joined", "other")
    assert writable.act(writable.read(), "join", accept=True).status_code == 409


@pytest.mark.parametrize("act", ["onmyway", "join"])
def test_after_the_click_no_alert_of_any_kind_follows(writable, act):
    """On my way (or Join) ends every step: nothing to push, for the running meeting, its overlap or the next one."""
    writable.events = [
        _meeting("current", -30, 0),
        _meeting("overlap", -30, 2),
        _meeting("next", 0, 60),
        _meeting("twin", 0, 60),
    ]
    writable.now = BOUNDARY - timedelta(minutes=9)
    writable.done(writable.read(), act)
    for seconds in range(-540, 45 * 60, 20):
        writable.now = BOUNDARY + timedelta(seconds=seconds)
        found = writable.read()
        assert found is None or alerts(Object.model_validate(found)) == [], seconds


def test_an_answer_wakes_the_phones_and_a_draft_does_not(writable, monkeypatch):
    woken = []
    monkeypatch.setattr(DeviceActionPort, "refresh_countdown", lambda self: woken.append(1))
    monkeypatch.setattr(org, "in_background", lambda work: work())
    writable.events = [_meeting("next", 3, 30)]
    item = writable.read()
    _drafted(writable, item, "late", minutes=5)
    assert woken == []
    writable.done(item, "onmyway")
    assert woken == [1]


def test_an_invitation_is_answered_from_the_web_session_only_when_the_calendar_confirms(writable):
    session = {"Authorization": f"Bearer {TOKEN}"}
    writable.events = [_invited("next", 60, 90)]
    body = {"event": "next", "response": "accepted"}
    assert writable.client.post("/api/org/calendar-answer", json=body).status_code == 401
    answer = writable.client.post("/api/org/calendar-answer", headers=session, json=body)
    assert answer.status_code == 200, answer.text
    assert (answer.json()["response"], writable.declined) == ("accepted", ["next"])
    writable.answered = "pending"
    body["response"] = "tentative"
    assert writable.client.post("/api/org/calendar-answer", headers=session, json=body).status_code >= 400
    body["response"] = "pending"
    assert writable.client.post("/api/org/calendar-answer", headers=session, json=body).status_code == 422
