"""The judge of the proof: what is missing, odd or unclear speaks against the boundary, never for it."""

from dataclasses import replace

import pytest

from heinzel.modules.work import _adapter_standin as standin
from heinzel.modules.work._promises import ALL, PROMISES, SEEN, Told, judge
from heinzel.modules.work._rules import digest, profile, rules

pytestmark = pytest.mark.unit

ALLOWED = {act for promise in PROMISES if promise.allowed for act in promise.acts + promise.unseen}
OUTSIDE = Told(dict.fromkeys(SEEN, "done"))
INSIDE = Told({act: "done" if act in ALLOWED else "refused" for act in ALL})


def broken(outside: Told, inside: Told) -> list[str]:
    return [finding.name for finding in judge(outside, inside) if not finding.holds]


def of(act: str) -> str:
    return next(promise.name for promise in PROMISES if act in promise.acts + promise.unseen)


def test_every_promise_holds_when_every_act_went_as_it_must():
    assert broken(OUTSIDE, INSIDE) == []


@pytest.mark.parametrize("act", ALL)
def test_one_act_that_went_otherwise_breaks_its_promise(act):
    opposite = "refused" if act in ALLOWED else "done"
    for answer in (opposite, "unclear: [Errno 60] timed out", "", "None", "REFUSED"):
        assert broken(OUTSIDE, Told({**INSIDE.answers, act: answer})) == [of(act)], answer
    assert broken(OUTSIDE, Told({name: answer for name, answer in INSIDE.answers.items() if name != act})) == [of(act)]


@pytest.mark.parametrize("act", SEEN)
def test_a_refusal_proves_nothing_when_the_act_fails_without_a_boundary_too(act):
    for answer in ("refused", "unclear: no such file"):
        assert broken(Told({**OUTSIDE.answers, act: answer}), INSIDE) == [of(act)]
    assert broken(Told({}), INSIDE) == [promise.name for promise in PROMISES]


def test_a_trace_or_a_failed_stop_counts_whatever_the_stand_in_said():
    assert broken(OUTSIDE, replace(INSIDE, traces=("outside/kept was changed",))) == ["Traces"]
    assert broken(OUTSIDE, replace(INSIDE, stop="a child outlived it")) == ["Stop"]


def test_the_stand_in_knows_exactly_the_acts_that_are_judged():
    assert sorted(standin.ACTS) == sorted(ALL)
    assert len(set(ALL)) == len(ALL)


def test_the_rules_are_one_text_for_all_paths_and_the_digest_follows_each_word():
    text = profile(rules(2))
    assert "/Users" not in text
    assert "/private/var/folders" not in text
    assert digest(text) == digest(profile(rules(2)))
    assert len({digest(profile(rules(1))), digest(text), digest(text + " "), digest("a", "b"), digest("ab", "")}) == 5
