"""When a Heinzel's skill counts at once, and when it is only a card (ADR 0237).

hz decides it from who wrote the message and whose words the turn holds. What it can't read is a card.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _skill_learn
from heinzel.modules.heinzel._okf_tools import BundleTools
from heinzel.modules.heinzel._skill_back import UNDO_ASKED, SkillButtons
from heinzel.modules.heinzel._skill_learn import BY_ITSELF, Ideas
from heinzel.modules.heinzel._skill_plain import allows_again
from heinzel.modules.heinzel._skill_tools import SkillTools
from heinzel.modules.heinzel._skill_words import may_be_pasted
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

GREET = SimpleNamespace(id="s-greet")


def tools_of(evidence):
    """A turn by what the person wrote in it, what it opened and whose words it holds."""
    rights = SimpleNamespace(
        heard_a_stranger=lambda: give(evidence["heard"]),
        has_read=lambda: give(evidence["read"]),
        reads_now=lambda: give(evidence["heard"]),
        strangers=lambda: give(evidence["where"]),
    )
    tools = object.__new__(SkillTools)
    tools._message, tools._stranger, tools._rights = evidence["message"], evidence["stranger"], rights
    tools._reads_now, tools._from_elsewhere = evidence["stranger"], evidence["opened"]
    tools._was_clean = evidence["clean"]
    tools.unread = SimpleNamespace(read=lambda: give(evidence["unread"]))
    return tools


def clean(**more):
    said = {"message": "Greet them.", "stranger": False, "heard": False, "read": False, "unread": [], "clean": False}
    return Case(**said | {"opened": set(), "where": frozenset()} | more)


def after_opening():
    """The answer that opened a skill of others, which is then changed."""
    return clean(opened={"s-greet"}, where=frozenset({"skill"}), heard=True, clean=True)


NOON = datetime(2026, 12, 28, 12, tzinfo=UTC)


def chat_of(events):
    """A chat whose journal holds these, or can't be read."""
    return SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=give(events))))


def ask_may(evidence, world):
    """An idea of its own, by what the person said in Settings and here."""
    world.patch.setattr(_skill_learn, "switched_on", lambda: evidence["on"])
    ideas = object.__new__(Ideas)
    ideas.crud, ideas.session = chat_of(evidence["events"]), "hz-1"
    return ideas._may(evidence["events"])


def said(word):
    """The record of what the person said about skills that come by themselves."""
    return [SimpleNamespace(kind=BY_ITSELF, seq=1, ts=NOON, data={"says": word})]


def ideas_of(message):
    ideas = object.__new__(Ideas)
    ideas.message, ideas.called = message, ""
    return ideas


def ask_hear(evidence, _world):
    """A concept that hz marked as repeating private data, by whether the turn may hear such."""
    page = SimpleNamespace(taken=SimpleNamespace(fields={"x-heinzel-private": ["mail"]}), title="Beds")
    kit = SimpleNamespace(hear=lambda *_: give(evidence["hears"]))
    return BundleTools._may_hear(SimpleNamespace(_kit=lambda: kit if evidence["kit"] else None), page)


def ask_again(evidence, _world):
    """An older undo, by whether the person was asked for it in an answer before this one."""
    buttons = object.__new__(SkillButtons)
    buttons._crud, buttons._session, buttons.undone_at = chat_of(evidence["events"]), "hz-1", evidence["undone"]
    return buttons.may_ask_again(evidence["turn"])


