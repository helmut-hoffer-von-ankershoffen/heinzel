"""Gates over a whole folder, journal or checkout, each with a small real one that is then damaged."""

import base64
import contextlib
import hashlib
import importlib.util
import os
import plistlib
import shutil
from datetime import UTC, datetime
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import SessionRead
from heinzel.heads import _desktop_bundle, _desktop_installation, bootstrap, install
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import (
    _connected_grants,
    _connected_read_set_approvals,
    _connected_read_set_inputs,
    _draft_workflow_effects,
    _host_tools,
    _input_receipts,
    _model_grants,
    _pointing,
    _session_repository,
)
from heinzel.modules.heinzel._session_crud import MessageRequest, SessionCrud
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._thing_models import Thing
from heinzel.modules.system.lifecycle import _service, _store
from heinzel.services.core._host_runtime_origin import HostRuntimeOrigins
from heinzel.services.install import (
    _host_maintenance,
    _installation_continuity,
    _installed_metadata,
    _offline_remover,
    _startup_adoption,
    _uninstall_recovery,
)
from heinzel.services.install._installation import Installation
from heinzel.services.install._tool_uninstall import owned_file
from tests._fail_closed import GONE, Case, Gate, assert_fails_closed, give, ids, script
from tests.unit import sonar_ratings_test
from tests.unit.gates.consent_test import OTHER, OWNER, identity, signed_in

pytestmark = pytest.mark.unit

focused, history, pypi, ratings = map(script, ("focused_gate", "review_history", "pypi_release", "sonar_ratings"))
A, B = "a" * 64, "b" * 64
COMMIT = "c" * 40


# ------------------------------------------------------------------------------------------------ CI and the checkout


def ask_config(evidence, world):
    """The coverage rules of the tested commit against those of main."""
    sides = {"cat-file": evidence["tested"], "show": evidence["main"]}
    world.patch.setattr(focused, "git", lambda command, *_: give(sides[command]))
    world.patch.setattr(focused, "config_policy", lambda found: found)
    focused._verify_config(SimpleNamespace(config_blob="b", workload=SimpleNamespace(base="main")))
    return "passed"


ARCHIVE = b"zip"


def uploaded():
    name = "focused-pr-evidence-unit"
    step = {"name": "Upload", "number": 9, "status": "completed", "conclusion": "success"}
    done = f"Artifact {name} has been successfully uploaded! Final size is {len(ARCHIVE)} bytes. Artifact ID is 5"
    digest = f"sha256:{hashlib.sha256(ARCHIVE).hexdigest()}"
    return Case(
        job={"id": 7, "steps": [{"name": "Test", "number": 8}, step]},
        artifact={"id": 5, "size_in_bytes": len(ARCHIVE), "expired": False, "digest": digest},
        log=done.encode(),
        zip=ARCHIVE,
    )


def ask_archive(evidence, _world):
    def read(path):
        return give(evidence["log" if path.endswith("/logs") else "zip"])

    return focused._verified_archive(read, evidence["job"], evidence["artifact"], "focused-pr-evidence-unit", "Upload")


def ask_checkout(evidence, world):
    answers = {
        ("rev-parse", "--verify"): evidence["commit"],
        ("rev-parse", "HEAD"): evidence["head"],
        ("log", "-1"): evidence["title"],
    }
    world.patch.setattr(pypi, "_exact_ref", lambda *_: evidence["tag"])
    world.patch.setattr(pypi, "_git", lambda _root, *words: give(answers[words[:2]]))
    world.patch.setattr(pypi, "verify_source_rule", lambda *_: give(evidence["rule"]))
    (world.tmp / "pyproject.toml").write_text(f'[project]\nname = "heinzel"\nversion = "{evidence["version"]}"\n')
    return pypi.verify_checkout(world.tmp, "v1.2.3")


def ask_ratings(evidence, _world):
    """The required Sonar check of a pull request."""
    test = sonar_ratings_test
    reader = test._pull_request_reader(
        ratings, new=evidence["new"], own=evidence["own"], analysed=evidence["analysed"], issues=evidence["issues"]
    )
    env = {"GITHUB_REPOSITORY": "owner/thing", "GITHUB_EVENT_NAME": "pull_request", "PR_NUMBER": "7"}
    env["HEAD_SHA"] = test.HEAD
    return ratings.verdict_of(env, lambda url: give(evidence["down"]) or reader(url), lambda _: None, [])


def good_ratings():
    test = sonar_ratings_test
    return Case(new=dict(test.NEW_A), own=dict(test.OWN_A), analysed=test.HEAD, issues=[], down=None)


RED = "a script of a CI job: a crash ends it red (`SWALLOWING` in release_test.py)"
HISTORY_JOB = ("answer", "jobs", 0)


def earlier_review():
    step = {"name": history.REJECT_STEP, "status": "completed", "conclusion": "skipped"}
    job = {"name": "Gate review", "run_id": 5, "run_attempt": 1, "head_sha": COMMIT, "status": "completed"}
    return Case(answer={"total_count": 1, "jobs": [job | {"conclusion": "success", "steps": [step]}]})


def ask_history(evidence, _world):
    """Did an earlier reviewer reject this very commit?"""
    history._verify_attempt(lambda _: give(evidence["answer"]), "o/r", COMMIT, 5, 1)
    return "passed"


