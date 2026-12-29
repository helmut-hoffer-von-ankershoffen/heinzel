"""The expression of a rule on its own: three values, bands, brackets, what is refused, and how it reads (ADR 0264)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from heinzel.modules.heinzel._job_models import Aside, HeinzelJob, JobWhen
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._rule_models import Comparison, Rule, counts, holds, read, truth
from heinzel.modules.heinzel._rule_sides import on_schedule, on_trigger, rule_of
from heinzel.modules.heinzel._rule_words import in_words, notation

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 28, 18, 0, tzinfo=UTC)
NAMES = {"p-1": "home", "p-2": "work", "p-3": "Garden"}


def one(name="mac_busy", **more):
    return {"of": name, "is": True} | more


def many(how, *parts):
    return {how: list(parts)}


@pytest.mark.parametrize(
    ("tree", "values", "outcome"),
    [
        (many("all", one(), one()), [True, True], True),
        (many("all", one(), one()), [None, False], False),
        (many("all", one(), one()), [None, True], None),
        (many("any", one(), one()), [None, True], True),
        (many("any", one(), one()), [None, False], None),
        (many("any", one(), one()), [False, False], False),
        ({"not": one()}, [None], None),
        ({"not": one()}, [False], True),
        ({"not": many("any", one(), one())}, [False, None], None),
        ({"not": many("any", one(), one())}, [False, False], True),
        (many("all", {"not": many("any", one(), one())}, one(), one()), [False, False, True, True], True),
        (many("all", {"not": many("any", one(), one())}, one(), one()), [None, False, True, True], None),
        (many("any", one(), many("all", one(), one())), [False, True, True], True),
        (many("any", one(), many("all", one(), one())), [False, True, None], None),
        (many("any", one(), many("all", one(), one())), [None, False, None], None),
    ],
)
def test_and_or_and_not_with_a_value_nobody_knows(tree, values, outcome):
    assert truth(read(tree), values) is outcome


@pytest.mark.parametrize(
    ("way", "limit", "back", "steps"),
    [
        ("more", 10, 7, [(10, False), (11, True), (8, True), (7, True), (6, False), (9, False), (11, True)]),
        ("less", 0, 2, [(0, False), (-1, True), (1.5, True), (2, True), (2.1, False), (1, False), (-0.5, True)]),
        ("more", 5, None, [(5, False), (6, True), (5, False)]),
    ],
)
def test_a_number_that_has_crossed_stays_across_until_it_is_past_the_other_limit(way, limit, back, steps):
    each, before = Comparison(of="battery", way=way, value=limit, back=back), None
    for value, so in steps:
        before = holds(each, value, before)
        assert before is so, value


def test_a_value_of_another_kind_can_not_be_compared():
    assert holds(Comparison(of="x", way="more", value=5), "six", None) is None
    assert holds(Comparison(of="x", way="more", value=0), value=True, before=None) is None
    assert holds(Comparison(of="x", way="is", value=1), value=True, before=None) is False
    assert holds(Comparison(of="x", way="is", value=("Red", "failed")), " FAILED ", None) is True


def test_an_hour_begins_at_that_very_minute():
    each = Comparison(of="clock", way="more", value="20:00")
    assert [holds(each, at, None) for at in (1199, 1200, 1439, 0)] == [False, True, True, False]


def test_what_counts_only_for_a_while_ends_by_itself():
    each = Comparison(of="near", way="is", value=False, at="p-1", within=30)
    assert counts(each, so=True, since=NOW, now=NOW + timedelta(minutes=30)) is True
    assert counts(each, so=True, since=NOW, now=NOW + timedelta(minutes=31)) is False
    assert counts(each, so=True, since=None, now=NOW) is False  # so since before hz looked
    assert counts(each, so=None, since=NOW, now=NOW) is None


@pytest.mark.parametrize(
    ("when", "says"),
    [
        ({"of": "battery"}, "one of more, less"),
        ({"of": "battery", "less": 5, "more": 9}, "one of more, less"),
        ({"of": "battery", "less": "much"}, "a number"),
        ({"of": "battery", "less": 20, "back": 10}, "above"),
        ({"of": "battery", "more": 20, "back": 30}, "below"),
        ({"of": "battery", "is": True, "back": 3}, "beside more or less"),
        ({"of": "battery", "less": 5, "code": "import os"}, "has no"),
        ({"near": True, "at": "home"}, 'stands in of: {"of": "near", "at": "home"'),
        ({"judge": {}, "is": "angry"}, 'stands in of: {"of": "near"'),
        ({"all": [one()]}, "2 to 8"),
        ({"all": [one()] * 9}, "2 to 8"),
        ({"all": [one(), one()], "of": "battery"}, "nothing else"),
        ({"any": [{"all": [one()] * 7}, {"all": [one()] * 6}]}, "12 comparisons"),
        ({"not": {"not": {"not": {"not": one()}}}}, "4 levels"),
        ({"not": one("near", at="home", within=20)}, "write the opposite"),
        (one("near", at="home", within=5), "10 to 120"),
        ({"of": {"file": "x" * 5000}, "is": 1}, "too long"),
        ("exec('x')", "object|dictionary"),
    ],
)
def test_what_is_no_rule_is_refused_with_a_reason(when, says):
    with pytest.raises(ValidationError, match=says):
        Rule(when=when)


def test_what_ends_by_itself_wakes_only_as_it_begins():
    with pytest.raises(ValidationError, match='only with wake "true"'):
        Rule(when=one("near", at="home", within=20), wake="both")


def test_a_rule_belongs_to_its_expression_and_not_to_its_words():
    rule = Rule(when=one())
    assert rule.digest == rule.model_copy(update={"said": in_words(rule, {})}).digest
    assert rule.digest != Rule(when=one(), wake="both").digest


# Either or ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [JobWhen, OwnWhen])
@pytest.mark.parametrize(
    "times", [{"times": ["08:00"]}, {"every_minutes": 60}, {"days": ["mon"], "times": ["08:00"]}, {"but": []}]
)
def test_a_task_never_runs_on_a_schedule_and_on_a_trigger(kind, times):
    said = {"rule": {"when": one()}, **times}
    if times == {"but": []}:
        assert kind.model_validate(said).rule is not None
        return
    with pytest.raises(ValidationError, match="not on both"):
        kind.model_validate(said)
    with pytest.raises(ValidationError, match="not on both"):  # nor when somebody else's file says so
        HeinzelJob.model_validate({"job_id": "a", "title": "a", "task": "a", "when": said})


def test_to_and_fro_keeps_what_was_set_on_the_other_side():
    when = JobWhen(times=["08:00"], days=["mon", "tue"])
    on = on_trigger(JobWhen, when, Rule(when=one()))
    assert on.times == []
    assert on.aside == Aside(schedule={"times": ["08:00"], "days": ["mon", "tue"]})
    back = on_schedule(on)
    assert (back.times, back.days, back.rule) == (["08:00"], ["mon", "tue"], None)
    assert rule_of(back) == on.rule
    assert on_trigger(JobWhen, back, rule_of(back)) == on


def test_a_task_without_a_rule_is_stored_as_before():
    assert {"rule", "aside"}.isdisjoint(JobWhen(times=["08:00"]).model_dump(mode="json"))


# In words -------------------------------------------------------------------------------------------------------------

FREEZING = many(
    "any",
    {"of": "degrees", "at": "p-1", "less": 0, "back": 2},
    {"of": "degrees", "at": "p-2", "less": 0, "back": 2},
)
LEAVING = many(
    "all",
    {"not": many("any", one("near", at="p-1"), one("near", at="p-2"))},
    {"of": "weather", "at": "here", "is": ["rain", "snow"]},
)
EVENING = many(
    "all",
    {"not": one("near", at="p-1")},
    {"of": "clock", "more": "20:00"},
    {"of": "weekday", "is": ["mon", "tue", "wed", "thu", "fri"]},
)
GARDEN = many(
    "all", {"of": "degrees", "at": "p-3", "more": 28, "back": 25}, {"not": {"of": "weather", "at": "p-3", "is": "rain"}}
)


@pytest.mark.parametrize(
    ("when", "wake", "en", "de"),
    [
        (
            FREEZING,
            "true",
            "when either it is below 0 °C at home (until above 2 °C) or it is below 0 °C at work (until above 2 °C)",
            ("wenn es zuhause unter 0 °C (bis über 2 °C) ist oder es bei der Arbeit unter 0 °C (bis über 2 °C) ist"),
        ),
        (
            LEAVING,
            "true",
            (
                "when it is not so that (either you are at home or you are at work), and also it rains or it "
                "snows where you are"
            ),
            ("wenn nicht gilt, dass (du zuhause bist oder du bei der Arbeit bist) und es bei dir regnet oder schneit"),
        ),
        (
            EVENING,
            "true",
            "when you are not at home, and also it is from 20:00 on, and also it is a weekday (Monday to Friday)",
            ("wenn du nicht zuhause bist und es ab 20:00 Uhr ist und es ein Werktag (Montag bis Freitag) ist"),
        ),
        (
            GARDEN,
            "both",
            (
                "each time this begins or ends: it is above 28 °C at “Garden” (until below 25 °C), and also it "
                "is not so at "
                "“Garden” that it rains"
            ),
            (
                "jedes Mal, wenn es beginnt oder endet, dass es bei „Garden“ über 28 °C (bis unter 25 °C) ist und es "
                "nicht so ist, dass es bei „Garden“ regnet"
            ),
        ),
        (
            many("any", one("on_battery"), many("all", one(), one("network", **{"is": False}))),
            "false",
            (
                "when this stops being so: either your Mac is on battery or (your Mac is busy, and also your "
                "Mac has no network)"
            ),
            (
                "wenn nicht mehr gilt, dass dein Mac auf Akku läuft oder (dein Mac viel zu tun hat und dein Mac "
                "kein Netz hat)"
            ),
        ),
    ],
)
def test_the_sentence_says_the_brackets_and_each_place_in_both_languages(when, wake, en, de):
    said = in_words(Rule(when=when, wake=wake), NAMES)
    assert said.en == en
    assert said.de == de


def test_the_expression_has_one_part_a_line_and_brackets_of_its_own():
    lines = [f"{'  ' * each.depth}{each.text}" for each in notation(Rule(when=LEAVING), NAMES)]
    assert lines == [
        "NOT (",
        "  near at home is yes",
        "  OR near at work is yes",
        ")",
        "AND weather at here is rain or snow",
    ]
    assert [each.part for each in notation(Rule(when=LEAVING), NAMES)] == [None, 0, 1, None, 2]


def test_a_place_that_is_gone_says_so():
    assert "not named any more" in in_words(Rule(when=one("near", at="p-9")), NAMES).en
