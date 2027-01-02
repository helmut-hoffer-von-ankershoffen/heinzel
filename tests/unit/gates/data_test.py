"""The gates of the person's data: a Heinzel reads a kind only by a press that still holds (ADR 0193)."""

import contextlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.kernel import HeinzelError
from heinzel.modules.heinzel import _data_operations, _helper_profile, _message_told, _told_note
from heinzel.modules.heinzel._data_hour import HOUR, Around
from heinzel.modules.heinzel._data_journal import ANSWERED, READ, TAKEN_BACK
from heinzel.modules.heinzel._data_journal import STRANGER as HEARD
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._job_records import SAVED, STARTED
from heinzel.modules.heinzel._own_deeds import Clean
from heinzel.modules.heinzel._picture_destination import may_read_picture
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.system.claude._account_list import Connector, connectors_of
from heinzel.services.core._identity import Principal
from heinzel.services.session._data_guard import goes_on_a_card
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

TURN, OTHER_TURN = "interactive-now", "interactive-before"
OWNER, STRANGER = Principal("u-" + "a" * 32), Principal("u-" + "b" * 32)
WRITES = frozenset({"private:read", "private:write"})


def event(seq, kind, data, turn=TURN):
    return SessionEvent.model_construct(
        seq=seq, ts=datetime(2026, 12, 24, tzinfo=UTC), kind=kind, key=turn, turn=turn, data=data
    )


def ask_right(evidence, _world):
    """What a turn hears about work items, when the journal holds this one answer."""
    said = SimpleNamespace(
        events=[
            event(1, "interactive.started", {}),
            event(2, evidence["what"], evidence["said"], evidence["turn"]),
            *([event(3, TAKEN_BACK, {"kind": "work-items"})] if evidence["taken"] else []),
        ]
    )

    @contextlib.contextmanager
    def writer(_session):
        yield SimpleNamespace(append=lambda *_args, **_kwargs: None)

    repository = SimpleNamespace(control_read=lambda _session: give(evidence["journal"]) or said, control_writer=writer)
    current = SimpleNamespace(local_read=lambda _head: contextlib.nullcontext())
    return TurnDataRights(current, repository, "hz-1", TURN, attended=evidence["there"]).refusal("work-items")


def ask_hour(evidence, _world):
    """What a later turn hears about work items, when the journal holds a press on “For an hour”."""
    said = SimpleNamespace(
        events=[
            event(1, evidence["what"], evidence["said"], OTHER_TURN),
            *([event(2, TAKEN_BACK, {"kind": "work-items"}, None)] if evidence["taken"] else []),
            event(3, "message.accepted", {}, evidence["message"]),
            event(4, "interactive.started", {"message_id": evidence["message"].removeprefix("message-")}),
        ]
    )
    repository = SimpleNamespace(
        control_read=lambda _session: give(evidence["journal"]) or said,
        control_writer=lambda _session: contextlib.nullcontext(SimpleNamespace(append=lambda *_args, **_more: None)),
    )
    current = SimpleNamespace(local_read=lambda _head: contextlib.nullcontext())
    return TurnDataRights(
        current,
        repository,
        "hz-1",
        TURN,
        attended=evidence["there"],
        about=Around(evidence["ai"], evidence["to"], lambda _kind: evidence["sources"]),
        clock=lambda: evidence["now"],
    ).refusal("work-items")


def hour():
    begins = datetime(2026, 12, 24, 15, tzinfo=UTC)
    return Case(
        what=ANSWERED,
        said={
            "kind": "work-items",
            "answer": "hour",
            "ai": "acme",
            "to": "Acme",
            "sources": ["tracker"],
            "from": begins.isoformat(),
            "until": (begins + HOUR).isoformat(),
        },
        taken=False,
        message="message-now",
        there=True,
        ai="acme",
        to="Acme",
        sources=["tracker"],
        now=begins + HOUR / 2,
        journal=None,
    )


def ask_look_up(evidence, _world):
    """Whether a sub-Heinzel of this turn may hear what hz knows of the person."""
    said = evidence["hears"]
    rights = SimpleNamespace(hears_what_was_read=None if said is None else lambda: said)
    return _helper_profile.may_look_up(SimpleNamespace(job=evidence["job"], rights=rights if evidence["has"] else None))


def right(answer, turn=TURN):
    return lambda: Case(
        what=ANSWERED, said={"kind": "work-items", "answer": answer}, turn=turn, taken=False, there=True, journal=None
    )


def ask_press(evidence, world):
    caller = evidence["caller"]
    world.patch.setattr(_data_operations, "caller_or_none", lambda: caller and SimpleNamespace(kind=caller))
    context = SimpleNamespace(
        authentication=evidence["way"], principal=evidence["who"], permissions=evidence["permissions"]
    )
    _data_operations._pressed(SimpleNamespace(context=lambda: give(context), owner=lambda: OWNER))
    return "passed"


