"""The gates of a Heinzel's jobs: it runs only what a press approved, as long as that holds (ADR 0194)."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _direct_tools, _job_operations
from heinzel.modules.heinzel._job_journal import JobJournal, digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob, JobWhen, MayRead
from heinzel.modules.heinzel._job_reads import reading_tools, refuse_unreadable
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, PAUSED, REMOVED, RETIRED
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_turn import JobRights
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids, inner

pytestmark = pytest.mark.unit

JOB = HeinzelJob(
    job_id="blog", title="Blog", task="Look.", when=JobWhen(times=["08:00"]), may=[MayRead(data="calendar")]
)
OTHER = JOB.model_copy(update={"task": "Look, and change it."})
WRITES = frozenset({"private:read", "private:write"})
PIP = "hz-" + "0" * 26
NOW = datetime(2026, 12, 25, tzinfo=UTC)
ASK = HeinzelAsk(ask_id="ask-1", session_id=PIP, by="person", asked_at=NOW, job=JOB, digest=digest_of(JOB))


def event(seq, kind, key, **data):
    return SessionEvent.model_construct(seq=seq, ts=NOW, kind=kind, key=key, turn=None, data={"job_id": "blog", **data})


def ask_approved(evidence, _world):
    """The journal of one Heinzel with one question and one answer."""
    answer = evidence["answer"]
    events = [
        event(1, ASKED, "ask-1", digest=ASK.digest),
        SessionEvent.model_construct(seq=2, ts=NOW, kind=ANSWERED, key="ask-1", turn=None, data=answer),
        *([event(3, evidence["then"], "later")] if evidence["then"] else []),
    ]
    crud = SimpleNamespace(
        repository=SimpleNamespace(control_read=lambda _: give(evidence["journal"]) or SimpleNamespace(events=events)),
        read_body=lambda *_: give(evidence["asked"]),
    )
    assert JobJournal(crud).approved(PIP, "blog") == JOB
    return "passed"


def ask_run(evidence, _world):
    """Asked again before every request of a run."""
    now = {"'the same'": JOB, "'another'": OTHER}.get(repr(evidence["approved"]), evidence["approved"])
    service = SimpleNamespace(_journal=SimpleNamespace(approved=lambda *_: give(now)))
    inner(JobRuns._turn, "verify", self=service, session=PIP, job=JOB)()
    return "passed"


def ask_unreadable(evidence, _world):
    operation = SimpleNamespace(requires=(), **{name: evidence[name] for name in ("data", "read_only", "contained")})
    record = SimpleNamespace(module=SimpleNamespace(lets=[]))
    refuse_unreadable(SimpleNamespace(lets=lambda _: give(evidence["kernel"]) or [(record, operation)]), JOB)
    return "passed"


def ask_still_approved(evidence, _world):
    """Asked again before every command of a run."""
    now = {"'the same'": JOB, "'another'": OTHER}.get(repr(evidence["approved"]), evidence["approved"])
    return JobRuns._holds(SimpleNamespace(_journal=SimpleNamespace(approved=lambda *_: give(now))), PIP, JOB)


def ask_tool(evidence, world):
    """Whether one operation of hz is among the tools of a run whose card names the calendar alone."""
    operation = SimpleNamespace(
        name="day", requires=(), **{name: evidence[name] for name in ("data", "read_only", "contained")}
    )
    record = SimpleNamespace(qualname="life", module=SimpleNamespace(lets=[]))
    tool = SimpleNamespace(
        item=SimpleNamespace(record=record, operation=operation) if evidence["ours"] is True else None
    )
    box = SimpleNamespace(actions=None, tools=[tool], sessions=None)
    world.patch.setattr(_direct_tools, "turn_toolbox", lambda *_, **__: box)
    kernel = SimpleNamespace(lets=lambda _: [(record, operation)])
    return reading_tools(kernel, PIP, "owner", None, evidence["kinds"]) is not None


def ask_right(evidence, _world):
    return JobRights(None, None, PIP, "turn", kinds=evidence["kinds"]).refusal("calendar")


def ask_press(evidence, world):
    caller = evidence["caller"]
    world.patch.setattr(_job_operations, "caller_or_none", lambda: caller and SimpleNamespace(kind=caller))
    owner = SimpleNamespace(id="owner")
    context = SimpleNamespace(
        authentication=evidence["way"],
        principal=owner if evidence["who"] == "owner" else evidence["who"],
        permissions=evidence["permissions"],
    )
    current = SimpleNamespace(context=lambda: give(context), owner=lambda: owner)
    _job_operations._pressed(current, SimpleNamespace(provides=lambda _: False))
    return "passed"


GATES = [
    Gate(
        function=JobJournal.approved,
        ask=ask_approved,
        good=lambda: Case(
            answer={"yes": True, "digest": ASK.digest, "origin": "web-session"},
            then=None,
            journal=None,
            asked=ASK.model_dump(mode="json"),
        ),
        parts=[("answer", "yes"), ("answer", "digest"), ("answer", "origin"), ("asked",), ("asked", "job")],
        also={
            "they said no": (("answer", "yes"), False),
            "a yes to another text": (("answer", "digest"), digest_of(OTHER)),
            "another text was put in its place": (("asked", "job"), OTHER.model_dump(mode="json")),
            "it was paused": (("then",), PAUSED),
            "it was removed": (("then",), REMOVED),
            "the Heinzel is retired": (("then",), RETIRED),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        }
        | {
            f"a yes by {way}": (("answer", "origin"), way) for way in ("api-bearer", "mcp-stdio", "daemon", "self-chat")
        },
        refusal=HeinzelError,
        crash="a run that can't read what was approved has not begun: nothing catches it and goes on",
    ),
    Gate(
        function=inner(JobRuns._turn, "verify"),
        ask=ask_run,
        good=lambda: Case(approved="the same"),
        parts=[("approved",)],
        also={
            "another text is approved": (("approved",), "another"),
            "it was paused": (("approved",), HeinzelError("paused")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=refuse_unreadable,
        ask=ask_unreadable,
        good=lambda: Case(data="calendar", read_only=True, contained=True, kernel=None),
        parts=[("data",), ("contained",)],
        also={
            "it changes something": (("read_only",), False),
            "it says nothing about what leaves hz": (("contained",), None),
            "another kind": (("data",), "mail"),
        },
        refusal=HeinzelError,
        crash="the kind is a word of an installed module, checked when the module is loaded",
    ),
    Gate(
        function=JobRuns._holds,
        ask=ask_still_approved,
        good=lambda: Case(approved="the same"),
        parts=[("approved",)],
        also={
            "another text is approved": (("approved",), "another"),
            "it was taken back": (("approved",), HeinzelError("not approved")),
        },
        refused=lambda holds: holds is False,
    ),
    Gate(
        function=reading_tools,
        ask=ask_tool,
        good=lambda: Case(data="calendar", read_only=True, contained=True, ours=True, kinds={"calendar"}),
        parts=[("data",), ("read_only",), ("contained",), ("ours",)],
        also={
            "it changes something": (("read_only",), False),
            "it says nothing about what leaves hz": (("contained",), None),
            "it reads another kind": (("data",), "mail"),
            "a tool that is no operation of hz": (("ours",), False),
            "the card names no kind": (("kinds",), set()),
            "the card names another kind": (("kinds",), {"mail"}),
        },
        refused=lambda offered: offered is False,
        crash="what an operation says of itself is checked when its module is loaded",
    ),
    Gate(
        function=JobRights.refusal,
        ask=ask_right,
        good=lambda: Case(kinds=frozenset({"calendar"})),
        also={"another kind": (("kinds",), frozenset({"mail"})), "no kind": (("kinds",), frozenset())},
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=_job_operations._pressed,
        ask=ask_press,
        good=lambda: Case(way="web-session", who="owner", permissions=WRITES, caller="person"),
        parts=[("way",), ("who",)],
        also={f"by {way}": (("way",), way) for way in ("cli", "api-bearer", "mcp-stdio", "daemon", "self-chat")}
        | {f"by a {kind}": (("caller",), kind) for kind in ("heinzel", "local-agent", "token", "daemon")}
        | {"a call that may only read": (("permissions",), frozenset({"private:read"}))},
        refusal=HeinzelError,
        crash="how a call came in is a word the head sets itself, never text from outside",
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_job_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