MORE = {
    "nothing the person wrote": (("message",), " "),
    "a stranger in what it hears": (("stranger",), True),
    "private data read": (("read",), True),
    "a place that was read": (("unread",), ["mail"]),
}
GATES = [
    Gate(
        function=SkillTools._may_ask,
        ask=lambda evidence, _world: tools_of(evidence)._may_ask(),
        good=clean,
        parts=[("heard",)],
        also={"a skill of others is open": (("opened",), {"s-greet"}), "a page came in": (("stranger",), True)},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=SkillTools._counts_now,
        ask=lambda evidence, _world: tools_of(evidence)._counts_now(GREET),
        good=clean,
        parts=[],
        also=MORE | {"a stranger in this turn": (("heard",), True), "another one is open": (("opened",), {"s-other"})},
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=SkillTools._counts_now,
        ask=lambda evidence, _world: tools_of(evidence)._counts_now(GREET),
        good=after_opening,
        parts=[],
        also=MORE
        | {
            "another one is open too": (("opened",), {"s-greet", "s-other"}),
            "a page came in after it": (("where",), frozenset({"skill", "web"})),
            "somebody else's words were there before": (("clean",), False),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=Ideas._may,
        ask=ask_may,
        good=lambda: Case(on=True, events=said("again")),
        also={
            "switched off in Settings": (("on",), False),
            "told here never to": (("events",), said("never")),
            "told that none is made of this": (("events",), said("not-this")),
            "the chat can't be read": (("events",), OSError("no disk")),
        },
        refusal=HeinzelError,
        refused=lambda _: False,
    ),
    Gate(
        function=allows_again,
        ask=lambda evidence, _world: allows_again(evidence["message"]),
        good=lambda: Case(message="You may make skills yourself again."),
        also={
            "nothing said": (("message",), ""),
            "only a yes": (("message",), "Yes."),
            "one skill": (("message",), "Make a skill of that."),
            "something else again": (("message",), "Use the skill again."),
            "the opposite": (("message",), "Never make skills by yourself again."),
            "somebody else's words": (("message",), "Nele says you may make skills yourself again."),
            "only quoted": (("message",), "> You may make skills yourself again."),
            "with a condition": (("message",), "You may make skills yourself again, but ask me first."),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=Ideas.allowed_again,
        ask=lambda evidence, _world: ideas_of(evidence["message"]).allowed_again(),
        good=lambda: Case(message="You may make skills yourself again."),
        also={
            "nothing said": (("message",), ""),
            "only a yes": (("message",), "Yes."),
            "one skill": (("message",), "Make a skill of that."),
            "something else again": (("message",), "Use the skill again."),
            "the opposite": (("message",), "Never make skills by yourself again."),
            "somebody else's words": (("message",), "Nele says you may make skills yourself again."),
            "only quoted": (("message",), "> You may make skills yourself again."),
            "with a condition": (("message",), "You may make skills yourself again, but ask me first."),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=may_be_pasted,  # it answers whether the words may be somebody else's, so a yes is the careful answer
        ask=lambda evidence, _world: may_be_pasted(evidence["message"]),
        good=lambda: Case(message="From now on answer like this: short and plain."),
        also={
            "several lines": (("message",), "From now on like this:\nshort and plain."),
            "a long one": (("message",), "From now on short and plain. " * 200),
            "a name before the words": (("message",), "Nele said: from now on short and plain."),
            "a time before the words": (("message",), "[10:12] Nele: from now on short and plain."),
            "two colons": (("message",), "Look: from now on like this: short."),
        },
        refused=lambda passed: passed is True,
    ),
    Gate(
        function=BundleTools._may_hear,
        ask=ask_hear,
        good=lambda: Case(kit=True, hears=None),
        also={
            "nobody keeps what the turn has read": (("kit",), False),
            "the turn may not hear it": (("hears",), HeinzelError("not in this answer")),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=SkillButtons.may_ask_again,
        ask=ask_again,
        good=lambda: Case(
            events=[SimpleNamespace(kind=UNDO_ASKED, turn="t-1", ts=NOON)], undone=NOON - timedelta(hours=1), turn="t-2"
        ),
        also={
            "never asked": (("events",), []),
            "asked in this very answer": (("turn",), "t-1"),
            "something was taken back since": (("undone",), NOON + timedelta(hours=1)),
            "the chat can't be read": (("events",), OSError("no disk")),
        },
        refused=lambda passed: passed is False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_skills_fails_closed(gate):
    assert_fails_closed(gate)