CHECKOUTS = [
    Gate(
        function=history._verify_attempt,
        ask=ask_history,
        good=earlier_review,
        parts=[(*HISTORY_JOB, key) for key in ("name", "run_id", "run_attempt", "head_sha", "status", "conclusion")]
        + [(*HISTORY_JOB, "steps"), (*HISTORY_JOB, "steps", 0, "conclusion"), ("answer", "total_count")],
        also={
            "it rejected it": ((*HISTORY_JOB, "steps", 0, "conclusion"), "success"),
            "the review was cancelled": ((*HISTORY_JOB, "conclusion"), "cancelled"),
            "the step is missing": ((*HISTORY_JOB, "steps"), []),
            "no job": (("answer", "jobs"), []),
            "GitHub can't be read": (("answer",), OSError("no network")),
        },
        refusal=(ValueError, OSError),
        crash=RED,
    ),
    Gate(
        function=focused._verify_config,
        ask=ask_config,
        good=lambda: Case(tested="fail_under = 90", main="fail_under = 90"),
        also={
            "a lower floor": (("tested",), "fail_under = 10"),
            "main can't be read": (("main",), focused.CandidateError("git")),
        },
        refusal=focused.CandidateError,
    ),
    Gate(
        function=focused._verified_archive,
        ask=ask_archive,
        good=uploaded,
        parts=[
            *(("job", "steps", 1, key) for key in ("name", "number", "status", "conclusion")),
            *(("artifact", key) for key in ("id", "size_in_bytes", "expired", "digest")),
        ],
        also={
            "other bytes": (("zip",), b"xxx"),
            "a longer file": (("zip",), ARCHIVE + b"x"),
            "no line about the upload": (("log",), b""),
            "another artifact in the log": (("log",), uploaded()["log"].replace(b"ID is 5", b"ID is 6")),
            "a cancelled upload": (("job", "steps", 1, "conclusion"), "cancelled"),
            "two uploads": (("job", "steps"), [uploaded()["job"]["steps"][1]] * 2),
            "GitHub can't be read": (("zip",), OSError("no network")),
        },
        refusal=focused.CandidateError,
        crash=RED,
    ),
    Gate(
        function=pypi.verify_checkout,
        ask=ask_checkout,
        good=lambda: Case(
            tag=COMMIT, commit=COMMIT, head=COMMIT, title="chore(release): v1.2.3 (#9)", rule=None, version="1.2.3"
        ),
        also={
            "no tag": (("tag",), ""),
            "the tag names no commit": (("commit",), ""),
            "another commit is checked out": (("head",), "d" * 40),
            "another title": (("title",), "feat: x"),
            "the title of another release": (("title",), "chore(release): v1.2.4"),
            "another version inside": (("version",), "1.2.4"),
            "the source rule refuses": (("rule",), pypi.ReleaseError("no")),
            "git fails": (("head",), pypi.ReleaseError("git")),
        },
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=ratings.verdict_of,
        ask=ask_ratings,
        good=good_ratings,
        parts=[
            ("new", "new_security_rating"),
            ("new", "new_reliability_rating"),
            ("own", "security_rating"),
        ],
        also={
            "a B": (("new", "new_security_rating"), "2.0"),
            "no ratings": (("new",), {}),
            "another commit was analysed": (("analysed",), "d" * 40),
            "nothing was analysed": (("analysed",), None),
            "SonarCloud is away": (("down",), ratings.ToolError("away")),
        },
        refusal=(ratings.ToolError, ratings.RatingError),
        crash=RED,
    ),
]


# ------------------------------------------------------------------------------------------------ the app and the setup

VARIANT = _desktop_installation.DesktopFlavor.NATIVE


def bundle():
    plist = {
        "CFBundleIdentifier": _desktop_installation.NATIVE_ID,
        "CFBundleExecutable": _desktop_installation.EXECUTABLES["native"],
        "CFBundleShortVersionString": "1.2.3",
    }
    values = (_desktop_bundle.MACH_64, _desktop_bundle.CPU_ARM64, 0, _desktop_bundle.MACH_EXECUTE)
    size = _desktop_bundle.MACH_HEADER.size
    count = len(_desktop_bundle.MACH_HEADER.unpack(bytes(size)))
    return Case(plist=plist, header=_desktop_bundle.MACH_HEADER.pack(*values, *[0] * (count - 4)), mode=0o755)


def ask_bundle(evidence, world):
    contents = world.tmp / "Heinzel.app/Contents"
    (contents / "MacOS").mkdir(parents=True)
    if evidence["plist"] is not GONE:
        named = evidence["plist"]
        (contents / "Info.plist").write_bytes(named if isinstance(named, bytes) else plistlib.dumps(named))
    executable = contents / "MacOS" / _desktop_installation.EXECUTABLES["native"]
    if evidence["header"] is not GONE:
        executable.write_bytes(evidence["header"])
        executable.chmod(evidence["mode"])
    _desktop_installation._verify_bundle(world.tmp / "Heinzel.app", "1.2.3", VARIANT)
    return "passed"


