"""The gates of consent and access: who approved what, whose token it is, what may run without a question."""

import asyncio
import base64
import contextlib
import json
import os
import threading
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import jwt
import psutil
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from starlette.datastructures import Headers

from heinzel import Event
from heinzel.heads import _kit
from heinzel.heads import mcp as mcp_head
from heinzel.heads.api import _auth, _serve
from heinzel.heads.mcp import _auth as _mcp_auth
from heinzel.heads.mcp import _schedule_approval, _tools
from heinzel.heads.web import _browser_bridge, _lifecycle, _pictures, _updates
from heinzel.kernel import HeinzelError
from heinzel.modules.ai.access import _chatgpt
from heinzel.modules.heinzel import (
    _autonomous_schedule,
    _connected_grants,
    _interactive_turn,
    _model_grants,
    _session_operations,
    _session_repository,
    _taken_up,
    _user_chat,
)
from heinzel.modules.heinzel import _connected_read_set_approvals as _connected_sets
from heinzel.modules.heinzel import _draft_workflow_operations as _draft_operations
from heinzel.modules.heinzel import _service as _playbook_service
from heinzel.modules.org import _attention_consent, _attention_service, _attention_store, _reminder_service
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.shot import _who
from heinzel.modules.system.claude import _scan
from heinzel.modules.system.client import _mcp_tokens
from heinzel.modules.system.config import _service as _config_service
from heinzel.modules.system.notify import _device_action
from heinzel.modules.system.runner.chat import _policy
from heinzel.modules.system.runner.chat import _service as _chat_service
from heinzel.modules.system.ui import _click
from heinzel.modules.system.ui._models import SaveOnClick
from heinzel.modules.ui.browser.cookie import _app_list
from heinzel.services.core import _approval, _claude_code
from heinzel.services.core._attention_models import Blind, CalendarEvents, Unread
from heinzel.services.core._identity import Authentication, CurrentUser, Principal
from heinzel.services.core._local_web import LocalWebRuntime
from tests._fail_closed import GONE, Case, Gate, assert_fails_closed, give, holes, ids, inner

pytestmark = pytest.mark.unit

_cookies = import_module("heinzel.modules.ui.browser.cookie._service")  # the package names a function so

NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)
OWNER, OTHER = Principal("u-" + "a" * 32), Principal("u-" + "b" * 32)
PROOF = "p" * 43


def identity(authentication="cli", principal=OWNER, permissions=("private:read", "private:write")):
    return SimpleNamespace(authentication=authentication, principal=principal, permissions=frozenset(permissions))


def signed_in(who):
    """`CurrentUser` as the gates ask it: `who`, or the refusal of a call nobody authenticated."""
    return SimpleNamespace(context=lambda: give(who), owner=lambda: OWNER)


STRANGERS = {
    "nobody": HeinzelError("no trusted head authenticated this call"),
    "another account": identity(principal=OTHER),
    "a paired agent": identity("mcp-token"),
    "no way of signing in": identity(""),
    "a call that may only read": identity(permissions=("private:read",)),
}


# ------------------------------------------------------------------------------------------------ approvals


def approval():
    intent = _approval.ApprovalIntent(
        owner=OWNER.id,
        audience="hz",
        session="s",
        action="activate",
        resource="x",
        arguments_hash="a" * 64,
        contract_revision=1,
        grant_revision=1,
        policy_revision=1,
    )
    record = _approval.ApprovalRecord(
        intent=intent,
        proof_hash=_approval.approval_proof_hash(PROOF),
        nonce=intent.arguments_hash,
        provenance="test",
        decision="approve",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=4),
    )
    return Case(proof=PROOF, record=record, expected=intent, principal=OWNER, now=NOW, revoked=False)


def ask_approval(evidence, _world):
    fields = dict(evidence)
    return _approval.verify_approval(
        *(fields[name] for name in ("proof", "record", "expected", "principal", "now")), revoked=fields["revoked"]
    )


def ask_confirmed(evidence, _world):
    confirmation = _approval.ApprovalConfirmation()
    asked = ("heinzel", "approve", evidence["asked"])
    if not evidence["confirmed"]:
        return confirmation.matches(*asked)
    with confirmation.using("heinzel", evidence["operation"], evidence["shown"]):
        return confirmation.matches(*asked)


def ask_terminal(evidence, world):
    asked = []
    issuer = SimpleNamespace(applied=lambda *_: False, review=lambda *_: {}, issue=lambda *_: give(evidence["issue"]))
    world.patch.setattr(mcp_head, "_confirm_schedule_on_tty", lambda _: asked.append(give(evidence["person"])))
    item = SimpleNamespace(
        record=SimpleNamespace(qualname="heinzel"), operation=SimpleNamespace(name="schedule-control")
    )
    arguments = {"session_id": "s", "action": "activate", **evidence["extra"]}
    done = _schedule_approval.authorize_mcp_schedule(
        SimpleNamespace(resolve=lambda _: issuer), item, arguments, local=evidence["local"]
    )
    assert asked, "the person was never asked"
    return done.get("approval_proof")


def ask_chat_action(evidence, _world):
    service = SimpleNamespace(_kernel=SimpleNamespace(provides=lambda _: evidence["issuer"]))
    _chat_service.ChatService._require_mcp_authorizable(service, SimpleNamespace(**evidence["action"]))
    return "passed"


def ask_owner_write(evidence, _world):
    crud = SimpleNamespace(repository=SimpleNamespace(principal_id=evidence["store"]))
    service = SimpleNamespace(chat=SimpleNamespace(current=signed_in(evidence["who"])), crud=crud)
    _autonomous_schedule.AutonomousSchedules._require_owner_write(service)
    return "passed"


def ask_daemon(evidence, _world):
    service = SimpleNamespace(chat=SimpleNamespace(current=signed_in(evidence["who"])))
    _autonomous_schedule.AutonomousSchedules._require_daemon_occurrence(service, evidence["when"])
    return "passed"


def ask_cookies(evidence, _world):
    service = SimpleNamespace(_send=lambda *_, **__: give(evidence["answer"]))
    return _cookies.CookieImport._consent(service, "import", None, {"example.org": 1})


def ask_forward(evidence, world):
    """A request for a list, as any local process may send it over the relay."""
    link = SimpleNamespace(request=lambda _: {"passed": "on"})
    world.patch.setattr(_cookies, "_bridge", lambda *_, **__: link)
    world.patch.setattr(_cookies, "book_of", lambda _: None)
    arguments = give(evidence["arguments"])
    return _cookies.forward(SimpleNamespace(), evidence["action"], arguments, app=evidence["app"])


def ask_listing(evidence, _world):
    """A list for a caller whose own grant, if any, is not good: only the person's press opens it."""

    def app(action, arguments):
        if action == "cookies_consent":
            return give(evidence["press"])
        return {"passed": "on"} if arguments["grant"] == "g" * 43 else {"state": "ungranted"}

    return _app_list.Listing(app, evidence["brought"])("cookies_profiles", {})


def ask_person(evidence, world):
    world.patch.setattr(_cookies, "caller_or_none", lambda: evidence["caller"])
    return _cookies.require_person(SimpleNamespace(resolve=lambda _: signed_in(evidence["who"])))


def ask_login(evidence, _world):
    def execute(*_args, **_named):
        text = give(evidence["status"])
        text = text if isinstance(text, str) else json.dumps(text, default=str)
        return SimpleNamespace(stdout=text, returncode=evidence["code"], truncated=evidence["cut"])

    _claude_code.require_subscription_login(Path("/claude"), execute)
    return "passed"


def ask_project(evidence, _world):
    folder = Path("/project").resolve()
    scanner = SimpleNamespace(_approvals={folder: evidence["project"]} if evidence["project"] != "none" else {})
    return _scan.Scanner._approved(scanner, "mail", folder)


