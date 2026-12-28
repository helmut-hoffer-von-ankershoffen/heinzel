"""The gates of a Heinzel's jobs: it runs only what a press approved, as long as that holds (ADR 0194)."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from heinzel import SessionEvent
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _direct_tools, _job_operations, _job_reader, _older_in_memory
from heinzel.modules.heinzel._job_journal import JobJournal, digest_of
from heinzel.modules.heinzel._job_models import Access, HeinzelAsk, HeinzelJob, JobWhen, MayRead
from heinzel.modules.heinzel._job_reads import reading_tools, refuse_unable
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, PAUSED, REMOVED, RETIRED, SAVED, TAKEN
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._job_turn import JobRights
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._with_sound import refuse_unheard
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids, inner

pytestmark = pytest.mark.unit

JOB = HeinzelJob(job_id="blog", title="Blog", task="Look.", when=JobWhen(times=["08:00"]))
CALENDAR, MAIL = (Access(may=[MayRead(data=kind)]) for kind in ("calendar", "mail"))
WRITES = frozenset({"private:read", "private:write"})
PIP = "hz-" + "0" * 26
NOW = datetime(2026, 12, 25, tzinfo=UTC)
ASK = HeinzelAsk(ask_id="ask-1", session_id=PIP, by="person", asked_at=NOW, access=CALENDAR, digest=digest_of(CALENDAR))


def event(seq, kind, key, **data):
    return SessionEvent.model_construct(seq=seq, ts=NOW, kind=kind, key=key, turn=None, data=data)


def journal_of(events, broken, body) -> JobJournal:
    """The journal of one Heinzel."""
    return JobJournal(
        SimpleNamespace(
            repository=SimpleNamespace(control_read=lambda _: give(broken) or SimpleNamespace(events=events)),
            read_body=lambda *_: give(body),
        )
    )


def ask_access(evidence, _world):
    """What a Heinzel may use, by one question and one answer."""
    events = [
        event(1, ASKED, "ask-1", digest=ASK.digest, about="access"),
        event(2, ANSWERED, "ask-1", **evidence["answer"]),
        *([event(3, evidence["then"], None)] if evidence["then"] else []),
    ]
    return journal_of(events, evidence["journal"], evidence["asked"]).access(PIP).may != []


def ask_may_run(evidence, _world):
    """The journal of one Heinzel with one job."""
    events = [
        event(1, SAVED, None, job_id="blog", new_times=True),
        *([event(2, evidence["then"], None, job_id="blog")] if evidence["then"] else []),
    ]
    assert journal_of(events, evidence["journal"], evidence["saved"]).may_run(PIP, "blog") == JOB
    return "passed"


def ask_run(evidence, _world):
    """Asked again before every request of a run."""
    journal = SimpleNamespace(
        may_run=lambda *_: give(evidence["job"]), access=lambda _: SimpleNamespace(may=give(evidence["may"]))
    )
    inner(JobRuns._turn, "verify", self=SimpleNamespace(_journal=journal), session=PIP, job=JOB, access=CALENDAR)()
    return "passed"


def ask_woken(evidence, _world):
    """Asked again before every request of a turn that a message woke."""
    events = [event(1, evidence["then"], None)] if evidence["then"] else []
    repository = SimpleNamespace(control_read=lambda _: give(evidence["journal"]) or SimpleNamespace(events=events))
    wakes = SimpleNamespace(_crud=SimpleNamespace(repository=repository))
    inner(MessageWakes._answer, "verify", self=wakes, session=PIP)()
    return "passed"


def ask_unable(evidence, _world):
    operation = SimpleNamespace(requires=(), **{name: evidence[name] for name in ("data", "read_only", "contained")})
    record = SimpleNamespace(module=SimpleNamespace(lets=[]))
    refuse_unable(SimpleNamespace(lets=lambda _: give(evidence["kernel"]) or [(record, operation)]), CALENDAR)
    return "passed"


def ask_held(evidence, _world):
    """What this process loaded before its files were replaced."""
    with patch.multiple(_older_in_memory, JobJournal=evidence["journal"], JobWhen=evidence["times"]):
        _older_in_memory.refuse_until_restarted()
    return "passed"


def ask_tool(evidence, world):
    """Whether one operation of hz is among the tools of a run that may read the calendar alone."""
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


def ask_own_words(evidence, _world):
    """Whether a time the person wrote still counts in a chat that has heard a stranger."""
    rights = SimpleNamespace(reads_now=lambda: give(evidence["said"])) if evidence["knows"] else SimpleNamespace()
    return JobTools._may_ask(SimpleNamespace(_reads_now=evidence["read"], _rights=rights))


def ask_as(evidence, world, gate):
    caller = evidence["caller"]
    world.patch.setattr(_job_reader, "caller_or_none", lambda: caller and SimpleNamespace(kind=caller))
    owner = SimpleNamespace(id="owner")
    context = SimpleNamespace(
        authentication=evidence["way"],
        principal=owner if evidence["who"] == "owner" else evidence["who"],
        permissions=evidence["permissions"],
    )
    current = SimpleNamespace(context=lambda: give(context), owner=lambda: owner)
    gate(current)
    return "passed"


def ask_press(evidence, world):
    return ask_as(evidence, world, _job_operations._pressed)


def ask_reports(evidence, world):
    return ask_as(evidence, world, _job_operations._reads_reports)


def ask_sound(evidence, _world):
    """Whether a change with a sound goes through, by what notifies now and what the change says of it."""
    refuse_unheard(SimpleNamespace(tell=evidence["now"]), evidence["change"])
    return True


GATES = [
    Gate(
        function=JobJournal.access,
        ask=ask_access,
        good=lambda: Case(
            answer={"yes": True, "digest": ASK.digest, "origin": "web-session"},
            then=None,
            journal=None,
            asked=ASK.model_dump(mode="json"),
        ),
        parts=[("answer", "yes"), ("answer", "digest"), ("answer", "origin"), ("asked",), ("asked", "access")],
        also={
            "they said no": (("answer", "yes"), False),
            "a yes to another text": (("answer", "digest"), digest_of(MAIL)),
            "another text was put in its place": (("asked", "access"), MAIL.model_dump(mode="json")),
            "it was taken back": (("then",), TAKEN),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        }
        | {
            f"a yes by {way}": (("answer", "origin"), way)
            for way in ("cli", "api-bearer", "mcp-stdio", "daemon", "self-chat")
        },
        refusal=HeinzelError,
        refused=lambda may: may is False,
        crash="a run that can't read what it may use has not begun: nothing catches it and goes on",
    ),
    Gate(
        function=JobJournal.may_run,
        ask=ask_may_run,
        good=lambda: Case(then=None, journal=None, saved=JOB.model_dump(mode="json")),
        parts=[("saved",)],
        also={
            "it was paused": (("then",), PAUSED),
            "it was removed": (("then",), REMOVED),
            "the Heinzel is retired": (("then",), RETIRED),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
        crash="a run whose job can't be read has not begun: nothing catches it and goes on",
    ),
    Gate(
        function=inner(JobRuns._turn, "verify"),
        ask=ask_run,
        good=lambda: Case(job=JOB, may=CALENDAR.may),
        parts=[],
        also={
            "it was paused": (("job",), HeinzelError("paused")),
            "what it may use was taken back": (("may",), []),
            "it may use something else now": (("may",), MAIL.may),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(MessageWakes._answer, "verify"),
        ask=ask_woken,
        good=lambda: Case(then=None, journal=None),
        also={
            "the Heinzel is retired": (("then",), RETIRED),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=refuse_unable,
        ask=ask_unable,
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
        function=_older_in_memory.refuse_until_restarted,
        ask=ask_held,
        good=lambda: Case(journal=JobJournal, times=JobWhen),
        parts=[],
        also={
            "an older journal saves whole jobs only": (("journal",), SimpleNamespace(save=None)),
            "older times know no first and no last one": (("times",), SimpleNamespace(model_fields={"times": None})),
        },
        refusal=HeinzelError,
        crash="both are classes this process has loaded",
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
            "nothing was approved": (("kinds",), set()),
            "another kind was approved": (("kinds",), {"mail"}),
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
        function=JobTools._may_ask,
        ask=ask_own_words,
        good=lambda: Case(read=False, said=False, knows=True),
        parts=[("read",), ("said",)],
        also={
            "a page or a server's answer came in just now": (("read",), True),
            "the person's data came in just now": (("said",), True),
            "an hz in memory that can't tell": (("knows",), False),
        },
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
    Gate(
        function=_job_operations._reads_reports,
        ask=ask_reports,
        good=lambda: Case(way="web-session", who="owner", permissions=WRITES, caller="person"),
        parts=[("way",), ("who",)],
        also={f"by {way}": (("way",), way) for way in ("mcp-stdio", "mcp-http", "daemon", "self-chat")}
        | {f"by a {kind}": (("caller",), kind) for kind in ("heinzel", "local-agent", "token", "daemon")},
        refusal=HeinzelError,
        crash="how a call came in is a word the head sets itself, never text from outside",
    ),
    Gate(
        function=refuse_unheard,
        ask=ask_sound,
        good=lambda: Case(now="never", change={"with_sound": True, "tell": "every-time"}),
        parts=[],
        also={
            "it notifies never": (("change",), {"with_sound": True}),
            "it shall notify never": (("change", "tell"), "never"),
            "nothing said of it": (("change", "tell"), None),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_job_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
