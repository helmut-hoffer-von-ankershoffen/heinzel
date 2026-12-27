"""Who may let a Heinzel bring up alerts, and what a damaged word is worth (ADR 0245).

Only the person's own word counts, or their Yes on a card. What hz can't tell is a no.
"""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._job_journal import Author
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
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_alerts_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