APPROVALS = [
    Gate(
        function=_approval.verify_approval,
        ask=ask_approval,
        good=approval,
        parts=[],
        also={
            "another proof": (("proof",), "q" * 43),
            "no proof": (("proof",), ""),
            "a revoked one": (("revoked",), True),
            "another account": (("principal",), OTHER),
            "another action": (("expected", "action"), "delete"),
            "other arguments": (("expected", "arguments_hash"), "b" * 64),
            "another revision": (("expected", "grant_revision"), 2),
            "an expired one": (("now",), NOW + timedelta(minutes=4)),
            "one from the future": (("now",), NOW - timedelta(minutes=2)),
            "a time without a zone": (("now",), NOW.replace(tzinfo=None)),
        },
    ),
    Gate(
        function=_approval.ApprovalConfirmation.matches,
        ask=ask_confirmed,
        good=lambda: Case(confirmed=True, operation="approve", shown={"a": 1}, asked={"a": 1}),
        also={
            "nothing was confirmed": (("confirmed",), False),
            "another operation": (("operation",), "revoke"),
            "other arguments": (("asked",), {"a": 2}),
            "one more argument": (("asked",), {"a": 1, "b": None}),
            "arguments that are no JSON": (("asked",), {"a": float("nan")}),
        },
    ),
    Gate(
        function=_schedule_approval.authorize_mcp_schedule,
        ask=ask_terminal,
        good=lambda: Case(local=True, person=None, issue=PROOF, extra={}),
        also={
            "not from this terminal": (("local",), False),
            "the person says no": (("person",), HeinzelError("declined")),
            "no terminal": (("person",), OSError("no controlling terminal")),
            "a proof of its own": (("extra",), {"approval_proof": PROOF}),
            "no proof can be issued": (("issue",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_chat_service.ChatService._require_mcp_authorizable,
        ask=ask_chat_action,
        good=lambda: Case(
            issuer=True,
            action={"module": "heinzel", "operation": "schedule-control", "arguments": {"action": "activate"}},
        ),
        parts=[("action", "module"), ("action", "operation"), ("action", "arguments", "action")],
        also={
            "nobody can issue a proof": (("issuer",), False),
            "a proof of its own": (("action", "arguments"), {"action": "activate", "approval_proof": PROOF}),
            "deleting it": (("action", "arguments", "action"), "delete"),
        },
        refusal=HeinzelError,
        crash="a pending action is a `ChatAction`: its module and operation are text, its arguments JSON",
    ),
    Gate(
        function=_autonomous_schedule.AutonomousSchedules._require_owner_write,
        ask=ask_owner_write,
        good=lambda: Case(who=identity(), store=OWNER.id),
        parts=[("store",)],
        also={label: (("who",), who) for label, who in STRANGERS.items()},
        refusal=HeinzelError,
    ),
    Gate(
        function=_autonomous_schedule.AutonomousSchedules._require_daemon_occurrence,
        ask=ask_daemon,
        good=lambda: Case(who=identity("daemon"), when=NOW - timedelta(days=1000)),
        also={
            "nobody": (("who",), HeinzelError("no")),
            "a person": (("who",), identity()),
            "another account": (("who",), identity("daemon", OTHER)),
            "a time without a zone": (("when",), NOW.replace(tzinfo=None)),
            "a time in the future": (("when",), datetime(9999, 1, 1, tzinfo=UTC)),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_cookies.CookieImport._consent,
        ask=ask_cookies,
        good=lambda: Case(answer={"allowed": True, "grant": "g"}),
        parts=[("answer", "allowed"), ("answer", "grant")],
        also={
            "an empty answer": (("answer",), {}),
            "the person says no": (("answer",), {"allowed": False, "grant": "g"}),
            "no desktop app": (("answer",), HeinzelError("no app")),
        },
        refusal=HeinzelError,
        fine={"answer.grant: a truncated answer": "any text: the desktop app checks its own grant at the hand-over"},
    ),
    Gate(
        function=_cookies.forward,
        ask=ask_forward,
        good=lambda: Case(action="cookies_sites", arguments={"grant": "g" * 43, "profile": "Default"}, app=True),
        parts=[("action",), ("arguments",), ("arguments", "profile"), ("arguments", "grant")],
        also={
            "the desktop app, which agents drive": (("app",), False),
            "a path instead of a profile": (("arguments", "profile"), "../Default"),
            "no press in the app's window": (("arguments",), {"profile": "Default"}),
            "more than sites and counts": (("arguments", "values"), True),
            "values handed in": (("action",), "cookies_set"),
        },
        refusal=HeinzelError,
        crash="an action is the relay's `tool`, which `BrowserRelay._serve` takes only as text",
    ),
    Gate(
        function=_app_list.Listing.__call__,
        ask=ask_listing,
        good=lambda: Case(press={"allowed": True, "grant": "g" * 43}, brought=None),
        parts=[("press",), ("press", "allowed"), ("press", "grant")],
        also={
            "the person says no": (("press",), {"allowed": False}),
            "a grant beside a no": (("press", "allowed"), False),
            "a grant that is none": (("press", "grant"), "yes"),
            "a made-up grant, and a no": (("press",), {"allowed": False, "grant": "f" * 43}),
            "no Mac app": (("press",), HeinzelError("no app")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_app_list.app_profiles,
        ask=lambda evidence, _: _app_list.app_profiles(lambda *_: give(evidence["answer"])),
        good=lambda: Case(answer={"state": "listed", "profiles": [{"id": "Default", "name": "Person"}]}),
        parts=[("answer",), ("answer", "state"), ("answer", "profiles"), ("answer", "profiles", 0, "id")],
        also={
            "macOS keeps the app out": (("answer",), {"state": "blocked"}),
            "macOS still asks": (("answer",), {"state": "waiting"}),
            "no Chrome": (("answer",), {"state": "missing"}),
            "a list that is blocked too": (("answer", "state"), "blocked"),
            "a field nobody asked for": (("answer", "email"), "x@example.org"),
            "no Mac app": (("answer",), HeinzelError("no app")),
        },
        refusal=HeinzelError,
        fine={"answer.profiles: an empty list": "Chrome may have no profile: there is nothing to import"},
    ),
    Gate(
        function=_app_list.app_sites,
        ask=lambda evidence, _: _app_list.app_sites(lambda *_: give(evidence["answer"]), "Default"),
        good=lambda: Case(
            answer={"state": "listed", "sites": [{"site": "example.org", "cookies": 3}], "skipped": 0},
        ),
        parts=[
            ("answer",),
            *[("answer", part) for part in ("state", "sites", "skipped")],
            *[("answer", "sites", 0, part) for part in ("site", "cookies")],
        ],
        also={
            "macOS keeps the app out": (("answer",), {"state": "blocked"}),
            "a list that is blocked too": (("answer", "state"), "blocked"),
            "a cookie's value": (("answer", "sites", 0, "value"), "secret"),
            "a cookie's name": (("answer", "sites", 0, "name"), "sid"),
            "a host, not its site": (("answer", "sites", 0, "site"), "mail.example.org"),
            "no Mac app": (("answer",), HeinzelError("no app")),
        },
        refusal=HeinzelError,
        fine={"answer.sites: an empty list": "a profile may have no cookies: there is nothing to import"},
    ),
    Gate(
        function=_cookies.require_person,
        ask=ask_person,
        good=lambda: Case(caller=SimpleNamespace(kind="person", id="cli"), who=identity()),
        parts=[("caller", "kind"), ("caller", "id")],
        also={
            "no caller": (("caller",), None),
            "an agent": (("caller",), SimpleNamespace(kind="agent", id="cli")),
            **{label: (("who",), who) for label, who in STRANGERS.items() if label in {"nobody", "a paired agent"}},
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_claude_code.require_subscription_login,
        ask=ask_login,
        good=lambda: Case(
            status={"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}, code=0, cut=False
        ),
        parts=[("status", key) for key in ("loggedIn", "authMethod", "apiProvider")],
        sources=[("status",)],
        also={
            "it fails": (("code",), 1),
            "a cut answer": (("cut",), True),
            "an API key": (("status", "authMethod"), "apiKey"),
        },
        refusal=_claude_code.SubscriptionDeniedError,
    ),
    Gate(
        function=_claude_code.require_no_model_override,
        ask=lambda model, _: _claude_code.require_no_model_override(model) or "passed",
        good=lambda: None,
        also={"a model": ((), "opus"), "an empty name": ((), "")},
        refusal=_claude_code.SubscriptionDeniedError,
    ),
    Gate(
        function=_scan.Scanner._approved,
        ask=ask_project,
        good=lambda: Case(project={"hasTrustDialogAccepted": True, "enabledMcpjsonServers": ["mail"]}),
        parts=[("project", "hasTrustDialogAccepted"), ("project", "enabledMcpjsonServers")],
        also={
            "a project nobody opened": (("project",), "none"),
            "a server that was switched off": (
                ("project",),
                {
                    "hasTrustDialogAccepted": True,
                    "enableAllProjectMcpServers": True,
                    "disabledMcpjsonServers": ["mail"],
                },
            ),
        },
    ),
]


# ------------------------------------------------------------------------------------------------ approved before

RECORD = approval()["record"]
KINDS = {
    "schedule": ("agent.schedule-proposed", "agent.schedule-approved", "agent.schedule-revoked"),
    "read": ("connected.proposed", "connected.approved", "connected.revoked"),
    "set": ("connected-set.reviewed", "connected-set.approved", "connected-set.revoked"),
    "model": ("model.grant-proposed", "model.grant-approved", "model.grant-revoked"),
}


def event(kind, key, seq, data=None, ts=NOW):
    return SimpleNamespace(kind=kind, key=key, seq=seq, data=data or {}, ts=ts, turn=None)


def history(kind):
    """What a session holds of one approval: the proposal, the proof that was issued, the approval that used it."""
    proposed, approved, _ = KINDS[kind]
    issued = RECORD.model_dump(mode="json")
    used = {
        "proof_hash": RECORD.proof_hash,
        "consumed_nonce": RECORD.nonce,
        "intent": issued["intent"],
        "provenance": RECORD.provenance,
    }
    return Case(
        proposed=event(proposed, "r", 1, ts=NOW - timedelta(minutes=2)),
        issued=event("approval.issued", RECORD.proof_hash, 2, issued, NOW - timedelta(minutes=1)),
        approved=event(approved, RECORD.nonce, 3, used),
        more=[],
        now={"what": "x"},
    )


def damage(kind):
    """Every way in which that history no longer proves an approval."""
    _, approved, revoked = KINDS[kind]
    again = event(approved, "other", 9, {"consumed_nonce": RECORD.nonce})
    found = {
        "it was never proposed": (("proposed",), None),
        "no proof was issued": (("issued",), None),
        "it was never approved": (("approved",), None),
        "the proof is no record": (("issued", "data"), {}),
        "a cut record": (("issued", "data"), {"nonce": RECORD.nonce}),
        "the record says no": (("issued", "data", "decision"), "decline"),
        "the record is of another proof": (("issued", "data", "proof_hash"), "c" * 64),
        "another nonce was used": (("approved", "data", "consumed_nonce"), "c" * 64),
        "no nonce was used": (("approved", "data", "consumed_nonce"), None),
        "another intent": (("approved", "data", "intent"), {}),
        "another provenance": (("approved", "data", "provenance"), "elsewhere"),
        "it was used after its end": (("approved", "ts"), NOW + timedelta(minutes=5)),
        "it was used before it was issued": (("approved", "ts"), NOW - timedelta(minutes=2)),
        "the approval came before the proof": (("approved", "seq"), 1),
        "the nonce was used twice": (("more",), [again]),
        "it was revoked": (("more",), [event("approval.revoked", RECORD.nonce, 9)]),
    }
    if kind in {"read", "set"}:
        found["the read was revoked"] = (("more",), [event(revoked, "r", 9)])
    if kind != "model":
        found["it changed since"] = (("now",), {"what": "y"})
    return found


class Saved:
    """One saved proposal, equal by what it says."""

    request_id = "r"
    proposal = SimpleNamespace(owner="o", session="s", model_dump=lambda **_: {"what": "x"})

    def __init__(self, said):
        self.said = said

    def __eq__(self, other):
        return isinstance(other, Saved) and self.said == other.said

    __hash__ = None  # type: ignore[assignment]

    def model_dump(self, **_named):
        return self.said


def ask_saved(kind):
    def ask(evidence, world):
        events = [evidence[name] for name in ("proposed", "issued", "approved") if evidence[name] is not None]
        events += evidence["more"]
        saved, now = Saved({"what": "x"}), Saved(evidence["now"])
        crud = SimpleNamespace(
            repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=events), principal_id=OWNER.id),
            read_body=lambda *_: saved.said,
        )
        same = {"_intent": lambda *_: RECORD.intent, "_body": lambda *_: saved, "crud": crud}
        if kind == "schedule":
            world.patch.setattr(
                _autonomous_schedule, "ScheduleBinding", SimpleNamespace(model_validate=lambda _: saved)
            )
            world.patch.setattr(_autonomous_schedule, "_same_binding", lambda left, right: left == right)
            service = SimpleNamespace(**same, current=lambda *_: now, _paused=lambda *_: False)
            service._saved = lambda *_: give(saved if evidence["proposed"] else HeinzelError("no proposal"))
            return _autonomous_schedule.AutonomousSchedules.approved(service, "s", "r")
        if kind == "read":
            bodies = {id(evidence["approved"]): saved}
            service = SimpleNamespace(
                crud=crud, _intent=same["_intent"], _body=lambda _s, one: bodies.get(id(one), now)
            )
            return _connected_grants.ConnectedReadGrants.approved(service, "s")
        if kind == "set":
            world.patch.setattr(_connected_sets, "ReadSetReview", SimpleNamespace(model_validate=lambda _: saved))
            world.patch.setattr(_connected_sets, "read_set_intent", lambda _: RECORD.intent)
            latest = SimpleNamespace(model_dump=lambda **_: evidence["now"])
            sets = SimpleNamespace(owner="o", latest=lambda _: latest)
            return _connected_sets.ConnectedReadSetApprovals.approved(SimpleNamespace(crud=crud, sets=sets), "s")
        service = SimpleNamespace(**same)
        service._latest = lambda *args: _model_grants.ModelGrants._latest(service, *args)
        return _model_grants.ModelGrants.approved(service, "s")

    return ask


def ask_current_read(evidence, _world):
    """The approved read, asked for again just before it runs."""
    review = SimpleNamespace(said=evidence["review"], fixed_arguments={})
    service = SimpleNamespace(
        approved=lambda _: give(evidence["approved"]),
        _observe=lambda *_: (give(evidence["binding"]), review),
        _arguments=lambda _: {},
        _same_review=lambda _grant, seen: seen.said == "as approved",
    )
    grant = Saved({"what": "x"})
    grant.capability, grant.method, grant.binding_sha256 = "mail", "search", "a" * 64
    if isinstance(evidence["approved"], Saved):
        vars(evidence["approved"]).update({k: v for k, v in vars(grant).items() if k != "said"})
    _connected_grants.ConnectedReadGrants.verify_approved(service, "s", grant)
    return "passed"


def ask_after_read(evidence, world):
    """The lease of a read that has just run."""
    seen = SimpleNamespace(fixed_arguments={"q": evidence["asked"]}, said=evidence["review"])
    world.patch.setattr(_connected_grants, "_review_lease", lambda _: give(evidence["lease"]) or seen)
    service = SimpleNamespace(_same_review=lambda _grant, now: now.said == "as approved")
    fixed = _connected_grants.arguments_hash({"q": "x"})
    _connected_grants.ConnectedReadGrants._verify_read_lease(service, object(), object(), fixed)
    return "passed"


def ask_sent_file(evidence, world):
    file = world.tmp / "report.md"
    if evidence["there"]:
        file.write_text("x" * evidence["size"])
    if evidence["link"]:
        file.rename(world.tmp / "other.md")
        file.symlink_to(world.tmp / "other.md")
    return _playbook_service.HeinzelService._approved_text("weekly", file)[0]


def ask_bound(evidence, world):
    world.patch.setattr(_reminder_service.Profile, "selected", lambda: SimpleNamespace(identity="p1"))
    if evidence is None:
        world.patch.delenv("HZ_REMINDER_PROFILE", raising=False)
    else:
        world.patch.setenv("HZ_REMINDER_PROFILE", evidence)
    _reminder_service.verify_binding()
    return "passed"


CLIENT, NONCE, ISSUER = "oaiapp_fictional", "n" * 22, _chatgpt.ISSUER
SIGNING, FORGED = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))


def identity_claims():
    return {"iss": ISSUER, "aud": CLIENT, "sub": "user", "nonce": NONCE, "exp": 4_102_444_800, "iat": 1}


def ask_identity(evidence, world):
    published = jwt.algorithms.RSAAlgorithm.to_jwk(SIGNING.public_key(), as_dict=True) | {"kid": "k", "use": "sig"}
    keys = {"keys": [published]} if evidence["keys"] is None else evidence["keys"]
    world.patch.setattr(jwt.PyJWKClient, "fetch_data", lambda _self: give(keys))
    token = evidence["token"]
    if token == "signed":
        claims = {name: value for name, value in evidence["claims"].items() if value is not GONE}
        payload = json.dumps(claims, default=str).encode()  # raw: `jwt.encode` itself refuses odd claims
        token = jwt.api_jws.encode(payload, evidence["key"], evidence["algorithm"], headers={"kid": "k"})
    _chatgpt._verify_web_identity(SimpleNamespace(id_token=token, client_id=CLIENT), NONCE)
    return "passed"


def ask_journal(damaged, world):
    """A real approval journal with a revocation at its end, damaged on disk, read as every approval is."""
    current = CurrentUser(world.tmp / "identity")
    with current.local("cli"):
        repository = _session_repository.PersonalSessionRepository(current)
        session = repository.reserve("request-1", "a" * 64)
        with repository._store("control").writer(session) as writer:
            for number, kind in enumerate(("approval.issued", "model.grant-approved", "approval.revoked")):
                writer.append(kind, key=f"k{number}", data={"number": number})
        journal = next(world.tmp.rglob(f"control/{session}/session.jsonl"))
        journal.write_bytes(damaged(journal.read_bytes()))
        return [event.kind for event in repository.control_read(session).events]


def lines(data):
    return data.splitlines(keepends=True)


READS = [
    Gate(
        function=_session_repository._verified,
        ask=ask_journal,
        good=lambda: lambda data: data,
        also={
            "the revocation at its end is gone": ((), lambda data: b"".join(lines(data)[:-1])),
            "a cut line": ((), lambda data: data[:-9]),
            "a changed byte": ((), lambda data: data.replace(b'"number":1', b'"number":7')),
            "a line is missing": ((), lambda data: lines(data)[0] + lines(data)[2]),
            "two lines changed places": ((), lambda data: lines(data)[1] + lines(data)[0] + lines(data)[2]),
            "a line is there twice": ((), lambda data: data + lines(data)[-1]),
            "a line of something else": ((), lambda data: data + b"{}\n"),
            "nothing is in it": ((), lambda _: b""),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_chatgpt._verify_web_identity,
        ask=ask_identity,
        good=lambda: Case(token="signed", claims=identity_claims(), key=SIGNING, algorithm="RS256", keys=None),
        parts=[("claims", name) for name in ("iss", "aud", "nonce")],
        also={
            **{f"no {name}": (("claims", name), GONE) for name in ("iss", "aud", "sub", "nonce", "exp")},
            "another attempt": (("claims", "nonce"), "m" * 22),
            "another app": (("claims", "aud"), "oaiapp_other"),
            "another issuer": (("claims", "iss"), "https://evil.example"),
            "it expired": (("claims", "exp"), 1),
            "a forged signature": (("key",), FORGED),
            "no signature": ((), Case(token="signed", claims=identity_claims(), key=None, algorithm="none", keys=None)),
            "signed with a password": (
                (),
                Case(token="signed", claims=identity_claims(), key="p" * 64, algorithm="HS256", keys=None),
            ),
            "no identity": (("token",), None),
            "an empty one": (("token",), ""),
            "a cut one": (("token",), "eyJhbGciOiJSUzI1NiJ9.e30"),
            "OpenAI names no keys": (("keys",), {"keys": []}),
            "OpenAI's keys can't be read": (("keys",), jwt.PyJWKClientConnectionError("no network")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_connected_grants.ConnectedReadGrants.verify_approved,
        ask=ask_current_read,
        good=lambda: Case(approved=Saved({"what": "x"}), binding="a" * 64, review="as approved"),
        parts=[("binding",), ("review",)],
        also={
            "another grant": (("approved",), Saved({"what": "y"})),
            "no grant any more": (("approved",), HeinzelError("revoked")),
            "the source can't be asked": (("binding",), HeinzelError("signed out")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_connected_grants.ConnectedReadGrants._verify_read_lease,
        ask=ask_after_read,
        good=lambda: Case(lease=None, asked="x", review="as approved"),
        parts=[("review",)],
        also={"other arguments": (("asked",), "y"), "the lease is gone": (("lease",), RuntimeError("closed"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_playbook_service.HeinzelService._approved_text,
        ask=ask_sent_file,
        good=lambda: Case(there=True, size=3, link=False),
        also={
            "no file": (("there",), False),
            "a link": (("link",), True),
            "too large": (("size",), _playbook_service._measure.MAX_SENT_BYTES + 1),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_reminder_service.verify_binding,
        ask=ask_bound,
        good=lambda: "p1",
        also={"no binding": ((), None), "an empty one": ((), ""), "another profile": ((), "p2")},
        refusal=HeinzelError,
    ),
]

SAVED = [
    Gate(
        function=function,
        ask=ask_saved(kind),
        good=lambda kind=kind: history(kind),
        also=damage(kind),
        refusal=HeinzelError,
    )
    for kind, function in (
        ("schedule", _autonomous_schedule.AutonomousSchedules.approved),
        ("read", _connected_grants.ConnectedReadGrants.approved),
        ("set", _connected_sets.ConnectedReadSetApprovals.approved),
        ("model", _model_grants.ModelGrants.approved),
    )
]


# ------------------------------------------------------------------------------------------------ tokens, signatures

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
PATH = _device_action.PREFIX + "extend"
SCOPE = "attention"


def unpadded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def device_request():
    device = SimpleNamespace(
        action_key=unpadded(KEY.public_key().public_bytes_raw()),
        registered=NOW - timedelta(days=1),
        action_used=None,
        parent="parent",
        action_scopes=[SCOPE],
    )
    return Case(
        device=device, key=KEY, stamp=int(NOW.timestamp()), nonce="n" * 22, body=b"{}", signed=b"{}", paired=True,
        claim=None, scope=SCOPE, path=PATH, drop="",
    )  # fmt: skip


def ask_device(evidence, _world):
    name = "12345678-1234-1234-1234-123456789abc"
    message = _device_action.canonical(name, "POST", PATH, evidence["stamp"], evidence["nonce"], evidence["signed"])
    headers = {
        _device_action.HEADER_DEVICE: name,
        _device_action.HEADER_TIMESTAMP: str(evidence["stamp"]),
        _device_action.HEADER_NONCE: evidence["nonce"],
        _device_action.HEADER_SIGNATURE: unpadded(evidence["key"].sign(message)),
    }
    headers.pop(evidence["drop"], None)
    pusher = SimpleNamespace(action_device=lambda _: give(evidence["device"]), update_action=lambda *_: None)
    check = _device_action.DeviceActionCheck(
        pusher,
        lambda *_: give(evidence["paired"]),
        SimpleNamespace(claim=lambda *_: give(evidence["claim"])),
        lambda: NOW,
    )
    return check.verify(
        method="POST", path=evidence["path"], headers=headers, body=evidence["body"], scope=evidence["scope"]
    )


TOKEN = _mcp_tokens.PREFIX + "x" * 43


def mcp_tokens(evidence):
    record = _mcp_tokens.McpToken(
        id="t1",
        actor="codex",
        scope="write",
        created=NOW - timedelta(days=1),
        expires=evidence["expires"],
        last_used=NOW,
        sha256=evidence["digest"],
    )
    tokens = SimpleNamespace(
        tokens=lambda: give(evidence["store"]) or [record],
        _clock=lambda: NOW,
        _device_stands=lambda _record: evidence["stands"],
    )
    tokens.verify = lambda token: _mcp_tokens.McpTokens.verify(tokens, token)
    return tokens


SETTINGS = _policy.SettingNames(known=frozenset({"ui.theme", "ui.guarded"}), harmless=frozenset({"ui.theme"}))
"""The settings of an hz with two of them, one of which only the person sets."""


def one_token():
    return Case(token=TOKEN, digest=_mcp_tokens.digest(TOKEN), expires=NOW + timedelta(days=1), store=None, stands=True)


TOKENS_ODD = {
    "another token": (("token",), _mcp_tokens.PREFIX + "y" * 43),
    "no token": (("token",), ""),
    "a token of another kind": (("token",), "x" * 43),
    "an expired one": (("expires",), NOW),
    "one made on a device that was removed": (("stands",), False),
    "a store that can't be read": (("store",), OSError("denied")),
}


def ask_mcp_head(evidence, _world):
    return asyncio.run(_mcp_auth.TokenVerifier(tokens=mcp_tokens(evidence)).verify_token(evidence["token"]))


def ask_http_call(evidence, world):
    access = evidence["access"]
    ran = []
    world.patch.setattr(mcp_head, "get_access_token", lambda: access)
    world.patch.setattr(mcp_head, "mark_authenticated_presence", lambda *_: None)
    world.patch.setattr(mcp_head, "_is_schedule_approval", lambda *_: evidence["schedule"])
    world.patch.setattr(mcp_head, "_run_for_agent", lambda *_: ran.append(1) or "ran")
    world.patch.setattr(mcp_head, "_content", lambda answer: answer)
    kernel = SimpleNamespace(resolve=lambda _: SimpleNamespace(using=lambda _identity: contextlib.nullcontext()))
    item = SimpleNamespace(
        name="x", record=SimpleNamespace(qualname="x"), operation=SimpleNamespace(read_only=False, name="x")
    )
    try:
        return _tools.authorized_http_call(kernel, item, {})
    finally:
        assert not (ran and evidence["schedule"]), "a schedule was approved over HTTP"


def ask_session(evidence, _world):
    request = SimpleNamespace(state=SimpleNamespace())
    return _auth.authorized(request, evidence["header"], b"Bearer right", lambda _token: evidence["device"])


def ask_bridge(evidence, _world):
    slot = SimpleNamespace(_lock=threading.Lock(), _token=evidence["token"], _connected=0)
    return _browser_bridge.BridgeSlot.admit(slot, evidence["given"])


def ask_place(evidence, _world):
    slot = _browser_bridge.BridgeSlot("session", None) if evidence["slot"] else None
    if slot is not None:
        slot._token = evidence["token"]
    return _browser_bridge._Place(None, [], slot, evidence["token"]).admits(evidence["given"])


def ask_origin(evidence, _world):
    ran = []
    runtime = SimpleNamespace(_origin_lock=threading.Lock(), loaded_origins=evidence["origins"])
    allowed = LocalWebRuntime.register_if_origin_allowed(runtime, "https://x.example", lambda: ran.append(1))
    assert bool(ran) is allowed
    return allowed


def ask_headers(headers, _world):
    return _kit.request_refusal(
        Headers(raw=[(k.encode(), v.encode()) for k, v in headers]), frozenset({"127.0.0.1"}), 80
    )


def ask_automatic(evidence, _world):
    settings = SimpleNamespace(**evidence["settings"])
    _updates._refuse_automatic(
        SimpleNamespace(fresh_settings=lambda: settings),
        SimpleNamespace(url=SimpleNamespace(hostname=evidence["host"])),
        restartable=evidence["restartable"],
        busy=lambda: give(evidence["busy"]),
        meeting=lambda _: give(evidence["meeting"]),
    )
    return "passed"


ACCESS = [
    Gate(
        function=_device_action.DeviceActionCheck.verify,
        ask=ask_device,
        good=device_request,
        also={
            "an unknown device": (("device",), None),
            "the devices can't be read": (("device",), OSError("denied")),
            "a device without a key": (("device", "action_key"), None),
            "signed by another key": (("key",), Ed25519PrivateKey.from_private_bytes(bytes(32))),
            "another body": (("body",), b"[]"),
            "an old request": (("stamp",), int(NOW.timestamp()) - 301),
            "a request from the future": (("stamp",), int(NOW.timestamp()) + 301),
            "no longer paired": (("paired",), False),
            "nobody knows whether it is paired": (("paired",), OSError("denied")),
            "a device without a parent": (("device", "parent"), None),
            "unused for a month": (("device", "registered"), NOW - timedelta(days=31)),
            "a used nonce": (("claim",), _device_action.DeviceActionRefusedError(401, "nonce")),
            "the nonces can't be read": (("claim",), _device_action.NonceStoreError("damaged")),
            "another scope": (("scope",), "calendar"),
            "another path": (("path",), "/api/other"),
            **{
                f"no {name}": (("drop",), name)
                for name in (_device_action.HEADER_NONCE, _device_action.HEADER_SIGNATURE)
            },
        },
        refusal=_device_action.DeviceActionRefusedError,
    ),
    Gate(
        function=_device_action._verify_signature,
        ask=lambda e, _: _device_action._verify_signature(e["device"], b"m", e["signature"]) or "passed",
        good=lambda: Case(
            device=SimpleNamespace(action_key=unpadded(KEY.public_key().public_bytes_raw())),
            signature=unpadded(KEY.sign(b"m")),
        ),
        also={
            "no key": (("device", "action_key"), None),
            "a cut key": (("device", "action_key"), "abc"),
            "no signature": (("signature",), ""),
            "another signature": (("signature",), unpadded(KEY.sign(b"n"))),
        },
        refusal=_device_action.DeviceActionRefusedError,
    ),
    Gate(
        function=_mcp_tokens.McpTokens.verify,
        ask=lambda e, _: mcp_tokens(e).verify(e["token"])[0],
        good=one_token,
        also=TOKENS_ODD,
    ),
    Gate(function=_mcp_auth.TokenVerifier.verify_token, ask=ask_mcp_head, good=one_token, also=TOKENS_ODD),
    Gate(
        function=_tools.authorized_http_call,
        ask=ask_http_call,
        good=lambda: Case(
            access=SimpleNamespace(subject="codex", client_id="t1", scopes=[mcp_head.WRITE]), schedule=False
        ),
        also={
            "no token": (("access",), None),
            "a token that may only read": (("access", "scopes"), []),
            "approving a schedule": (("schedule",), True),
        },
        refusal=mcp_head.ToolError,
    ),
    Gate(
        function=_auth.authorized,
        ask=ask_session,
        good=lambda: Case(header="Bearer right", device=None),
        also={
            "another token": (("header",), "Bearer wrong"),
            "no header": (("header",), ""),
            "no token": (("header",), "Bearer "),
            "another scheme": ((), Case(header="Basic right", device="phone")),
        },
    ),
    Gate(
        function=_auth.validate_auth,
        ask=lambda e, _: _auth.validate_auth(e["head"], e["token"], None, None) or "passed",
        good=lambda: Case(head="web", token="t"),
        also={
            "no token": (("token",), None),
            "an empty token": (("token",), ""),
            "another head": (("head",), "other"),
            "a private head without a credential": (("head",), _auth.API_PRIVATE),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_serve.exposure_refusal,
        ask=lambda e, _: _serve.exposure_refusal(e["host"], e["names"]),
        good=lambda: Case(host="127.0.0.1", names=[]),
        also={
            "every interface": (("host",), "0.0.0.0"),  # noqa: S104 - what must be refused
            "every interface, in IPv6": (("host",), "::"),
            "no host": (("host",), ""),
            "another name": (("names",), ["mac.example"]),
        },
        refused=bool,
    ),
    Gate(
        function=_mcp_tokens.require_reachable_only_as_asked,
        ask=lambda e, _: (
            _mcp_tokens.require_reachable_only_as_asked(e["host"], expose=e["expose"], allowed_hosts=e["names"])
            or "passed"
        ),
        good=lambda: Case(host="127.0.0.1", expose=False, names=()),
        also={
            "every interface": (("host",), "0.0.0.0"),  # noqa: S104 - what must be refused
            "no host": (("host",), ""),
            "without the names": (("expose",), True),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_kit.refusal,
        ask=lambda e, _: _kit.refusal(e["host"], e["origin"], frozenset({"127.0.0.1"}), 80, e["site"]),
        good=lambda: Case(host="127.0.0.1", origin="http://127.0.0.1", site="same-origin"),
        also={
            "another host": (("host",), "evil.example"),
            "no host": (("host",), ""),
            "a host with a path": (("host",), "127.0.0.1/x"),
            "another origin": (("origin",), "https://evil.example"),
            "an origin of nothing": (("origin",), "null"),
            "an empty origin": (("origin",), ""),
            "a request of another page": (("site",), "cross-site"),
            "a site nobody knows": (("site",), "new-kind"),
        },
        refused=bool,
    ),
    Gate(
        function=_kit.request_refusal,
        ask=ask_headers,
        good=lambda: [("host", "127.0.0.1"), ("origin", "http://127.0.0.1")],
        also={
            "no host": ((), []),
            "two hosts": ((), [("host", "127.0.0.1"), ("host", "evil.example")]),
            "two origins": (
                (),
                [("host", "127.0.0.1"), ("origin", "http://127.0.0.1"), ("origin", "https://evil.example")],
            ),
        },
        refused=bool,
    ),
    Gate(
        function=_browser_bridge.BridgeSlot.admit,
        ask=ask_bridge,
        good=lambda: Case(token="t", given="t"),
        also={
            "another token": (("given",), "x"),
            "no token was made": ((), Case(token=None, given="")),
            "an empty one": (("given",), ""),
        },
    ),
    Gate(
        function=_browser_bridge._Place.admits,
        ask=ask_place,
        good=lambda: Case(slot=False, token="t", given="t"),
        also={
            "another token": (("given",), "x"),
            "no token was made": ((), Case(slot=False, token=None, given="")),
            "another token than the slot's": ((), Case(slot=True, token="t", given="x")),
            "a slot without one": ((), Case(slot=True, token=None, given="")),
        },
    ),
    Gate(
        function=LocalWebRuntime.register_if_origin_allowed,
        ask=ask_origin,
        good=lambda: Case(origins=frozenset({"https://x.example"})),
        also={
            "nothing is allowed": (("origins",), frozenset()),
            "another one": (("origins",), frozenset({"https://y"})),
        },
    ),
    Gate(
        function=_updates._refuse_automatic,
        ask=ask_automatic,
        good=lambda: Case(
            settings={"auto_update": True, "update_check": True, "update_channel": "stable"},
            host="127.0.0.1",
            restartable=True,
            busy=False,
            meeting=False,
        ),
        also={
            "another computer": (("host",), "mac.example"),
            "no host": (("host",), None),
            "not to be restarted": (("restartable",), False),
            "automatic updates are off": (("settings", "auto_update"), False),
            "the check is off": (("settings", "update_check"), False),
            "a development version": (("settings", "update_channel"), "main"),
            "something runs": (("busy",), True),
            "nobody knows whether something runs": (("busy",), OSError("denied")),
            "a meeting": (("meeting",), True),
            "the calendar can't be read": (("meeting",), TimeoutError("slow")),
        },
        refusal=HTTPException,
    ),
]


# ------------------------------------------------------------------------------------------------ a picture of a page


def ask_picture_session(evidence, _world):
    """What the web head takes a token for, once it opened a session for one picture."""
    now = [0.0]
    pictures = _pictures.Pictures(lambda: now[0])
    token = pictures.open()
    for _ in range(evidence["opened later"]):
        pictures.open()
    if evidence["ended"]:
        pictures.end(token)
    now[0] = evidence["after"]
    server = _pictures.Pictures(lambda: now[0]) if evidence["restarted"] else pictures
    key = server.accept(evidence["presented"](token))
    assert key is None or type(key) is _kit.PictureKey, "any other key opens more than looking"
    return key


def ask_command_line(evidence, _world):
    _who.require_person(signed_in(evidence["who"]))
    return "passed"


def running(*command, pid=5, terminal=None):
    """One process: its command and its terminal, or how reading them fails."""
    return {"pid": pid, "command": list(command), "terminal": terminal}


def hidden(pid):
    """A process that only its own account may read."""
    return {"pid": pid, "command": psutil.AccessDenied(pid), "terminal": psutil.AccessDenied(pid)}


def ask_started_by(evidence, _world):
    """`hz shot` below these processes, its own first; `server` is the number the web server gave."""

    def process(one):
        return SimpleNamespace(
            pid=one["pid"], cmdline=lambda: give(one["command"]), terminal=lambda: give(one["terminal"])
        )

    _who.require_no_service(evidence["server"], lambda: [process(one) for one in give(evidence["above"])])
    return "passed"


SHOT = running("/x/bin/python3", "/x/bin/hz", "shot", "heinzel")
PROGRAM, LAUNCHD = running("/Applications/Editor", pid=6), hidden(1)
DAEMON = running("/x/heinzel/bin/python3", "-m", "heinzel", "system", "daemon", "serve", pid=7)
WEB, WEB_PID = running("/x/bin/python3", "/x/bin/hz", "ui", "serve", "--port", "1", pid=80), 80
JOB = running("/x/bin/python3", "/x/bin/hz", "system", "daemon", "run-job", "acme:look", pid=8)

PICTURES = [
    Gate(
        function=_pictures.Pictures.accept,
        ask=ask_picture_session,
        good=lambda: Case(
            presented=str,
            after=_pictures.LASTS_SECONDS - 1,
            ended=False,
            restarted=False,
            **{"opened later": _pictures.AT_ONCE - 1},
        ),
        also={
            "no token": (("presented",), lambda _: ""),
            "another token": (("presented",), lambda _: "k" * 43),
            "a cut token": (("presented",), lambda token: token[:-1]),
            "a token and more": (("presented",), lambda token: f"{token} "),
            "what the server keeps of it": (("presented",), _pictures.key_of),
            "its time is over": (("after",), _pictures.LASTS_SECONDS),
            "a time that is no number": (("after",), float("nan")),
            "its picture is taken": (("ended",), True),
            "the server started again": (("restarted",), True),
            "too many came after it": (("opened later",), _pictures.AT_ONCE),
        },
    ),
    Gate(
        function=_kit.picture_refusal,
        ask=lambda e, _: _kit.picture_refusal(e["method"], e["path"]),
        good=lambda: Case(method="GET", path="/api/heinzel/list"),
        parts=[("method",)],
        also={
            **{f"a {method}": (("method",), method) for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "get")},
            "the notices, which it could claim": (("path",), "/api/system/notify/stream"),
            "the notices outside /api": (("path",), "/system/notify/stream"),
            "the notices with slashes at the end": (("path",), "/api/system/notify/stream//"),
            "a chat on another computer": (("path",), "/api/there/ws-1/hz-1/heinzel/session"),
        },
        refused=bool,
        crash="a request's method and path are text",
    ),
    Gate(
        function=_who.require_person,
        ask=ask_command_line,
        good=lambda: Case(who=identity("cli")),
        parts=[("who", "authentication")],
        also={
            "nobody": (("who",), HeinzelError("no trusted head authenticated this call")),
            "who it is can't be read": (("who",), OSError("denied")),
            **{f"by {way}": (("who", "authentication"), way) for way in get_args(Authentication) if way != "cli"},
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_who.require_no_service,
        ask=ask_started_by,
        good=lambda: Case(server=WEB_PID, above=[SHOT, PROGRAM, LAUNCHD]),
        also={
            "the background service": (("above", 1), DAEMON),
            "a job whose service is gone": (("above", 1), JOB),
            "the web server": (("above", 1), WEB),
            "the web server under another name": (("above", 1), running("renamed", pid=WEB_PID)),
            "the web server, which can't be read": (("above", 1), hidden(WEB_PID)),
            "the web server gave no number": ((), Case(server=None, above=[SHOT, WEB, LAUNCHD])),
            "hz itself is the service": (("above", 0), DAEMON),
            "a program of the service": (("above",), [SHOT, PROGRAM, DAEMON, LAUNCHD]),
            "a process between them can't be read": (("above",), [SHOT, hidden(9), DAEMON, LAUNCHD]),
            "a process between them is over": (
                ("above",),
                [SHOT, PROGRAM | {"command": psutil.NoSuchProcess(6)}, DAEMON, LAUNCHD],
            ),
            "the processes can't be read": (("above",), psutil.AccessDenied(5)),
            "no process at all": (("above",), []),
            "a process that can't be read": (("above", 1), hidden(9)),
        },
        refusal=HeinzelError,
        fine={
            "above: no process at all": "`_chain` begins with this very process",
            "above.1: a process that can't be read": "another account's, as launchd is above every program: "
            "hz's services run as the person, who can read their own",
        },
    ),
    Gate(
        function=_who.require_no_service,
        ask=ask_started_by,
        good=lambda: Case(server=WEB_PID, above=[SHOT, running("/bin/zsh", terminal="/dev/ttys001"), WEB, LAUNCHD]),
        also={
            "no terminal between them": (("above", 1, "terminal"), None),
            "an empty terminal": (("above", 1, "terminal"), ""),
            "the terminal can't be read": (("above", 1, "terminal"), psutil.AccessDenied(5)),
            "the terminal is above the service": (
                ("above",),
                [SHOT, WEB, running("/bin/zsh", terminal="/dev/ttys001"), LAUNCHD],
            ),
            "the service has a terminal": (("above", 1), WEB | {"terminal": "/dev/ttys001"}),
        },
        refusal=HeinzelError,
    ),
]

# ------------------------------------------------------------------------------------------------ without a question


def ask_setting(evidence, _world):
    service = SimpleNamespace(_kernel=SimpleNamespace(resolve=lambda _: signed_in(evidence["who"])))
    field = SimpleNamespace(json_schema_extra={"x-private": True})
    return _config_service.ConfigService._permitted(service, field, write=True)


def ask_terminal_file(evidence, _world):
    if evidence == "a pipe":
        ends = os.pipe()
        try:
            _schedule_approval.require_controlling_tty(ends[0])
        finally:
            for end in ends:
                os.close(end)
    elif evidence == "/dev/null":
        with Path("/dev/null").open("rb") as null:
            _schedule_approval.require_controlling_tty(null.fileno())
    else:
        ends = os.openpty()
        try:
            _schedule_approval.require_controlling_tty(ends[1])
        finally:
            for end in ends:
                os.close(end)
    return "passed"


QUESTIONS = [
    Gate(
        function=_click.consent_of,
        ask=lambda choice, _: _click.consent_of("crm:done", choice),
        good=lambda: SaveOnClick(on=True, allowed=["crm:done"]),
        also={
            "no choice was made": ((), None),
            "it is off": ((), SaveOnClick(on=False, allowed=["crm:done"])),
            "another action": ((), SaveOnClick(on=True, allowed=["crm:undo"])),
        },
        refused=lambda how: how != "click",
    ),
    Gate(
        function=_policy.refusal,
        ask=lambda e, _: _policy.refusal(e["module"], e["operation"], {"key": e["key"]}, SETTINGS),
        good=lambda: Case(module="system.config", operation="set", key="ui.theme"),
        also={
            "a guarded setting": (("key",), "system.plugin.catalog"),
            "in capitals": (("key",), "System.Plugin.Catalog"),
            "with a dash and spaces": (("key",), " system.plugin.catalog-feed "),
            "one a project may not set": (("key",), "ui.guarded"),
            "an update": ((), Case(module="system", operation="update", key="")),
        },
        refused=bool,
    ),
    Gate(
        function=_config_service.ConfigService._permitted,
        ask=ask_setting,
        good=lambda: Case(who=identity()),
        also={
            label: (("who",), who)
            for label, who in STRANGERS.items()
            if label in {"nobody", "a call that may only read"}
        },
    ),
    Gate(
        function=_schedule_approval.require_controlling_tty,
        ask=ask_terminal_file,
        good=lambda: "a terminal",
        also={"a pipe": ((), "a pipe"), "/dev/null": ((), "/dev/null")},
        refusal=OSError,
    ),
]

# ------------------------------------------------------------------------------------------------ inside a function


def ask_scheduled_turn(evidence, world):
    """Asked again before every request of the agent's scheduled turn."""
    world.patch.setattr(_autonomous_schedule, "_same_binding", lambda left, right: left is right)
    binding = SimpleNamespace(owner=OWNER.id, cadence_seconds=60, in_quiet_hours=lambda _now: evidence["quiet"])
    approved = {"the same": binding, "another": SimpleNamespace()}
    service = SimpleNamespace(
        chat=SimpleNamespace(current=signed_in(evidence["who"])),
        approved=lambda *_: give(approved.get(evidence["approved"], evidence["approved"])),
    )
    slot = int(datetime.now(UTC).timestamp()) // 60 + evidence["later"]
    verify = inner(
        _autonomous_schedule.AutonomousSchedules.tick,
        "verify",
        self=service,
        binding=binding,
        session="s",
        request="r",
        slot=slot,
    )
    verify()
    return "passed"


def ask_granted_turn(evidence, world):
    """Asked again before every request of a turn on a configured model."""
    grant = object()
    answer = {"the same": grant, "another": object()}.get(evidence["grant"], evidence["grant"])
    grants = lambda _crud: SimpleNamespace(approved=lambda _session: give(answer))  # noqa: E731 - stands for a class
    world.patch.setattr(_interactive_turn, "ModelGrants", grants)
    binding = SimpleNamespace(recheck=lambda _approved: give(evidence["access"]))
    verify = inner(
        _interactive_turn.InteractiveTurn.run_granted,
        "verify_grant",
        self=SimpleNamespace(_crud=None),
        binding=binding,
        approved_binding=None,
        grant=grant,
        session_id="s",
    )
    verify()
    return "passed"


def ask_chat_answer(evidence, _world):
    """Whether a turn for a message from the chat really has one the owner sent there."""
    events = [event("message.accepted", "message-m1", 1, {"origin": evidence["origin"]})] * evidence["times"]
    service = SimpleNamespace(
        current=signed_in(evidence["who"]),
        _crud=SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=events))),
    )
    verify = inner(
        _user_chat.UserChatService.answer_from_chat, "verify", self=service, session="s", request=evidence["message"]
    )
    verify()
    return "passed"


def ask_answer_without_a_page(evidence, _world):
    """Whether hz itself may begin this answer: for its owner, and for what an app of theirs has sent."""
    said = {"message_id": evidence["named"], "origin": evidence["origin"]}
    events = [event("message.accepted", "message-m1", 1, said)] * evidence["times"]
    repository = SimpleNamespace(
        control_read=lambda _: SimpleNamespace(events=events), principal_id=evidence["whose"].id
    )
    waiting = _taken_up.TakenUp(None, SimpleNamespace(repository=repository), signed_in(evidence["who"]))
    inner(_taken_up.TakenUp._answer, "verify", self=waiting, session="s", request="m1")()
    return "passed"


def ask_contract(evidence, world):
    review = SimpleNamespace(
        current=lambda *_: SimpleNamespace(model_dump=lambda **_named: evidence["now"]), accept=lambda *_: "accepted"
    )
    world.patch.setattr(_session_operations, "ContractReview", lambda _service: review)
    accept = inner(_session_operations._register_contract_review_operations, "accept_agent_contract")
    confirmation = SimpleNamespace(matches=lambda *_: evidence["confirmed"])
    return accept(None, confirmation, "s", "r", {"text": "x"}, PROOF)


def ask_draft_share(evidence, world):
    world.patch.setattr(_draft_operations, "_confirm", lambda *_: give(evidence["person"]))
    world.patch.setattr(_draft_operations, "share_payload", lambda _review: {})
    approve = inner(_draft_operations.register_draft_workflow_operations, "approve_release_draft")
    return approve(None, SimpleNamespace(propose=lambda *_: None), None, "s", "d")


def ask_lifecycle(evidence, world):
    """The page that proves a new origin policy; only the owner's own web session may."""

    async def expectation(_request):
        return SimpleNamespace(instance="i", version="v")

    world.patch.setattr(_lifecycle, "_expectation", expectation)
    world.patch.setattr(_lifecycle, "requires_owner_session", lambda _: True)
    world.patch.setattr(_lifecycle, "mismatches", lambda *_: evidence["mismatched"])
    verify = inner(
        _lifecycle.add_lifecycle,
        "verify",
        kernel=SimpleNamespace(resolve=lambda _: signed_in(evidence["who"])),
        lifecycle=SimpleNamespace(instance="i", version=evidence["version"]),
        loaded=None,
        startup=None,
        origin_policy=None,
    )
    return asyncio.run(verify(None, SimpleNamespace(headers={}))).matches


INSIDE = [
    Gate(
        function=inner(_autonomous_schedule.AutonomousSchedules.tick, "verify"),
        ask=ask_scheduled_turn,
        good=lambda: Case(who=identity("daemon"), quiet=False, approved="the same", later=0),
        also={
            "nobody": (("who",), HeinzelError("no")),
            "a person": (("who",), identity()),
            "another account": (("who",), identity("daemon", OTHER)),
            "its time is over": (("later",), -1),
            "its time has not come": (("later",), 2),
            "quiet hours began": (("quiet",), True),
            "another schedule is approved": (("approved",), "another"),
            "the approval is gone": (("approved",), HeinzelError("revoked")),
            "the journal is damaged": (("approved",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_interactive_turn.InteractiveTurn.run_granted, "verify_grant"),
        ask=ask_granted_turn,
        good=lambda: Case(grant="the same", access=None),
        also={
            "another grant": (("grant",), "another"),
            "no grant": (("grant",), None),
            "the grant is gone": (("grant",), HeinzelError("revoked")),
            "the access changed": (("access",), HeinzelError("changed")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_user_chat.UserChatService.answer_from_chat, "verify"),
        ask=ask_chat_answer,
        good=lambda: Case(who=identity("self-chat"), origin="self-chat", times=1, message="m1"),
        parts=[("origin",)],
        also={
            "nobody": (("who",), HeinzelError("no")),
            "another way in": (("who",), identity("web-session")),
            "another account": (("who",), identity("self-chat", OTHER)),
            "a call that may only read": (("who",), identity("self-chat", permissions=("private:read",))),
            "a message typed elsewhere": (("origin",), "web-session"),
            "no such message": (("message",), "m2"),
            "the message is there twice": (("times",), 2),
            "nothing was accepted": (("times",), 0),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_taken_up.TakenUp._answer, "verify"),
        ask=ask_answer_without_a_page,
        good=lambda: Case(who=identity("daemon"), origin="web-device", times=1, named="m1", whose=OWNER),
        parts=[("origin",), ("named",)],
        also={
            "nobody": (("who",), HeinzelError("no")),
            "a person": (("who",), identity("web-session")),
            "an agent": (("who",), identity("mcp-stdio")),
            "another account": (("who",), identity("daemon", OTHER)),
            "a call that may only read": (("who",), identity("daemon", permissions=("private:read",))),
            "somebody else's chats": (("whose",), OTHER),
            "an agent wrote it": (("origin",), "mcp-stdio"),
            "a schedule wrote it": (("origin",), "daemon"),
            "the message is there twice": (("times",), 2),
            "nothing was accepted": (("times",), 0),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_session_operations._register_contract_review_operations, "accept_agent_contract"),
        ask=ask_contract,
        good=lambda: Case(confirmed=True, now={"text": "x"}),
        parts=[("now",)],
        also={"nobody confirmed it": (("confirmed",), False), "the contract changed": (("now",), {"text": "y"})},
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_draft_operations.register_draft_workflow_operations, "approve_release_draft"),
        ask=ask_draft_share,
        good=lambda: Case(person="sent"),
        also={"no result": (("person",), None), "the person says no": (("person",), HeinzelError("declined"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_lifecycle.add_lifecycle, "verify"),
        ask=ask_lifecycle,
        good=lambda: Case(who=identity("web-session"), mismatched=[], version="v"),
        also={
            "nobody": (("who",), HeinzelError("no")),
            "another way in": (("who",), identity()),
            "another version": (("version",), "w"),
            "something differs": (("mismatched",), ["origins"]),
        },
        refusal=HTTPException,
    ),
]

# ------------------------------------------------------------------------------------------------ staying longer

AT = datetime(2026, 12, 8, 10, tzinfo=UTC)
MOVES = Writes(calendar=True, move=True, notify=True)


def meeting(name, start, end, *, mine=True, guest="bo"):
    """A meeting with one guest, who has no name, from and to so many minutes after AT."""
    about = {
        "id": name,
        "title": name,
        "start": AT + timedelta(minutes=start),
        "end": AT + timedelta(minutes=end),
        "organizer": {"email": "me@example.com" if mine else "ada@example.com"},
        "organized_by_user": mine,
        "response": "accepted",
        "attendees": [{"email": f"{one}@example.com", "response": "accepted"} for one in ("me", guest)],
    }
    return Event.model_validate(about)


def calendar_of(*events, **changes):
    return CalendarEvents(provider="demo", me="me@example.com", events=list(events), at=AT, **changes)


def kept_since(seconds, *, every=True, complete=True):
    """The same two meetings while a calendar can't be read, last read so many seconds ago; None: never."""
    since = None if seconds is None else int(AT.timestamp()) - seconds
    ids = frozenset({"Standup", "Review"}) if every else frozenset()
    old = ids if seconds is not None and seconds > 120 else frozenset()
    blind = [Blind(id="0" * 8, title="Team", since=since if complete else None)]
    evidence = {"kept": ids, "old": old, "blind": blind, "unread": Unread(since=since, every=every)}
    return calendar_of(RUNNING, REVIEW, complete=complete, **evidence)


RUNNING, REVIEW = meeting("Standup", -27, 3), meeting("Review", 5, 35)


def ask_longer(evidence, world):
    """A stay-longer: hz shows what it does for others, and the person approves it; what it then made longer.

    The calendar is read again for the approval, and `evidence` is what it says by then.
    """
    now = [AT]
    world.patch.setattr(_attention_service, "clock", lambda: now[0])
    world.patch.setattr(_attention_service, "countdown_enabled", lambda: True)
    profile = SimpleNamespace(environment={"HZ_STATE_DIR": str(world.tmp)})
    world.patch.setattr(_attention_store, "Profile", SimpleNamespace(selected=lambda: profile))
    shown = lambda: calendar_of(RUNNING, REVIEW)  # noqa: E731 - the calendar of the question
    item = _attention_service.serve_read(shown, MOVES).object
    extend = {"id": item.id, "rev": item.rev, "act": "extend", "minutes": 10}
    asked = _attention_service.serve_act(shown, json.dumps(extend), MOVES).body
    now[0] += timedelta(minutes=evidence["later"])
    approve = {"id": item.id, "rev": asked["object"]["rev"], "act": "approve", "draft": asked["draft"]["id"]}
    sent, longer = [], []
    for _ in range(evidence["times"]):
        sent.clear()
        _attention_service.serve_act(
            lambda: give(evidence["calendar"]),
            json.dumps(approve | evidence["request"]),
            MOVES,
            lambda draft: sent.append(draft) or True,
            extended=longer.append,
        )
    return bool(sent) and longer


def approval():
    return Case(calendar=calendar_of(RUNNING, REVIEW), later=0, request={}, times=1)


NO_TIME_LEFT = "the next meeting would have no time left"
NOT_MINE = "the running meeting is somebody else's now"
NOT_BO = "a guest without a name is another one now"
OLD = "the last read is older than two minutes"
ONE_OLD = "one calendar was last read before that"
ONE_NEVER = "one calendar was never read"
LONGER = [
    Gate(
        function=_attention_service._approved,
        ask=ask_longer,
        good=approval,
        also={
            NO_TIME_LEFT: (("calendar",), calendar_of(RUNNING, meeting("Review", 5, 12))),
            NOT_MINE: (("calendar",), calendar_of(meeting("Standup", -27, 3, mine=False), REVIEW)),
            NOT_BO: (("calendar",), calendar_of(RUNNING, meeting("Review", 5, 35, guest="cy"))),
            OLD: (("calendar",), kept_since(121)),
            ONE_OLD: (("calendar",), kept_since(121, every=False)),
            ONE_NEVER: (("calendar",), kept_since(5, every=False, complete=False)),
            "no calendar was ever read": (("calendar",), kept_since(None, complete=False)),
            "a new meeting comes first": (("calendar",), calendar_of(RUNNING, meeting("New", 4, 9), REVIEW)),
            "another one begins with it": (("calendar",), calendar_of(RUNNING, REVIEW, meeting("Zeta", 5, 20))),
            "the next meeting is earlier": (("calendar",), calendar_of(RUNNING, meeting("Review", 4, 35))),
            "the next meeting is gone": (("calendar",), calendar_of(RUNNING)),
            "the calendar can't be read": (("calendar",), HeinzelError("Reading your demo calendar failed")),
            "no calendar is connected": (("calendar",), CalendarEvents()),
            "the running meeting is over": (("later",), 4),
            "the new end is over": (("later",), 14),
        },
        refused=lambda longer: not longer,
    ),
    Gate(
        function=_attention_service._allowed,
        ask=ask_longer,
        good=approval,
        also={
            "another revision": (("request",), {"rev": 9}),
            "another draft": (("request",), {"draft": "d-" + "0" * 12}),
            "no draft": (("request",), {"draft": None}),
            "approved twice": (("times",), 2),
        },
        refused=lambda longer: not longer,
    ),
]

GATES = [*INSIDE, *LONGER, *APPROVALS, *SAVED, *READS, *ACCESS, *PICTURES, *QUESTIONS]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_consent_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)


def noticed():
    return [line.split(": ")[1] for line in holes(LONGER[0])]


def test_the_case_of_a_stay_longer_notices_a_gate_that_always_says_yes(monkeypatch):
    """The changes nothing else stops: hz would move and tell what the person was not shown."""
    for module in (_attention_service, _attention_consent):
        monkeypatch.setattr(module, "as_shown", lambda *_: True)
    assert noticed() == [NO_TIME_LEFT, NOT_MINE, NOT_BO]


def test_the_case_of_a_stay_longer_notices_an_old_read(monkeypatch):
    monkeypatch.setattr(_attention_consent, "out_of", lambda *_: frozenset())
    assert noticed()[:2] == [ONE_OLD, ONE_NEVER], "an old next meeting is told nothing, so its message is another one"


@pytest.mark.parametrize("calendar", [kept_since(120), kept_since(5, every=False)])
def test_a_stay_longer_goes_on_by_a_read_of_two_minutes(calendar, monkeypatch, tmp_path):
    assert ask_longer(approval() | {"calendar": calendar}, SimpleNamespace(tmp=tmp_path, patch=monkeypatch))