def ask_macos(evidence, world):
    (world.tmp / "Contents").mkdir()
    (world.tmp / "Contents/Info.plist").write_bytes(plistlib.dumps({"LSMinimumSystemVersion": evidence["needs"]}))
    world.patch.setattr(_desktop_bundle.platform, "mac_ver", lambda: (evidence["here"], ("", "", ""), "arm64"))
    _desktop_installation.runs_here(world.tmp, "1.2.3", world.tmp)
    return "passed"


def ask_overrides(evidence, world):
    wheel = world.tmp / "heinzel.whl"
    with install._verified_overrides(world.tmp, {"heinzel": wheel}, {"heinzel": ("1.0", A)}) as path:
        text = path.read_text()
        if evidence == "replaced":
            other = world.tmp / "other"
            other.write_text(text)
            other.replace(path)
        elif evidence == "gone":
            path.unlink()
    return text


def ask_profile(evidence, world):
    rows = [
        {"section": name.split(".")[0], "key": name.split(".")[1], "value": evidence[name]}
        for name in ("org.name", "team.name")
        if evidence[name] is not GONE
    ]
    answers = {"org": {"missing": evidence["missing"]}, "system": {"settings": rows}}
    world.patch.setattr(bootstrap, "_managed_json", lambda _e, _v, words: give(answers[words[0]]))
    world.patch.setattr(bootstrap, "_missing_fields", lambda profile: profile["missing"])
    world.patch.setattr(bootstrap, "_setting_rows", lambda settings: settings)
    world.patch.setattr(bootstrap, "_profile_choices", lambda _schema: [])
    bootstrap._require_profile(Path("/hz"), {})
    return "passed"


def ask_health(evidence, world):
    world.patch.setattr(bootstrap, "_managed_json", lambda *_: give(evidence))
    bootstrap._verify_setup(Path("/hz"), {})
    return "passed"


def ask_recovery(evidence, world):
    folder = world.tmp / "ui"
    folder.mkdir()
    world.patch.setattr(_service, "interpreter_matches", lambda *_: evidence["matches"])
    service = SimpleNamespace(
        directory=folder, prefix=world.tmp, recovery_interpreter=lambda: give(evidence["interpreter"])
    )
    return _service.WebService.recovery_ready(service, world.tmp / evidence["state"])


