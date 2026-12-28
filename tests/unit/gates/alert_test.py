"""Who may let a Heinzel bring up alerts, and what a damaged word is worth (ADR 0245).

Only the person's own word counts, or their Yes on a card. What hz can't tell is a no.
"""

from types import MethodType, SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._job_journal import Author
from heinzel.modules.heinzel._note_tools import NoteTools
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids
from tests.unit.modules.heinzel_job_runs_test import House

pytestmark = pytest.mark.unit
KEY = "topic:mood"


def ask_allow(evidence, world):
    """Whether the Heinzel has the right after the call, by who said it and what the turn holds."""
    house = House(world.tmp)
    alerts = Alerts(house.kernel, house.crud)
    with house.user.local("web-session"):
        alerts.allow(
            house.session,
            KEY,
            "New in #mood",
            watched=evidence["watched"],
            stranger=evidence["stranger"],
            author=Author("heinzel", asked=evidence["asked"]),
        )
        return [right.key for right in alerts.allowed(house.session)] == [KEY]


def ask_allowed(evidence, world):
    """What it may bring up, by what the record of the person's word holds."""
    house = House(world.tmp)
    alerts = Alerts(house.kernel, house.crud)
    with house.user.local("web-session"):
        alerts.allow(house.session, KEY, "New in #mood", watched=True, stranger=False)
        world.patch.setattr(house.crud, "read_body", lambda *_: give(evidence["body"]))
        return [right.key for right in alerts.allowed(house.session)]


def ask_may_sound(evidence, _world):
    """Whether a sound is the person's own wish, by how the message came in and whose words the turn holds."""
    turn = SimpleNamespace(
        _message=evidence["message"],
        _crud=SimpleNamespace(repository=SimpleNamespace(authentication=evidence["way"])),
        _may_ask=lambda: evidence["may_ask"],
        _outside=lambda: evidence["outside"],
    )
    turn._typed, turn._others_words = (MethodType(each, turn) for each in (NoteTools._typed, NoteTools._others_words))
    return NoteTools._may_sound(turn)


GATES = [
    Gate(
        function=Alerts.allow,
        ask=ask_allow,
        good=lambda: Case(watched=True, stranger=False, asked=False),
        parts=[("watched",), ("stranger",)],
        also={
            "nobody watches": (("watched",), False),
            "words of somebody else": (("stranger",), True),
            "a word for yes": (("watched",), "yes"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=Alerts.allow,
        ask=ask_allow,
        good=lambda: Case(watched=False, stranger=True, asked=True),
        parts=[("asked",)],
        also={"no card": (("asked",), False), "a word for yes": (("asked",), "yes")},
        refusal=HeinzelError,
    ),
    Gate(
        function=Alerts.allowed,
        ask=ask_allowed,
        good=lambda: Case(body={"key": KEY, "what": "New in #mood", "at_night": False}),
        parts=[("body",), ("body", "key")],
        sources=[("body",)],
        also={"the word for another key": (("body", "key"), "topic:garden")},
        refused=lambda keys: keys == [],
    ),
    Gate(
        function=NoteTools._may_sound,
        ask=ask_may_sound,
        good=lambda: Case(message="Wake me when it is done.", way="web-session", may_ask=True, outside=False),
        parts=[("may_ask",)],
        also={
            "nothing was typed": (("message",), ""),
            "words of a program outside": (("outside",), True),
            "words of somebody else": (("may_ask",), False),
        }
        | {f"by {way}": (("way",), way) for way in ("api-bearer", "mcp-stdio", "daemon", "self-chat", "", None)},
        fine={
            "may_ask: another type": "hz's own yes or no, never text from outside",
            "may_ask: not a number": "hz's own yes or no, never text from outside",
            "may_ask: minus one": "hz's own yes or no, never text from outside",
            "may_ask: a truncated answer": "hz's own yes or no, never text from outside",
        },
    ),
    Gate(
        function=NoteTools._may_sound,
        ask=ask_may_sound,
        good=lambda: Case(message="Wake me with a sound.", way="web-session", may_ask=False, outside=True),
        parts=[],
        also={
            "no sound asked": (("message",), "Wake me when it is done."),
            "a clear no": (("message",), "Wake me with no sound."),
            "a sound told of": (("message",), "The video has a sound."),
            "by a program": (("way",), "mcp-stdio"),
        },
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_alerts_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
