"""Reply and decide from a push notice (ADR 0176 as amended by 0181): one-use grants, the `direct` rule, the digest."""

import base64
import hashlib
import json
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from heinzel import CurrentUser, Notice, NoticeKind
from heinzel.modules.system.client import Devices
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._device_action import PREFIX, signed_headers
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._notice_actions import (
    CHANGED,
    MAX_REPLY,
    MAX_TERMS,
    DecisionTerms,
    GrantStore,
    GrantStoreError,
    StaleTermsError,
    chat_session,
    kernel_replier,
)
from heinzel.modules.system.notify._push import FEATURE, PushDevice, RelayAnswer, b64, open_sealed

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
PHONE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
MAC = "1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
SESSION = "hz-01J0000000000000000000000A"
DIGEST = "a" * 64


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 21, 12, 0, tzinfo=BERLIN)

    def __call__(self) -> datetime:
        return self.now


class Relay:
    def __init__(self) -> None:
        self.pushes: list[tuple[str, str]] = []

    def put_route(self, *_: object) -> RelayAnswer:
        return RelayAnswer.SENT

    def delete_route(self, *_: object) -> RelayAnswer:
        return RelayAnswer.SENT

    def push(self, route: str, ciphertext: str, *_: object, **__: object) -> RelayAnswer:
        self.pushes.append((route, ciphertext))
        return RelayAnswer.SENT


class Phone:
    """One app on one device: its push key, its action key, and what it read from its last push."""

    def __init__(self, device: str, platform: str = "ios") -> None:
        self.device = device
        self.platform = platform
        self.push_key = x25519.X25519PrivateKey.generate()
        self.action_key = ed25519.Ed25519PrivateKey.generate()

    def registration(self, scopes: tuple[str, ...]) -> dict:
        raw = self.push_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return {
            "action_key": b64(self.action_key.public_key().public_bytes_raw()) if scopes else None,
            "action_scopes": scopes,
            "device": self.device,
            "name": "Test iPhone" if self.platform == "ios" else "Test Mac",
            "platform": self.platform,
            "environment": "production",
            "topic": "team.example.app",
            "token": "ab" * 32,
            "public_key": base64.urlsafe_b64encode(raw).rstrip(b"=").decode(),
        }

    def open(self, ciphertext: str) -> dict:
        return json.loads(open_sealed(self.push_key, self.device, ciphertext))


class Decider:
    """A notice source with exact terms, deciding through its own approval path."""

    def __init__(self, text: str = "Send 3 invoices to Example GmbH, total 1,200 EUR.", digest: str = DIGEST) -> None:
        self.current: DecisionTerms | None = DecisionTerms(text, digest)
        self.decided: list[tuple[str, str, str, str]] = []
        self.stale_on_decide = False

    def terms(self, notice: Notice) -> DecisionTerms | None:
        return self.current

    def decide(self, notice: Notice, decision: str, digest: str, actor: str) -> None:
        if self.stale_on_decide:
            raise StaleTermsError
        self.decided.append((notice.id, decision, digest, actor))


