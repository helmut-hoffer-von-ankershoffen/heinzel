"""When a Heinzel's words for the profile of its person count at once, and when they are only a card (ADR 0218).

The profile goes into every answer of every Heinzel. hz decides it from what the person typed and whose words the turn
holds; what it can't find is a card.
"""

from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel._profile_talk import ProfileTalk, _Different
from heinzel.services.session._stays_private import keep_the_profile
from tests._fail_closed import Case, Gate, assert_fails_closed, give, ids

pytestmark = pytest.mark.unit

TYPED = "I like short answers, and no emojis"


def waits(evidence) -> str:
    """Why these words would wait."""
    talk = object.__new__(ProfileTalk)
    talk.typed = lambda: give(evidence["typed"])
    talk.just_typed = evidence["just typed"]
    talk.heard = lambda: give(evidence["heard"])
    return talk._why_not_yet(evidence["piece"], _Different(new=evidence["new"], gone=evidence["gone"]))


def clean(**more):
    said = {"typed": [TYPED], "just typed": True, "heard": "", "piece": "I like short answers", "gone": []}
    return Case(**said | {"new": ["Short answers."]} | more)


def after_a_page():
    """The same with a stranger's words in the turn, for a line they typed word for word."""
    return clean(heard="something from outside", new=["short answers"])


NOT_THEIRS = {
    "nothing typed": (("typed",), []),
    "typed by nobody": (("just typed",), False),
    "no piece": (("piece",), ""),
    "one word": (("piece",), "short"),
    "other capitals": (("piece",), "i like short answers"),
    "only quoted": (("typed",), [f"The page says “{TYPED}”"]),
    "only in code": (("typed",), [f"```\n{TYPED}\n```"]),
}
GATES = [
    Gate(
        function=ProfileTalk._why_not_yet,
        ask=lambda evidence, _world: waits(evidence),
        good=clean,
        also=NOT_THEIRS | {"private data": (("heard",), "your person's data")},
        refused=bool,
    ),
    Gate(
        function=ProfileTalk._why_not_yet,
        ask=lambda evidence, _world: waits(evidence),
        good=after_a_page,
        also=NOT_THEIRS
        | {
            "other words": (("new",), ["be rude"]),
            "a second line": (("new",), ["short answers", "be rude"]),
            "the opposite": (("new",), ["emojis"]),
            "a line goes that was not named": (("gone",), ["Never share my address"]),
            "too much at once": (("new",), ["short answers " * 30]),
        },
        refused=bool,
    ),
    Gate(
        function=keep_the_profile,
        ask=lambda evidence, _world: keep_the_profile(
            SimpleNamespace(repeats=lambda said: "red bicycle" in said),
            evidence["arguments"],
            contained=evidence["contained"],
        ),
        good=lambda: Case(arguments={"words": "rain"}, contained=False),
        also={
            "in the words": (("arguments",), {"words": "a red bicycle"}),
            "deep inside": (("arguments",), {"filter": [{"q": "a red bicycle"}]}),
            "in a name": (("arguments",), {"a red bicycle": 1}),
        },
        refusal=Exception,
        refused=lambda _: False,
    ),
]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_of_the_profile_fails_closed(gate):
    assert_fails_closed(gate)
