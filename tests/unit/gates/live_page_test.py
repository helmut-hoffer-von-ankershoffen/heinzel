"""What a page of a Heinzel may do by itself: only what its person typed, and only their Always for their own data.

What hz can't tell is a no: then it waits for a press on the card, or isn't read (ADR 0238).
"""

import contextlib
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_models import Artifact, GivenValue, Read, Rule
from heinzel.modules.heinzel._artifact_pages import Word
from heinzel.modules.heinzel._artifact_reading import Reading, _Unwatched
from heinzel.modules.heinzel._data_journal import ANSWERED, TAKEN_BACK
from heinzel.modules.heinzel._native_tools import NativeTools
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids
from tests.unit.gates.data_test import event

pytestmark = pytest.mark.unit
NOW = datetime(2027, 1, 1, tzinfo=UTC)
AT_ZERO = Rule(value="prs", column="merged", equals=0, do="alert")
WISHES = {
    Word.may_repeat: ("Keep it up to date every hour", lambda word: word.may_repeat()),
    Word.may_stand: ("Put it on Today", lambda word: word.may_stand("today")),
    Word.may_tell: ("Alert me when it is at 0", lambda word: word.may_tell(AT_ZERO)),
}


def typed(function):
    """In a turn that holds somebody else's words, only what the person typed counts."""
    message, wish = WISHES[function]
    return Gate(
        function=function,
        ask=lambda evidence, _world: wish(Word(**evidence)),
        good=lambda: Case(message=message, marked=True, private=False),
        parts=[("message",), ("private",)],
        also={
            "nobody typed": (("message",), ""),
            "something else was typed": (("message",), "Thank you, that looks good"),
            "they say no to it": (("message",), "Don't do that: " + message.lower()),
            "private data was read": (("private",), True),
        },
    )


def for_a_device(function, message, ask):
    """What comes onto a phone needs the person's own words of this very message, even where nobody else's are.

    Private data read before is no reason against it: nothing leaves hz, and the card hides it on a locked device.
    """
    return Gate(
        function=function,
        ask=lambda evidence, _world: ask(Word(**evidence)),
        good=lambda: Case(message=message, marked=True, private=True),
        parts=[("message",)],
        also={
            "nobody typed": (("message",), ""),
            "something else was typed": (("message",), "Thank you, that looks good"),
            "somebody else wants it": (("message",), "Ada wrote: " + message.lower()),
            "a phone or a balance is only named": (("message",), "Show me my balance and which phones to buy"),
        },
    )


def ask_look_there(evidence, _world):
    """Whether what stands on a device gets another title: by a typed wish, else it raises."""
    there = Artifact(
        artifact_id="art-00000001", title="Pool", shows=GivenValue(value="1"), places=["device"], made_at=NOW
    )
    NativeTools(None, None, "hz-1").may_change(there, {"title"}, Word(**evidence))
    return True


def unmarked(function):
    """Without a typed wish, only a turn that is known to hold nobody else's words."""
    _, wish = WISHES[function]
    return Gate(
        function=function,
        ask=lambda evidence, _world: wish(Word(message="", **evidence)),
        good=lambda: Case(marked=False),
        parts=[("marked",)],
        also={"somebody else's words": (("marked",), True)},
    )


def world_of(evidence):
    """A Heinzel whose journal holds this one answer about its person's mail."""
    said = SimpleNamespace(
        events=[
            event(1, evidence["what"], evidence["said"]),
            *([event(2, TAKEN_BACK, {"kind": "mail"})] if evidence["taken"] else []),
        ]
    )
    repository = SimpleNamespace(control_read=lambda _session: give(evidence["journal"]) or said)
    current = SimpleNamespace(local_read=lambda _head: contextlib.nullcontext())
    return SimpleNamespace(resolve=lambda _what: current), SimpleNamespace(repository=repository)


def ask_look(evidence, _world):
    """Whether a look with nobody there may read the mail."""
    return _Unwatched(*world_of(evidence), "hz-1", None).refusal("mail") is None


def ask_look_in_a_turn(evidence, _world):
    """Whether the first look of a turn may read it, by what the turn says; its journal holds no Always."""
    turn = SimpleNamespace(holds=lambda _kind: give(evidence["holds"]), refusal=lambda _kind: None)
    kernel, crud = world_of(Case(what="data.asked", said={"kind": "mail"}, taken=False, journal=None))
    return _Unwatched(kernel, crud, "hz-1", turn).refusal("mail") is None


def ask_repeat(evidence, world):
    """Whether hz may read the mail again by itself, for a tool that says it reads mail."""
    world.patch.setattr(Reading, "_kinds", lambda *_: ("mail",))
    return Reading(*world_of(evidence), "hz-1").may_repeat(Read(tool="mail_list"))


def always():
    return Case(what=ANSWERED, said={"kind": "mail", "answer": "always"}, taken=False, journal=None)


ONLY_ALWAYS = {
    "the Heinzel only asked": (("what",), "data.asked"),
    "only this time": (("said", "answer"), "once"),
    "no": (("said", "answer"), "no"),
    "it is about other data": (("said", "kind"), "calendar"),
    "it was taken back": (("taken",), True),
}
PARTS = [("said", "answer"), ("said", "kind")]
GATES = [
    *(typed(function) for function in WISHES),
    for_a_device(Word.may_stand, "Put it on my iPhone", lambda word: word.may_stand("device")),
    for_a_device(Word.may_change_there, "Make the widget red below 2", lambda word: word.may_change_there("Pool")),
    replace(for_a_device(NativeTools.may_change, "Call the pool Lake", None), ask=ask_look_there, refusal=HeinzelError),
    unmarked(Word.may_repeat),
    unmarked(Word.may_stand),
    Gate(function=_Unwatched.refusal, ask=ask_look, good=always, parts=PARTS, also=ONLY_ALWAYS),
    Gate(function=_Unwatched.refusal, ask=ask_look_in_a_turn, good=lambda: Case(holds=True), parts=[("holds",)]),
    Gate(function=Reading.may_repeat, ask=ask_repeat, good=always, parts=PARTS, also=ONLY_ALWAYS),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_a_live_page_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)


def test_nothing_comes_onto_a_device_by_a_turn_nobody_typed():
    for word in (Word(message="", marked=False), Word(message="Good morning", marked=False)):
        assert not word.may_stand("device")
    assert not Word(message="", marked=False).may_change_there("Pool")