class World:
    def __init__(self, tmp_path: Path, settings) -> None:
        self.clock = Clock()
        self.relay = Relay()
        self.service = NotifyService(
            settings.model_copy(update={"features": frozenset({FEATURE})}),
            NotifySettings.model_validate({"push": True}),
            {"working_hours": "09-18", "timezone": "Europe/Berlin"},
            clock=self.clock,
            notifier=Native(None, None, detail="none"),
        )
        self.service.pusher.relay = lambda: self.relay
        self.service.push_in_background = False
        paired = Devices(tmp_path / "web", clock=self.clock)
        parent, _ = paired.pair("iPhone app")
        self.service.actions.parent = lambda: parent.id
        self.service.trust_paired(paired.still_paired)
        self.replies: list[tuple[str, str, str, str]] = []
        self.reply_status = HTTPStatus.OK
        self.service.notice_actions.replier = self._reply
        self.decider = Decider()
        self.service.add_notice_decider("deal:", self.decider)
        self.phones: dict[str, Phone] = {}

    def _reply(self, device: PushDevice, session: str, request: str, text: str):
        self.replies.append((device.device, session, request, text))
        return self.reply_status, {"status": "sent"}

    def register(self, phone: Phone, scopes: tuple[str, ...] = ("notice.reply", "notice.decide")) -> None:
        self.phones[phone.device] = phone
        values = phone.registration(scopes)
        self.service.push_register(
            action_key=values.pop("action_key"), action_scopes=values.pop("action_scopes"), **values
        )

    def emit(self, kind: NoticeKind, key: str, route: str, body: str = "Have a look.") -> Notice:
        notice = self.service.emit(kind, "Invoices to send", body, route=route, command="hz", key=key)
        assert notice is not None
        return notice

    def push(self) -> dict[str, dict]:
        """What each device read from this round of pushes, by device id."""
        start = len(self.relay.pushes)
        self.service.post_push()
        routes = {d.route: d.device for d in self.service.pusher.devices()}
        return {routes[r]: self.phones[routes[r]].open(c) for r, c in self.relay.pushes[start:]}

    def device(self, device: str = PHONE) -> PushDevice:
        return next(d for d in self.service.pusher.devices() if d.device == device)

    def reply(self, grant: str, text: str = "Yes, go ahead", request: str = "r-1", device: str = PHONE):
        body = json.dumps({"grant": grant, "text": text, "id": request}).encode()
        return self.service.notice_actions.reply(self.device(device), body)

    def decide(self, grant: str, decision: str, digest: str = DIGEST, device: str = PHONE):
        body = json.dumps({"grant": grant, "decision": decision, "digest": digest}).encode()
        return self.service.notice_actions.decide(self.device(device), body)


@pytest.fixture
def world(tmp_path, settings) -> World:
    return World(tmp_path, settings)


def _chat(world: World) -> Notice:
    return world.emit(NoticeKind.HEINZEL, "heinzel:1", f"/heinzel?chat={SESSION}")


def _deal(world: World, key: str = "deal:1") -> Notice:
    return world.emit(NoticeKind.DRAFT, key, "/contracts/deal")


def test_only_a_device_with_the_scope_gets_a_grant(world):
    world.register(Phone(PHONE), ("notice.reply",))
    world.register(Phone(MAC, "macos"), ())
    _chat(world)
    read = world.push()
    assert read[PHONE]["actions"] == ["reply"]
    assert len(read[PHONE]["grant"]) == 32
    assert "grant" not in read[MAC], "no action key: the notice opens the app as before"
    _deal(world)
    assert "grant" not in world.push()[PHONE], "no notice.decide scope: no decision grant"


def test_a_reply_goes_into_the_notices_chat_once(world):
    world.register(Phone(PHONE))
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    status, answer = world.reply(grant)
    assert (status, answer) == (HTTPStatus.OK, {"status": "sent"})
    assert world.replies == [(PHONE, SESSION, "r-1", "Yes, go ahead")]
    assert world.reply(grant, request="r-2")[0] == HTTPStatus.FORBIDDEN, "one use"
    assert world.reply(grant, text="Something else")[0] == HTTPStatus.FORBIDDEN, "one use"
    assert world.reply(grant)[0] == HTTPStatus.OK, "a retry with the same id and text is the same message"
    assert [r[2] for r in world.replies] == ["r-1", "r-1"], "deduped by its request id, as the composer's"


def test_a_reply_has_the_composers_limit_and_is_never_cut(world):
    world.register(Phone(PHONE))
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    status, answer = world.reply(grant, text="x" * (MAX_REPLY + 1))
    assert (status, answer["status"]) == (HTTPStatus.BAD_REQUEST, "invalid")
    assert world.reply(grant, text="")[0] == HTTPStatus.BAD_REQUEST
    assert world.reply(grant, request="no spaces allowed")[0] == HTTPStatus.BAD_REQUEST
    assert world.replies == [], "nothing sent, and the grant isn't spent"
    assert world.reply(grant, text="x" * MAX_REPLY)[0] == HTTPStatus.OK
    assert world.replies[0][3] == "x" * MAX_REPLY


def test_a_failed_reply_can_be_retried_with_the_same_id(world):
    world.register(Phone(PHONE))
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    world.reply_status = HTTPStatus.SERVICE_UNAVAILABLE
    assert world.reply(grant)[0] == HTTPStatus.SERVICE_UNAVAILABLE
    world.reply_status = HTTPStatus.OK
    assert world.reply(grant)[0] == HTTPStatus.OK