def ask_words(evidence, _world):
    """Whether the AI of a reader gets the words of a message that may repeat private data."""
    readers, writers = evidence["both"] or (evidence["readers"], evidence["writers"])
    message = SimpleNamespace(mark=SimpleNamespace(kinds=["mail"], company=writers))
    return _message_told.may_read(message, readers)


def ask_note(evidence, _world):
    """Why a Heinzel that this message woke writes no note; empty when it may."""
    chain = SimpleNamespace(own_word=evidence["own_word"], outside=evidence["outside"])
    news = [SimpleNamespace(kind=evidence["kind"], chain=chain, topics=evidence["topics"])]
    return _told_note.why_not(news if evidence["there"] else [])


def ask_foreign(evidence, _world):
    """Whether the person is told that a stranger's words may be in what a call of a sub-Heinzel brought back."""
    its = SimpleNamespace(state=evidence.get("state")) if evidence["known"] else None
    calls = SimpleNamespace(_helpers={"h-1": its} if its else {})
    kept = SimpleNamespace(outside=evidence.get("outside"))
    return Calls._may_be_foreign(calls, SimpleNamespace(helper="h-1"), kept)


def ask_deed(evidence, _world):
    """Whether a Heinzel is told the name of what a sub-Heinzel did in a run (ADR 0259)."""
    turn = interactive_turn_id("run-1")
    events = [
        event(1, SAVED, {"job_id": "job-1", "after_reading": evidence["written_after"]}, None),
        event(2, STARTED, {"job_id": "job-1"}, "run-1"),
        *([event(3, "interactive.started", {}, turn)] if evidence["began"] else []),
        event(4, "helper.started", {"id": "h-1"}, turn),
        event(5, "helper.ended", {"id": "h-1", "private": evidence["private"], "outside": evidence["outside"]}, turn),
        *([event(6, evidence["mark"], {}, turn + evidence["marked"])] if evidence["mark"] else []),
    ]
    return Clean(SimpleNamespace(), "hz-1", give(evidence["journal"]) or events)(turn + evidence["whose"])


def ask_card(evidence, _world):
    """Whether a look at one place runs at once in a turn that holds what another one answered."""
    events = [event(1, "data.read", evidence["read"], OTHER_TURN)]
    repository = SimpleNamespace(
        control_read=lambda _session: SimpleNamespace(events=events),
        control_writer=lambda _session: contextlib.nullcontext(SimpleNamespace(append=lambda *_args, **_more: None)),
    )
    current = SimpleNamespace(local_read=lambda _head: contextlib.nullcontext())
    rights = TurnDataRights(current, repository, "hz-1", TURN, attended=evidence["there"])
    rights.heard(frozenset({OTHER_TURN}))
    return "waits" if goes_on_a_card(rights, evidence["place"], account=evidence["account"]) else "runs"


COMMON = {
    "it was taken back": (("taken",), True),
    "it is about other data": (("said", "kind"), "mail"),
    "the Heinzel only asked": (("what",), "data.asked"),
    "somebody wrote that they agreed": (("said", "answer"), "yes, always"),
    "they said no": (("said", "answer"), "no"),
    "the journal can't be read": (("journal",), HeinzelError("needs repair")),
}


def ask_allowed(evidence, _world):
    """Which tools of a connector of the Claude account a session may call without a press."""
    [found] = connectors_of([{"name": "claude.ai Mail", "config": {"url": "https://mail.example/mcp"}, **evidence}])
    return found.allowed()