SETUP = [
    Gate(
        function=_desktop_installation._verify_bundle,
        ask=ask_bundle,
        good=bundle,
        also={
            "another app": (("plist", "CFBundleIdentifier"), "org.example.other"),
            "another release": (("plist", "CFBundleShortVersionString"), "1.2.4"),
            "no description": (("plist",), GONE),
            "a cut description": (("plist",), b"<?xml"),
            "no executable": (("header",), GONE),
            "a cut executable": (("header",), b"\xcf\xfa"),
            "another kind of executable": (("header",), bytes(_desktop_bundle.MACH_HEADER.size)),
            "it can't be executed": (("mode",), 0o644),
        },
        refusal=_desktop_installation.DesktopInstallationError,
    ),
    Gate(
        function=_desktop_installation.runs_here,
        ask=ask_macos,
        good=lambda: Case(needs="15.0", here="15.0"),
        also={
            "an older macOS": (("here",), "14.7.1"),
            "it needs the next one": (("needs",), "15.0.1"),
            "it needs a much newer one": (("needs",), "26"),
        },
        refusal=_desktop_installation.DesktopInstallationError,
    ),
    Gate(
        function=install._verified_overrides,
        ask=ask_overrides,
        good=lambda: "as written",
        also={"it was replaced": ((), "replaced"), "it is gone": ((), "gone")},
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=bootstrap._require_profile,
        ask=ask_profile,
        good=lambda: Case({"org.name": "Mira", "team.name": "Demo", "missing": []}),
        parts=[("org.name",), ("team.name",)],
        also={
            "no name": (("org.name",), "  "),
            "a field is missing": (("missing",), ["org.name"]),
            "the setting is not there": (("team.name",), GONE),
        },
        refusal=HeinzelError,
        fine={f"{name}: a truncated answer": "a name is any text" for name in ("org.name", "team.name")},
    ),
    Gate(
        function=bootstrap._verify_setup,
        ask=ask_health,
        good=lambda: {"status": "up"},
        parts=[("status",)],
        also={
            "it is degraded": (("status",), "degraded"),
            "no answer": ((), {}),
            "hz can't be asked": ((), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_service.WebService.recovery_ready,
        ask=ask_recovery,
        good=lambda: Case(state=".", interpreter=("a", "b"), matches=True),
        also={
            "another state folder": (("state",), "other"),
            "no interpreter": (("interpreter",), None),
            "another interpreter": (("matches",), False),
            "it can't be read": (("interpreter",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
]


# ------------------------------------------------------------------------------------------------ journals

KEY, KEY_ID = b"k" * 32, "key"
TURN, HANDLE = "interactive-" + A, "read-" + "d" * 32


def crud_of(events):
    repository = SimpleNamespace(
        principal_id=OWNER.id,
        control_read=lambda _: SimpleNamespace(events=events),
        control_writer=lambda _: contextlib.nullcontext(None),
        main_writer=lambda _: contextlib.nullcontext(None),
    )
    return SimpleNamespace(repository=repository, clock=lambda: datetime.now(UTC))


def event(kind, key, seq, data, turn=None):
    return SimpleNamespace(kind=kind, key=key, seq=seq, data=data, turn=turn)


def one_input():
    data = {"version": 1, "key_id": KEY_ID, "turn": TURN, "call": 1, "handle": HANDLE, "scope": A, "digest": B}
    return Case(
        started=event("connected-set-input.started", f"{TURN}-1-set-started", 1, {"handle": HANDLE}, TURN),
        observed=event("connected-set-input.observed", f"{TURN}-1-set-input", 2, data, TURN),
        mac="made with the key",
        more=[],
    )


def ask_inputs(evidence, _world):
    observed = evidence["observed"]
    content = ["connected-set-input-v1", OWNER.id, "s", one_input()["observed"].data]
    mac = _input_receipts.input_receipt_fingerprint(KEY, content) if evidence["mac"].startswith("made") else B
    signed = event(observed.kind, observed.key, observed.seq, {**observed.data, "mac": mac}, observed.turn)
    events = [one for one in (evidence["started"], signed, *evidence["more"]) if one is not None]
    if evidence["more"] == ["again"]:
        events = [evidence["started"], signed, signed]
    return _connected_read_set_inputs.verified_set_inputs(crud_of(events), "s", KEY, KEY_ID)


def ask_snapshots(evidence, _world):
    events = [event("input-snapshot.observed", "k", 1, evidence)]
    return _input_receipts.ApprovedInputSnapshots.verified_history(crud_of(events), "s", KEY_ID)


def ask_answer(evidence, _world):
    """An answer to a question of the chat counts only while nothing came after the question."""
    later = [event(evidence["kind"], "x", evidence["seq"], {})]
    crud = crud_of(later)
    crud.accept_within = lambda *_: "accepted"
    return SessionCrud.accept_answer(crud, "s", MessageRequest(request_id="r1", text="yes"), 5)


def ask_things(evidence, world):
    """What a message takes along: files its person has given to this very chat, and that are still here."""
    here = [SimpleNamespace(file=file) for file in evidence["here"]]
    world.patch.setattr(ThingJournal, "all", lambda _: here)
    return ThingJournal(None, "s").to_send(evidence["files"])


def ask_pointed(evidence, _world):
    """What a message points at with an @: a file of the chat counts only once its person has sent it."""
    file = {"file": "f-aaaaaa", "name": "a.txt", "kind": "text", "bytes": 1, "came_at": "2026-12-26T10:00:00Z"}
    return _pointing._may(Thing.model_validate(file | evidence))


class _Said:
    """Something with terms, as its model shows them."""

    revision, request_id = 1, "r"

    def __init__(self, terms):
        self.terms = terms

    def model_dump(self, **_named):
        return self.terms

    def model_copy(self, **_named):
        return self


def ask_set(evidence, world):
    """Approving a set of reads: the person's yes, to exactly this set, once."""
    world.patch.setattr(
        _connected_read_set_approvals, "ReadSetReview", SimpleNamespace(model_validate=lambda _: _Said({}))
    )
    result = SimpleNamespace(disposition=evidence["disposition"])
    world.patch.setattr(
        _connected_read_set_approvals, "consume_approval", lambda *_a, **_k: give(evidence["proof"]) or result
    )
    reviews = SimpleNamespace(review_intent_locked=lambda *_: (_Said(evidence["now"]), None))
    service = SimpleNamespace(sets=SimpleNamespace(latest=lambda _: None), crud=crud_of([]), reviews=reviews)
    confirmation = SimpleNamespace(matches=lambda *_: evidence["confirmed"])
    approve = _connected_read_set_approvals.ConnectedReadSetApprovals.approve
    return approve(service, "s", "r", {"reads": ["mail"]}, "p" * 43, confirmation)


def ask_tools(evidence, world):
    """The tools of a turn: those that were approved, unchanged."""
    grant = SimpleNamespace(allowed_tools={"crm.show": A})
    found = grant if evidence["grant"] == "the same" else evidence["grant"]
    world.patch.setattr(_host_tools, "ModelGrants", lambda _crud: SimpleNamespace(approved=lambda _s: give(found)))
    offered = [SimpleNamespace(identity="crm.show", binding_sha256=evidence["binding"], schema={})]
    catalog = SimpleNamespace(
        _check_owner=lambda: give(evidence["owner"]),
        _session="s",
        _crud=None,
        preview=lambda: offered if evidence["binding"] is not GONE else [],
    )
    return _host_tools.HostToolCatalog.approved_preview(catalog, evidence["session"], grant)


def ask_draft(evidence, world):
    """A shared draft, asked again right before each effect."""
    world.patch.setattr(_draft_workflow_effects, "grant_payload", lambda terms: terms.said)
    host = SimpleNamespace(
        owner=lambda **_: give(evidence["owner"]),
        current_user=SimpleNamespace(context=lambda: SimpleNamespace(authentication="cli")),
        published=lambda _: SimpleNamespace(said=evidence["published"]),
        verify_ports=lambda _: give(evidence["ports"]),
    )
    return _draft_workflow_effects.verified(host, SimpleNamespace(session_id="s", said={"a": 1}))


def ask_connected_read(evidence, world):
    """Approving one read of a connected account: the person's yes, to exactly these terms, once."""
    world.patch.setattr(_connected_grants, "consume_approval", lambda *_a, **_k: give(evidence["proof"]))
    service = SimpleNamespace(
        _human=lambda: give(evidence["human"]),
        _proposal=lambda *_: give(evidence["now"]) and _Said(evidence["now"]),
        _intent=lambda *_: None,
        crud=crud_of([]),
    )
    confirmation = SimpleNamespace(matches=lambda *_: evidence["confirmed"])
    approve = _connected_grants.ConnectedReadGrants.approve
    return approve(service, "s", "r", {"account": "mail"}, "p" * 43, confirmation)


def ask_after_read(evidence, _world):
    """Asked after a read, before its answer is handed on: may this still be read?"""
    now = give(evidence["now"]) if not isinstance(evidence["now"], Exception) else None
    service = SimpleNamespace(
        current=signed_in(evidence["who"]),
        owner=OWNER.id,
        verify_approved=lambda *_: give(evidence["terms"]),
        approved=lambda _: _Said(now) if now else give(evidence["now"]),
        crud=SimpleNamespace(repository=SimpleNamespace(is_main_writer=lambda *_: evidence["writer"])),
    )
    _connected_grants.ConnectedReadGrants._verify_after_read(service, "s", None, _Said({"account": "mail"}))
    return "passed"


def ask_model(evidence, world):
    """Approving a model with its tools."""
    session, request = "hz-" + "a" * 32, "r1"
    world.patch.setattr(_model_grants, "consume_approval", lambda *_a, **_k: give(evidence["proof"]))
    world.patch.setattr(_model_grants, "_SESSION", SimpleNamespace(validate_python=lambda value: value))
    world.patch.setattr(_model_grants, "_REQUEST", SimpleNamespace(validate_python=lambda value: value))
    service = SimpleNamespace(
        crud=crud_of([event(evidence["kind"], evidence["request"], 1, {})]),
        _body=lambda *_: give(evidence["body"]),
        _intent=lambda *_: give(evidence["intent"]),
    )
    return _model_grants.ModelGrants.approve(service, session, request, "p" * 43)


JOURNALS = [
    Gate(
        function=_connected_grants.ConnectedReadGrants.approve,
        ask=ask_connected_read,
        good=lambda: Case(human=None, confirmed=True, now={"account": "mail"}, proof=None),
        also={
            "no person": (("human",), HeinzelError("no")),
            "nobody confirmed it": (("confirmed",), False),
            "the terms changed": (("now",), {"account": "chat"}),
            "the proposal is gone": (("now",), HeinzelError("gone")),
            "the proof is no good": (("proof",), HeinzelError("invalid")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_connected_grants.ConnectedReadGrants._verify_after_read,
        ask=ask_after_read,
        good=lambda: Case(who=identity(), now={"account": "mail"}, terms=None, writer=True),
        also={
            "nobody": (("who",), HeinzelError("no")),
            "another account": (("who",), identity(principal=OTHER)),
            "a call that may not read": (("who",), identity(permissions=("status:read",))),
            "it was withdrawn": (("now",), HeinzelError("revoked")),
            "other terms": (("now",), {"account": "chat"}),
            "the source changed": (("terms",), HeinzelError("changed")),
            "another writer": (("writer",), False),
        },
        refusal=_connected_grants.ConnectedReadFailedError,
    ),
    Gate(
        function=_model_grants.ModelGrants.approve,
        ask=ask_model,
        good=lambda: Case(kind="model.grant-proposed", request="r1", body="grant", intent=None, proof=None),
        also={
            "no proposal": (("request",), "r2"),
            "another kind of record": (("kind",), "model.grant-revoked"),
            "the record is damaged": (("body",), HeinzelError("needs repair")),
            "the terms changed": (("intent",), HeinzelError("changed")),
            "the proof is no good": (("proof",), HeinzelError("invalid")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_connected_read_set_inputs.verified_set_inputs,
        ask=ask_inputs,
        good=one_input,
        parts=[("observed", "data", key) for key in one_input()["observed"].data],
        also={
            "another key made it": (("mac",), "by somebody else"),
            "it was never started": (("started",), None),
            "it was started after it": (("started", "seq"), 9),
            "another handle was started": (("started", "data"), {"handle": "read-" + "e" * 32}),
            "another turn": (("observed", "turn"), "interactive-" + B),
            "it is there twice": (("more",), ["again"]),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_input_receipts.ApprovedInputSnapshots.verified_history,
        ask=ask_snapshots,
        good=lambda: {"version": 1, "key_id": KEY_ID, "scope": A, "digest": B},
        parts=[(key,) for key in ("version", "key_id", "scope", "digest")],
        also={"one field more": ((), {"version": 1, "key_id": KEY_ID, "scope": A, "digest": B, "x": 1})},
        refusal=HeinzelError,
    ),
    Gate(
        function=SessionCrud.accept_answer,
        ask=ask_answer,
        good=lambda: Case(kind="message.accepted", seq=4),
        also={
            "another message came after": (("seq",), 6),
            "it was answered already": ((), Case(kind="message.replied", seq=6)),
        },
    ),
    Gate(
        function=ThingJournal.to_send,
        ask=ask_things,
        good=lambda: Case(files=["f-aaaaaa"], here=["f-aaaaaa", "f-bbbbbb"]),
        also={
            "no file is left": (("here",), []),
            "a file of another chat": (("files",), ["f-cccccc"]),
            "one that is gone beside one that is here": (("files",), ["f-aaaaaa", "f-cccccc"]),
            "the same twice": (("files",), ["f-aaaaaa", "f-aaaaaa"]),
        },
        refusal=(HeinzelError, ValueError),
    ),
    Gate(
        function=_pointing._may,
        ask=ask_pointed,
        good=lambda: Case(came_from="chat", sent=True, given=False),
        also={"it waits above the field and was not sent": (("sent",), False)},
        refusal=ValueError,
    ),
    Gate(
        function=_connected_read_set_approvals.ConnectedReadSetApprovals.approve,
        ask=ask_set,
        good=lambda: Case(confirmed=True, now={"reads": ["mail"]}, proof=None, disposition="recorded"),
        also={
            "nobody confirmed it": (("confirmed",), False),
            "the set changed": (("now",), {"reads": ["mail", "chat"]}),
            "the proof is no good": (("proof",), HeinzelError("invalid")),
            "the proof was used before": (("disposition",), "existing"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_host_tools.HostToolCatalog.approved_preview,
        ask=ask_tools,
        good=lambda: Case(grant="the same", binding=A, owner=None, session="s"),
        also={
            "another grant": (("grant",), None),
            "the grant is gone": (("grant",), HeinzelError("revoked")),
            "another session": (("session",), "t"),
            "another owner": (("owner",), HeinzelError("no")),
            "the tool changed": (("binding",), B),
            "the tool is gone": (("binding",), GONE),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_draft_workflow_effects.verified,
        ask=ask_draft,
        good=lambda: Case(owner=None, published={"a": 1}, ports=object()),
        also={
            "another owner": (("owner",), HeinzelError("no")),
            "the draft changed": (("published",), {"a": 2}),
            "a source changed": (("ports",), HeinzelError("changed")),
        },
        refusal=HeinzelError,
        refused=lambda _: False,
    ),
]


# ------------------------------------------------------------------------------------------------ folders of a tool


def deployed(world):
    """One runtime in a store, named by the digest of its inventory."""
    root = world.tmp / "store"
    python = world.tmp / "python"
    python.write_bytes(b"python")
    python.chmod(0o755)
    building = root / "deployments" / "new"
    building.mkdir(parents=True)
    for folder in (root, root / "deployments", building):
        folder.chmod(0o700)
    fields = {
        "core_version": "1.0.0",
        "ui_sha256": A,
        "python": str(python),
        "python_sha256": hashlib.sha256(b"python").hexdigest(),
        "files": {"a.py": hashlib.sha256(b"a").hexdigest()},
    }
    return root, python, building, fields


def ask_deployment(evidence, world):
    root, python, building, fields = deployed(world)
    encoded = _store.RuntimeManifest(**fields).model_dump_json().encode()
    for name, data in {"a.py": b"a", "runtime.json": encoded}.items():
        (building / name).write_bytes(data)
        (building / name).chmod(0o600)
    name = hashlib.sha256(encoded).hexdigest()
    final = building.rename(root / "deployments" / name)
    evidence(final, python)
    store = SimpleNamespace(directory=root)
    store.verify = lambda one: _store.LifecycleStore.verify(store, one)
    return store, name


def write(name, data, mode=0o600):
    def act(folder, _python):
        (folder / name).write_bytes(data)
        (folder / name).chmod(mode)

    return act


DAMAGE = {
    "a file changed": ((), write("a.py", b"b")),
    "a file more": ((), write("b.py", b"b")),
    "a file is gone": ((), lambda folder, _: (folder / "a.py").unlink()),
    "others may write it": ((), write("a.py", b"a", 0o622)),
    "the inventory changed": ((), write("runtime.json", b"{}")),
    "no inventory": ((), lambda folder, _: (folder / "runtime.json").unlink()),
    "another Python": ((), lambda _, python: python.write_bytes(b"other")),
    "others may enter the folder": ((), lambda folder, _: folder.chmod(0o755)),
}


def ask_runtime(evidence, world):
    store, name = ask_deployment(evidence, world)
    return store.verify(name)


def ask_cleanup(evidence, world):
    store, _name = ask_deployment(evidence, world)
    world.patch.setattr(_store, "_verified_environments", lambda *_: [])
    return _store._verified_cleanup_targets(store)


def ask_removal(evidence, world):
    file = world.tmp / "unit"
    file.write_text("x")
    file.chmod(0o600)
    kept = owned_file(file)
    if evidence == "changed":
        file.write_text("y")
    elif evidence == "gone":
        file.unlink()
    removal = SimpleNamespace(integration=SimpleNamespace(locks=(), files=(kept,)), locks=None)
    _host_maintenance.HostIntegrationRemoval._verify_files(removal)
    return "passed"


def ask_scopes(evidence, world):
    """What a removal found when it began, looked at again just before it removes anything."""
    folder = world.tmp / "units"
    folder.mkdir(mode=0o700)
    file = folder / "hz-a.unit"
    file.write_text("x")
    file.chmod(0o600)
    info = folder.lstat()
    row = {
        "path": str(file),
        "identity": list(_uninstall_recovery.identity(file.lstat())),
        "content": "x",
    }
    scope = {
        "directory": str(folder),
        "file_prefix": "hz-",
        "manager_prefix": "hz.",
        "identity": [info.st_dev, info.st_ino, info.st_mode, info.st_uid],
    }
    journal = {
        "discovery_scopes": [scope],
        "integrations": [{"name": "hz.a", "files": [row]}],
        "prefix": str(world.tmp),
    }
    evidence(journal, folder, file)
    _uninstall_recovery.verify_discovery_scopes(journal)
    return "passed"


SCOPE_DAMAGE = {
    "a unit more": ((), lambda _journal, folder, _file: (folder / "hz-b.unit").write_text("x")),
    "a unit is gone": ((), lambda _journal, _folder, file: file.unlink()),
    "a unit changed": ((), lambda _journal, _folder, file: file.write_text("y")),
    "the folder is gone": ((), lambda _journal, folder, _file: shutil.rmtree(folder)),
    "others may write the folder": ((), lambda _journal, folder, _file: folder.chmod(0o777)),
    "an integration outside every folder": ((), lambda journal, *_: journal["integrations"][0].update(name="x.a")),
    "no folder is named": ((), lambda journal, *_: journal.update(discovery_scopes=[])),
}


def ask_origin(evidence, _world):
    """Whether a module is the host's own: Python's, hz's or pydantic's."""
    spec = importlib.util.find_spec("json.decoder")
    wanted = ModuleSpec("json.decoder" if evidence["name"] is None else evidence["name"], spec.loader)
    wanted.origin = spec.origin if evidence["origin"] is None else evidence["origin"]
    if not evidence["loader"]:
        wanted.loader = None
    return HostRuntimeOrigins.current().trusted(wanted, wanted.origin if evidence["file"] is None else evidence["file"])


def ask_requirements(evidence, world):
    prints = iter(evidence["prints"])
    world.patch.setattr(_installed_metadata, "inspect_requirements", lambda *_a, **_k: give(evidence["found"]))
    tool = SimpleNamespace(
        prefix=world.tmp,
        _current_tool_target=lambda: give(evidence["target"]),
        startup_fingerprint=lambda: give(next(prints)),
    )
    return Installation.verify_installed_requirements(tool, ["heinzel"])


def ask_packaged_uv(evidence, world):
    """The uv that came with hz, which removes hz after hz itself is gone."""
    folder = world.tmp / "lib/python3.14/site-packages/uv-1.0.dist-info"
    files = {folder / "METADATA": b"meta", folder / "WHEEL": b"wheel", world.tmp / "bin/uv": b"uv"}
    sha = {name: hashlib.sha256(name.encode()).hexdigest() for name in ("meta", "wheel", "uv")}
    said = base64.urlsafe_b64encode(bytes.fromhex(sha["uv"])).decode().rstrip("=")
    files[folder / "RECORD"] = f"../../../bin/uv,sha256={said},2\n".encode()
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(0o600)
    pins = {"VERSION": "1.0", "METADATA_HASH": sha["meta"], "LICENSE_HASHES": {}}
    for name, value in pins.items():
        world.patch.setattr(_offline_remover, name, value)
    world.patch.setattr(_offline_remover, "selection", lambda: (sha["uv"], sha["wheel"]))
    evidence(world.tmp / "bin/uv", folder)
    return _offline_remover.verified_installed_path(world.tmp)


UV_DAMAGE = {
    "other bytes": ((), lambda uv, _: uv.write_bytes(b"xx")),
    "it is gone": ((), lambda uv, _: uv.unlink()),
    "a link": ((), lambda uv, _: (uv.rename(uv.with_name("real")), uv.symlink_to("real"))),
    "another version": ((), lambda _, folder: folder.rename(folder.with_name("uv-2.0.dist-info"))),
    "two versions": ((), lambda _, folder: folder.with_name("uv-2.0.dist-info").mkdir()),
    "other metadata": ((), lambda _, folder: (folder / "METADATA").write_bytes(b"x")),
    "another wheel": ((), lambda _, folder: (folder / "WHEEL").write_bytes(b"x")),
    "installed from elsewhere": ((), lambda _, folder: (folder / "direct_url.json").write_text("{}")),
    "no record": ((), lambda _, folder: (folder / "RECORD").write_text("")),
    "the record is gone": ((), lambda _, folder: (folder / "RECORD").unlink()),
}


def ask_reserved(evidence, world):
    """The conversations on disk against those the owner's list names."""
    owner = world.tmp / "heinzel-sessions" / OWNER.id
    for namespace in ("main", "control"):
        (owner / namespace / "hz-a").mkdir(parents=True)
    for folder in (world.tmp / "heinzel-sessions", *(world.tmp / "heinzel-sessions").rglob("*")):
        folder.chmod(0o700)
    evidence(owner / "main")
    store = SimpleNamespace(
        current=SimpleNamespace(directory=world.tmp / "heinzel"),
        principal_id=OWNER.id,
        _catalog=SessionRead,  # nothing was ever deleted
        _verify_reserved_namespace=_session_repository.PersonalSessionRepository._verify_reserved_namespace,
    )
    _session_repository.PersonalSessionRepository.verify_reserved_session_stores(store, ("hz-a",))
    return "passed"


def in_folder(ask):
    """`ask` with an open descriptor of the folder of the case."""

    def asked(evidence, world):
        descriptor = os.open(world.tmp, os.O_RDONLY | os.O_DIRECTORY)
        try:
            return ask(evidence, world, descriptor)
        finally:
            os.close(descriptor)

    return asked


def ask_marker(evidence, world, folder):
    marker = world.tmp / _installation_continuity._PENDING
    marker.write_text("x")
    marker.chmod(0o600)
    expected = marker.lstat()
    evidence(marker)
    _installation_continuity._verify_marker(folder, expected)
    return "passed"


def ask_link(evidence, world, folder):
    (world.tmp / "lib64").symlink_to(evidence["target"])
    path = Path(evidence["path"])
    return _startup_adoption._Walk.allowed_link(folder, path.name if evidence["name"] is None else "x", path)


RESERVED = {
    "one is gone": ((), lambda main: (main / "hz-a").rmdir()),
    "one more": ((), lambda main: (main / "hz-b").mkdir(mode=0o700)),
    "a link": ((), lambda main: (main / "hz-b").symlink_to(main / "hz-a")),
    "a file in its place": ((), lambda main: ((main / "hz-a").rmdir(), (main / "hz-a").write_text("x"))),
    "others may read it": ((), lambda main: (main / "hz-a").chmod(0o755)),
    "all are gone": ((), lambda main: shutil.rmtree(main.parent)),
}

FOLDERS = [
    *(
        Gate(function=function, ask=ask_reserved, good=lambda: lambda _: None, also=RESERVED, refusal=HeinzelError)
        for function in (
            _session_repository.PersonalSessionRepository.verify_reserved_session_stores,
            _session_repository.PersonalSessionRepository._verify_reserved_namespace,
        )
    ),
    Gate(
        function=_installation_continuity._verify_marker,
        ask=in_folder(ask_marker),
        good=lambda: lambda _: None,
        also={
            "it was replaced": ((), lambda marker: (marker.unlink(), marker.write_text("x"), marker.chmod(0o600))),
            "it is gone": ((), lambda marker: marker.unlink()),
            "others may read it": ((), lambda marker: marker.chmod(0o644)),
            "a second name": ((), lambda marker: os.link(marker, marker.with_name("other"))),
        },
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=_startup_adoption._Walk.allowed_link,
        ask=in_folder(ask_link),
        good=lambda: Case(path="lib64", target="lib", name=None),
        also={
            "it leads elsewhere": (("target",), "/private/tmp"),
            "another link": (("path",), "lib32"),
            "another program": (("path",), "bin/hz"),
        },
        refusal=OSError,
    ),
    Gate(
        function=_offline_remover.verified_installed_path,
        ask=ask_packaged_uv,
        good=lambda: lambda *_: None,
        also=UV_DAMAGE,
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=HostRuntimeOrigins.trusted,
        ask=ask_origin,
        good=lambda: Case(name=None, origin=None, loader=True, file=None),
        also={
            "another name": (("name",), "plugin.decoder"),
            "a name of hz's own": (("name",), "heinzel.decoder"),
            "a file elsewhere": (("origin",), "/private/tmp/json/decoder.py"),
            "no file": (("origin",), ""),
            "the file changed since": (("file",), "/private/tmp/other.py"),
            "no loader": (("loader",), False),
            "it says it is built in": (("origin",), "built-in"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Installation.verify_installed_requirements,
        ask=ask_requirements,
        good=lambda: Case(target=None, prints=["g1", "g1"], found={"heinzel": "1.0"}),
        also={
            "another tool": (("target",), HeinzelError("no")),
            "the packages are others": (("found",), HeinzelError("no")),
            "it changed meanwhile": (("prints",), ["g1", "g2"]),
            "it can't be read": (("prints",), [HeinzelError("no")]),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_store.LifecycleStore.verify,
        ask=ask_runtime,
        good=lambda: lambda *_: None,
        also=DAMAGE,
        refusal=HeinzelError,
    ),
    Gate(
        function=_store._verified_cleanup_targets,
        ask=ask_cleanup,
        good=lambda: lambda *_: None,
        also=DAMAGE | {"something else lies there": ((), lambda folder, _: (folder.parent / "x").write_text("x"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_host_maintenance.HostIntegrationRemoval._verify_files,
        ask=ask_removal,
        good=lambda: "as it was",
        also={"it changed": ((), "changed"), "it is gone": ((), "gone")},
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=_uninstall_recovery.verify_discovery_scopes,
        ask=ask_scopes,
        good=lambda: lambda *_: None,
        also=SCOPE_DAMAGE,
        refusal=ValueError,
    ),
    Gate(
        function=_uninstall_recovery._verify_definition_scope,
        ask=ask_scopes,
        good=lambda: lambda *_: None,
        also={name: SCOPE_DAMAGE[name] for name in list(SCOPE_DAMAGE)[:5]},
        refusal=ValueError,
    ),
]

GATES = [*CHECKOUTS, *SETUP, *JOURNALS, *FOLDERS]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_over_a_store_refuses_a_damaged_one(gate):
    assert_fails_closed(gate)