def test_a_grant_is_the_devices_own_and_lives_12_hours(world):
    world.register(Phone(PHONE))
    world.register(Phone(MAC, "macos"))
    _chat(world)
    read = world.push()
    assert read[PHONE]["grant"] != read[MAC]["grant"]
    assert world.reply(read[PHONE]["grant"], device=MAC)[0] == HTTPStatus.FORBIDDEN, "another device's grant"
    world.clock.now += timedelta(hours=12, seconds=1)
    assert world.reply(read[MAC]["grant"], device=MAC)[0] == HTTPStatus.FORBIDDEN, "expired"
    assert world.reply("Z" * 32)[0] == HTTPStatus.FORBIDDEN, "unknown"
    assert world.replies == []


def test_acting_spends_the_other_devices_grants_and_clears_their_notice(world):
    world.register(Phone(PHONE))
    world.register(Phone(MAC, "macos"))
    notice = _chat(world)
    read = world.push()
    assert world.reply(read[PHONE]["grant"])[0] == HTTPStatus.OK
    assert world.reply(read[MAC]["grant"], device=MAC)[0] == HTTPStatus.FORBIDDEN, "one use per notice"
    cleared = [world.phones[MAC].open(c) for _, c in world.relay.pushes[2:]]
    assert cleared == [{"v": 1, "type": "clear", "at": int(world.clock.now.timestamp()), "ids": [notice.id]}]
    mac = next(d.route for d in world.service.pusher.devices() if d.device == MAC)
    assert [r for r, _ in world.relay.pushes[2:]] == [mac], "the device that acted clears its own"


def test_terms_that_fit_are_direct_and_approve_from_the_notification(world):
    world.register(Phone(PHONE))
    notice = _deal(world)
    read = world.push()[PHONE]
    assert read["actions"] == ["decide"]
    assert (read["direct"], read["digest"], read["terms"]) == (True, DIGEST, world.decider.current.text)
    status, answer = world.decide(read["grant"], "approve")
    assert (status, answer) == (HTTPStatus.OK, {"status": "approved", "text": "Approved: Invoices to send"})
    assert world.decider.decided == [(notice.id, "approve", DIGEST, "paired device Test iPhone, from a notification")]
    assert world.decide(read["grant"], "approve")[0] == HTTPStatus.FORBIDDEN, "one use"
    assert world.decide(read["grant"], "reject")[0] == HTTPStatus.FORBIDDEN, "one use"
    assert len(world.decider.decided) == 1


