"""When a Heinzel changes another one or makes a new one at once, and when only a card does (ADR 0220).

hz decides it from how the message came in and what the turn has heard. What it can't read is a card.
"""

from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _crew_tools, _own_look, _undo_button
from heinzel.modules.heinzel._change_models import ChangePart
from heinzel.modules.heinzel._crew_tools import CrewTools
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit


def ask_own_words(evidence, _world):
    """The words of the message, when the person wrote it themselves."""
    data = {"origin": give(evidence["origin"])} | ({"sent_by": evidence["sent_by"]} if evidence["sent_by"] else {})
    return _crew_tools.own_words(SimpleNamespace(key=evidence["key"], data=data), "Make Pia.") == "Make Pia."


def ask_at_once(evidence, _world):
    """A turn by what the person wrote in it, whose words it holds, what it has read and what the change would cost."""
    rights = SimpleNamespace(heard_a_stranger=lambda: give(evidence["heard"]), has_read=lambda: give(evidence["read"]))
    tools = object.__new__(CrewTools)
    tools._message, tools._stranger, tools._rights = evidence["message"], evidence["stranger"], rights
    tools._fixes = evidence["fixes"]
    tools.unread = SimpleNamespace(read=lambda: give(evidence["unread"]))
    tools._dear = evidence["dear"]
    return tools._at_once()


def ask_its_look_alone(evidence, _world):
    """A call that changes its own look and nothing else, by what the person typed and by all that the call says."""
    said = {name: evidence[name] for name in ("name", "look", "why", "beside") if evidence[name] is not None}
    return _own_look.its_look_alone(evidence["message"], said, lambda name: name in {"", "Helga"})


def ask_no_more(evidence, _world):
    """An Undo after a stranger's words, by what it would bring back."""
    part = ChangePart(what=evidence["what"], was=evidence["was"], now=evidence["then"])
    undo = SimpleNamespace(also=evidence["also"], result=[part]) if evidence["undo"] else None
    change = SimpleNamespace(kind=evidence["kind"], undo=undo, job_id="job-time", entry_id=evidence["entry"])
    return _undo_button.gives_no_more(SimpleNamespace(did=evidence["did"], change=change if evidence["same"] else None))


def ask_no_read_words(evidence, world):
    """The same Undo, by whose words stood there before the change."""
    changes = SimpleNamespace(
        before=lambda _: give(evidence["before"]), written_after_a_read=lambda _: give(evidence["strange"])
    )
    world.patch.setattr(_undo_button, "Changes", lambda _crud, _session: changes)
    undo = SimpleNamespace(also=[], result=[ChangePart(what=evidence["what"], was="a", now="b")])
    change = SimpleNamespace(change_id="change-7", kind="changed", undo=undo, job_id=evidence["job"], entry_id=None)
    buttons = object.__new__(_undo_button.UndoButtons)
    buttons._crud = None
    last = SimpleNamespace(did="changed", session="hz-1", change=change, back_from_a_read=evidence["read"])
    return buttons._may_stand(last)


GATES = [
    Gate(
        function=_undo_button.UndoButtons._may_stand,
        ask=ask_no_read_words,
        good=lambda: Case(
            what="task",
            job="job-time",
            before=["its start"],
            strange=frozenset({(("job", "job-other"), "task")}),
            read=False,
        ),
        parts=[],
        also={
            f"{what} fails with {type(error).__name__}": ((what,), error)
            for what in ("before", "strange")
            for error in (HeinzelError("no journal"), OSError("no disk"), ValueError("no JSON"))
        }
        | {
            "the change is not in the journal": (("before",), StopIteration()),
            "nothing stands before it": (("before",), []),
            "its words came from a read": (("strange",), frozenset({(("job", "job-time"), "task")})),
            "more than now": (("what",), "when"),
            "the tags that come back are from a read": (("read",), True),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=_undo_button.gives_no_more,
        ask=ask_no_more,
        good=lambda: Case(
            what="role", was="a", then="b", also=[], undo=True, kind="changed", entry=None, did="changed", same=True
        ),
        parts=[],
        also={f"another {what}": (("what",), what) for what in ("when", "thinking", "state", "model", "effort", "size")}
        | {
            "no Undo": (("undo",), False),
            "a later change goes with it": (("also",), ["change-9"]),
            "a job that was removed": (("kind",), "removed"),
            "a time it wakes itself": (("entry",), "own-1"),
            "no change that can be read": (("same",), False),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=_crew_tools.own_words,
        ask=ask_own_words,
        good=lambda: Case(origin="web-session", key="message-abc", sent_by=""),
        parts=[("origin",)],
        also={
            f"by {way}": (("origin",), way)
            for way in ("mcp-stdio", "mcp-http", "api-bearer", "daemon", "unknown", "WEB-SESSION")
        }
        | {f"as {key}": (("key",), f"message-{key}-1") for key in ("run", "data-answer", "link")}
        | {f"sent by a {kind}": (("sent_by",), kind) for kind in ("heinzel", "local-agent", "token")},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=_own_look.its_look_alone,
        ask=ask_its_look_alone,
        good=lambda: Case(message="Make it blue.", name="Helga", look={"hat": "blue"}, why="", beside=None),
        parts=[],
        also={
            "nothing the person typed": (("message",), ""),
            "only white space": (("message",), " \n"),
            "another Heinzel": (("name",), "Anton"),
            "a name that is none": (("name",), ["Helga"]),
            "no look": (("look",), None),
            "an empty look": (("look",), {}),
        }
        | {f"beside it {value!r}": (("beside",), value) for value in ("x", 0, False, [], {}, ["eve"])},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=CrewTools._at_once,
        ask=ask_at_once,
        good=lambda: Case(
            message="Make Pia.", stranger=False, heard=False, read=False, unread=[], fixes=False, dear=False
        ),
        parts=[],
        also={
            "a model that costs clearly more": (("dear",), True),
            "nothing the person wrote": (("message",), ""),
            "only white space": (("message",), " \n"),
            "a stranger in what it hears": (("stranger",), True),
            "a stranger in this turn": (("heard",), True),
            "private data read": (("read",), True),
            "a place that was read": (("unread",), ["mail"]),
            "words that stand fixed for a job": (("fixes",), True),
        },
        refused=lambda passed: passed is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_crew_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