GATES = [
    Gate(
        function=may_read_picture,
        ask=lambda evidence, _world: may_read_picture(evidence.get("expected"), evidence.get("selected")),
        good=lambda: Case(expected="v1-" + "a" * 64, selected="v1-" + "a" * 64),
        parts=[("expected",), ("selected",)],
        also={"the destination changed after upload": (("selected",), "v1-" + "b" * 64)},
    ),
    Gate(
        function=Connector.allowed,
        ask=ask_allowed,
        good=lambda: Case(
            status="connected", tools=[{"name": "find", "annotations": {"readOnly": True, "destructive": False}}]
        ),
        parts=[("tools",), ("tools", 0), ("tools", 0, "name"), ("tools", 0, "annotations")],
        also={
            "its maker does not say that it only reads": (("tools", 0, "annotations", "readOnly"), None),
            "its maker says it in another word": (("tools", 0, "annotations", "readOnly"), "true"),
            "another tool that changes something is called the same": (
                ("tools",),
                [{"name": "find.it", "annotations": {"readOnly": True}}, {"name": "find_it", "annotations": {}}],
            ),
            "it may destroy as well": (("tools", 0, "annotations", "destructive"), True),
        },
        refused=lambda tools: tools == (),
    ),
    Gate(
        function=goes_on_a_card,
        ask=ask_card,
        good=lambda: Case(read={"kind": "place", "place": "Mail"}, place="Mail", there=True, account=True),
        parts=[("read", "kind"), ("read", "place"), ("place",)],
        also={
            "it came from another place": (("place",), "Notes"),
            "it was the person's mail in hz": (("read",), {"kind": "mail"}),
            "nobody watches, and it came from another place": (
                (),
                Case(read={"kind": "place", "place": "Mail"}, place="Notes", there=False, account=True),
            ),
        },
        refusal=HeinzelError,
        refused=lambda said: said == "waits",
    ),
    Gate(
        function=TurnDataRights.refusal,
        ask=ask_right,
        good=right("always", OTHER_TURN),
        parts=[("said", "kind"), ("said", "answer")],
        also=COMMON,
        refusal=HeinzelError,
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=TurnDataRights.refusal,
        ask=ask_right,
        good=right("once"),
        parts=[("said", "kind"), ("said", "answer")],
        also=COMMON | {"it was for another answer": (("turn",), OTHER_TURN), "nobody is there": (("there",), False)},
        refusal=HeinzelError,
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=TurnDataRights.refusal,
        ask=ask_hour,
        good=hour,
        parts=[("said", part) for part in ("kind", "answer", "ai", "to", "sources", "from", "until")],
        also=COMMON
        | {
            "nobody is there": (("there",), False),
            "the hour is over": (("now",), datetime(2026, 12, 24, 16, tzinfo=UTC)),
            "the clock stands before the press": (("now",), datetime(2026, 12, 24, 14, 59, tzinfo=UTC)),
            "another AI hears it": (("ai",), "other"),
            "nobody knows what runs it": (("ai",), ""),
            "another company gets it": (("to",), "Elsewhere"),
            "nobody knows who gets it": (("to",), ""),
            "a source came later": (("sources",), ["tracker", "second"]),
            "a page was passed on": (("message",), "message-link-now"),
        },
        refusal=HeinzelError,
        refused=lambda said: isinstance(said, str) and said.startswith("Not read"),
    ),
    Gate(
        function=_data_operations._pressed,
        ask=ask_press,
        good=lambda: Case(way="web-session", who=OWNER, permissions=WRITES, caller="person"),
        parts=[("way",), ("who",)],
        also={f"by {way}": (("way",), way) for way in ("cli", "api-bearer", "mcp-stdio", "daemon", "self-chat")}
        | {f"by a {kind}": (("caller",), kind) for kind in ("heinzel", "local-agent", "token", "daemon")}
        | {
            "another account": (("who",), STRANGER),
            "a call that may only read": (("permissions",), frozenset({"private:read"})),
        },
        refusal=HeinzelError,
        crash="how a call came in is a word the head sets itself, never text from outside",
    ),
    Gate(
        function=_message_told.may_read,
        ask=ask_words,
        good=lambda: Case(readers="anthropic", writers="anthropic", both=None),
        parts=[("readers",), ("writers",)],
        also={
            "another company": (("readers",), "openai"),
            "nobody knows either company": (("both",), (None, None)),
            "neither has a name": (("both",), ("", "")),
        },
        refused=lambda may: may is False,
    ),
    Gate(
        function=_helper_profile.may_look_up,
        ask=ask_look_up,
        good=lambda: Case(hears=True, job=None, has=True),
        parts=[("hears",)],
        also={"a run of a job": (("job",), object()), "a turn without rights": (("has",), False)},
        refused=lambda may: may is False,
    ),
    Gate(
        function=_told_note.why_not,
        ask=ask_note,
        good=lambda: Case(kind="message", own_word=True, outside=False, topics=[], there=True),
        parts=[("kind",), ("own_word",), ("outside",)],
        also={
            "it did not begin with the person": (("own_word",), False),
            "a stranger's words may be in it": (("outside",), True),
            "it came to a topic": (("topics",), ["garden"]),
            "it is news of a note": (("kind",), "update"),
            "nothing woke it": (("there",), False),
        },
        refused=bool,
    ),
    Gate(
        function=Calls._may_be_foreign,
        ask=ask_foreign,
        good=lambda: Case(outside=False, state="failed", known=True),
        parts=[("outside",)],
        also={"a stranger's words are in it": (("outside",), True)},
        refused=lambda may: may is True,
    ),
    Gate(
        function=Calls._may_be_foreign,
        ask=ask_foreign,
        good=lambda: Case(outside=None, state="done", known=True),
        parts=[("state",)],
        also={"nobody knows the sub-Heinzel": (("known",), False)},
        refused=lambda may: may is True,
    ),
    Gate(
        function=Clean.__call__,
        ask=ask_deed,
        good=lambda: Case(
            written_after=None,
            began=True,
            private=None,
            outside=None,
            mark="",
            marked="",
            whose=".h-1",
            journal=None,
        ),
        also={
            "its turn had read private data": (("mark",), READ),
            "its turn had heard a stranger": (("mark",), HEARD),
            "it had read private data itself": (("private",), True),
            "it had heard a stranger itself": (("outside",), True),
            "hz doesn't know the turn": (("began",), False),
            "hz doesn't know the sub-Heinzel": (("whose",), ".h-2"),
            "the job was written after a read": (("written_after",), True),
            "the mark of the job says something odd": (("written_after",), "no"),
            "the journal can't be read": (("journal",), HeinzelError("needs repair")),
        },
        refusal=HeinzelError,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_private_data_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