def test_over_long_terms_are_never_direct_but_reject_is_always_allowed(world):
    world.decider.current = DecisionTerms("é" * (MAX_TERMS // 2) + "x", DIGEST)  # 1,401 bytes
    world.register(Phone(PHONE))
    _deal(world)
    read = world.push()[PHONE]
    assert read["direct"] is False
    assert "terms" not in read, "never cut: the review opens the app"
    status, answer = world.decide(read["grant"], "approve")
    assert (status, answer["status"]) == (HTTPStatus.FORBIDDEN, "refused")
    assert world.decider.decided == []
    status, answer = world.decide(read["grant"], "reject")
    assert (status, answer) == (HTTPStatus.OK, {"status": "rejected", "text": "Rejected: Invoices to send"})
    assert [d[1] for d in world.decider.decided] == ["reject"]


def test_terms_of_exactly_the_limit_are_direct_and_the_body_gives_way(world):
    world.decider.current = DecisionTerms("t" * MAX_TERMS, DIGEST)
    world.register(Phone(PHONE))
    world.emit(NoticeKind.DRAFT, "deal:2", "/contracts/deal", body="b" * 3000)
    read = world.push()[PHONE]
    assert (read["direct"], len(read["terms"])) == (True, MAX_TERMS)
    assert read["body"].endswith("…")


def test_stale_terms_are_refused_and_nothing_is_decided(world):
    world.register(Phone(PHONE))
    _deal(world, "deal:1")
    first = world.push()[PHONE]["grant"]
    world.decider.current = DecisionTerms(world.decider.current.text + " Plus one more.", "b" * 64)
    assert world.decide(first, "approve") == (HTTPStatus.CONFLICT, {"status": "refused", "error": CHANGED})
    _deal(world, "deal:2")
    second = world.push()[PHONE]
    assert world.decide(second["grant"], "reject", digest="c" * 64)[0] == HTTPStatus.CONFLICT, "not what it showed"
    _deal(world, "deal:3")
    third = world.push()[PHONE]
    world.decider.stale_on_decide = True  # changed between the check and the decision
    assert world.decide(third["grant"], "approve", digest="b" * 64)[0] == HTTPStatus.CONFLICT
    world.decider.current = None
    _deal(world, "deal:4")
    assert "grant" not in world.push()[PHONE], "nothing to decide: no grant"
    assert world.decider.decided == []


def test_a_notice_without_a_decider_gets_no_decision_grant(world):
    world.register(Phone(PHONE))
    _deal(world, "draft:other")
    assert "grant" not in world.push()[PHONE]


def test_the_signed_route_reaches_reply_and_decide(world):
    phone = Phone(PHONE)
    world.register(phone)
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    body = json.dumps({"grant": grant, "text": "Yes", "id": "r-9"}).encode()
    stamp = int(world.clock.now.timestamp())
    nonce = b64(hashlib.sha256(b"n1").digest()[:16])
    headers = signed_headers(phone.action_key, PHONE, "POST", PREFIX + "reply", body, stamp, nonce)
    lower = {k.lower(): v for k, v in headers.items()}
    assert world.service.device_action("reply", lower, body)[0] == HTTPStatus.OK
    assert world.service.device_action("reply", lower, body)[0] == HTTPStatus.UNAUTHORIZED, "the nonce, once"
    assert world.service.has_device_action("decide")
    world.service.push_feature = lambda: False
    assert not world.service.has_device_action("reply"), "dark with push_notices"


def test_a_damaged_grant_store_refuses_and_pushes_go_without_grants(world):
    world.register(Phone(PHONE))
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    store = GrantStore(world.service.pusher.directory)
    store.path.write_text("damaged", encoding="utf-8")
    with pytest.raises(GrantStoreError):
        world.reply(grant)
    assert store.path.read_text(encoding="utf-8") == "damaged", "never rewritten"
    world.emit(NoticeKind.HEINZEL, "heinzel:2", f"/heinzel?chat={SESSION}")
    read = world.push()[PHONE]
    assert "grant" not in read
    assert read["actions"] == ["reply"], "still pushed, it opens the app"


def test_the_grant_store_is_private_and_keeps_no_grant_id(world):
    world.register(Phone(PHONE))
    _chat(world)
    grant = world.push()[PHONE]["grant"]
    store = GrantStore(world.service.pusher.directory)
    assert store.path.stat().st_mode & 0o777 == 0o600
    assert grant not in store.path.read_text(encoding="utf-8")


def test_the_chat_session_comes_only_from_a_chat_route():
    def notice(route: str) -> Notice:
        return SimpleNamespace(route=route)  # type: ignore[return-value]

    assert chat_session(notice(f"/heinzel?chat={SESSION}&event=n-1")) == SESSION
    assert chat_session(notice("/contracts/x")) is None
    assert chat_session(notice("/heinzel?chat=../x")) is None


def test_the_kernels_reply_accepts_then_answers_as_the_paired_device(tmp_path):
    user = CurrentUser(tmp_path / "user")
    calls: list[tuple[str, dict, str, str]] = []

    class Kernel:
        def lets(self, _kind):
            record = SimpleNamespace(qualname="heinzel")
            return [(record, SimpleNamespace(name="chat")), (record, SimpleNamespace(name="answer-chat"))]

        def resolve(self, _kind):
            return user

        def invoke(self, operation, **values):
            context = user.context()
            calls.append((operation.name, values, context.authentication, context.credential_id))

    jobs: list = []
    reply = kernel_replier(Kernel(), jobs.append)  # type: ignore[arg-type]
    device = SimpleNamespace(device=PHONE, parent="paired-1")
    assert reply(device, SESSION, "r-1", "Yes") == (HTTPStatus.OK, {"status": "sent"})  # type: ignore[arg-type]
    assert calls == [
        (
            "chat",
            {"session_id": SESSION, "request_id": "r-1", "message": "Yes", "when_busy": "follow_up"},
            "web-device",
            "paired-1",
        )
    ]
    [job] = jobs
    job()
    assert calls[1] == ("answer-chat", {"session_id": SESSION, "request_id": "r-1"}, "web-device", "paired-1")
