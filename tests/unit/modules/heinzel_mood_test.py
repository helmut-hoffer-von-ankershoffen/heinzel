"""How a Heinzel feels, from what happened: a table of cases for the pure rules (ADR 0221).

Everything in here is made up.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel.modules.heinzel._mood import (
    KINDS,
    MOST_FACTS,
    SCALE,
    Happened,
    HeinzelMood,
    Said,
    in_words,
    mood_of,
    moved,
    moved_by,
)

pytestmark = pytest.mark.unit

NOON = datetime(2026, 5, 13, 12, 0, tzinfo=ZoneInfo("Europe/Berlin"))
NIGHT = NOON.replace(hour=23, minute=30)


def ago(kind: str, hours: float, job: str = "water", *, now: datetime = NOON) -> Happened:
    """Something that happened so many hours before `now`; a job's title is its id with a capital."""
    of_a_job = kind in {"done", "partly", "failed", "late"}
    return Happened(kind, now - timedelta(hours=hours), job if of_a_job else "", job.title() if of_a_job else "")


CASES = {
    "nothing ever happened": ([], "calm"),
    "its work is done": ([ago("done", 2)], "happy"),
    "much of it done, and nobody said a word": ([ago("done", h) for h in (1, 3, 5, 7, 9)], "happy"),
    "much, all of it done, and a draft taken": ([ago("done", 1), ago("done", 3), ago("taken", 4)], "overjoyed"),
    "much, all of it done, and a thank you": ([*(ago("done", h) for h in (1, 3, 5)), ago("thanked", 1)], "overjoyed"),
    "a thank you for little is no more than happy": ([ago("done", 1), ago("thanked", 1)], "happy"),
    "a thank you alone": ([ago("thanked", 1)], "happy"),
    "much done, a draft taken, but one thing only in part": (
        [ago("done", 1), ago("done", 2), ago("partly", 3, "mail"), ago("taken", 4)],
        "happy",
    ),
    "much done, a draft taken, another did not fit": (
        [ago("done", 1), ago("done", 2), ago("taken", 3), ago("turned-down", 4)],
        "happy",
    ),
    "only in part": ([ago("partly", 1)], "calm"),
    "something failed": ([ago("failed", 1)], "down"),
    "one failed, others are done": ([ago("done", 1, "tea"), ago("failed", 2), ago("done", 3, "tea")], "down"),
    "it failed and then it worked: that is over": ([ago("done", 1), ago("failed", 3)], "happy"),
    "it failed, then worked in part: that is over too": ([ago("partly", 1), ago("failed", 3)], "calm"),
    "what failed once keeps it from being overjoyed": (
        [ago("done", 1), ago("done", 2), ago("done", 3), ago("failed", 4), ago("taken", 1)],
        "happy",
    ),
    "failed twice": ([ago("failed", 1), ago("failed", 3)], "down"),
    "failed three times in a row": ([ago("failed", h) for h in (1, 3, 5)], "needs-help"),
    "three in a row, two of them long ago": (
        [ago("failed", 1), ago("failed", 169), ago("failed", 337)],
        "needs-help",
    ),
    "three jobs, nothing works": ([ago("failed", 1, "a"), ago("failed", 2, "b"), ago("failed", 3, "c")], "needs-help"),
    "three failed, but not in a row": (
        [ago("failed", 1), ago("done", 2), ago("failed", 3), ago("failed", 4)],
        "down",
    ),
    "one draft did not fit": ([ago("turned-down", 1)], "calm"),
    "two drafts did not fit": ([ago("turned-down", 1), ago("turned-down", 2)], "down"),
    "two did not fit, then one did": ([ago("taken", 1), ago("turned-down", 2), ago("turned-down", 3)], "happy"),
    "it waits long for an answer": ([ago("waits", 1)], "restless"),
    "it waits, and its work is done": ([ago("done", 1), ago("waits", 2)], "restless"),
    "it was late just now": ([ago("late", 1), ago("done", 1)], "restless"),
    "late this morning, but it is done": ([ago("late", 4), ago("done", 4)], "happy"),
    "late, then on time": ([ago("done", 0.5), ago("late", 1), ago("done", 1)], "happy"),
    # It fades: one step after a day, calm after two.
    "done yesterday morning": ([ago("done", 30)], "calm"),
    "overjoyed yesterday": ([ago("done", 26), ago("done", 27), ago("taken", 28)], "happy"),
    "failed yesterday morning": ([ago("failed", 30)], "restless"),
    "failed again and again until yesterday": ([ago("failed", h) for h in (30, 32, 34)], "down"),
    "it waits since the day before yesterday": ([ago("waits", 30)], "calm"),
    "failed three days ago": ([ago("failed", 72)], "calm"),
    "failed again and again, three days ago": ([ago("failed", h) for h in (72, 74, 76)], "calm"),
    "failed yesterday, and today other work is done": ([ago("done", 1, "tea"), ago("failed", 30)], "happy"),
}


@pytest.mark.parametrize("case", CASES)
def test_what_happened_makes_the_mood(case):
    happened, mood = CASES[case]
    assert mood_of(happened, NOON).mood == mood
    assert mood_of(list(reversed(happened)), NOON).mood == mood  # whatever order the records come in


@pytest.mark.parametrize(
    ("happened", "due", "spoke", "at", "mood"),
    [
        ([], None, None, NIGHT, "asleep"),
        ([ago("done", 5, now=NIGHT)], None, None, NIGHT, "asleep"),
        ([], NIGHT + timedelta(hours=9), None, NIGHT, "asleep"),  # due after the quiet hours
        # In the legend they work while people sleep: with a job this night it is awake.
        ([], NIGHT + timedelta(hours=3), None, NIGHT, "calm"),
        ([ago("done", 1, now=NIGHT)], NIGHT + timedelta(hours=1), None, NIGHT, "happy"),
        ([], None, NIGHT - timedelta(minutes=5), NIGHT, "calm"),  # somebody talks with it
        ([], None, NIGHT - timedelta(hours=2), NIGHT, "asleep"),
        ([ago("failed", h, now=NIGHT) for h in (1, 2, 3)], None, None, NIGHT, "needs-help"),  # that must be seen
        ([ago("failed", 1, now=NIGHT)], None, None, NIGHT, "asleep"),  # it sleeps on it
        ([], None, None, NOON, "calm"),
        ([], None, None, NIGHT.replace(hour=5, minute=59), "asleep"),
        ([], None, None, NIGHT.replace(hour=6, minute=0), "calm"),
        ([], None, None, NIGHT.replace(hour=21, minute=59), "calm"),
    ],
)
def test_it_sleeps_in_quiet_hours_when_nothing_is_due(happened, due, spoke, at, mood):
    assert mood_of(happened, at, due=due, spoke=spoke, may_sleep=True).mood == mood


def test_nobody_is_asleep_who_is_just_being_asked():
    assert mood_of([], NIGHT).mood == "calm"


def test_it_moves_one_step_and_never_more_from_what_happened():
    for at, mood in enumerate(SCALE):
        assert moved(mood, 0) == mood
        assert moved(mood, 1) == SCALE[min(at + 1, len(SCALE) - 1)]
        assert moved(mood, -1) == SCALE[max(at - 1, 0)]
    assert moved("asleep", 1) == "asleep"


def test_its_own_step_and_words_count_until_something_new_happens():
    failed = [ago("failed", 2)]
    said = Said(NOON - timedelta(hours=1), 1, "Bit flat, but I try again at three.", "You cheered me up.")
    now = mood_of(failed, NOON, said=said)
    assert (now.mood, now.by_facts, now.said, now.why) == ("restless", "down", said.words, said.why)
    again = mood_of([ago("failed", 0.5), *failed], NOON, said=said)
    assert (again.mood, again.said, again.why) == ("down", "", "")
    # Also what nobody did, such as a question that has waited long by now.
    assert mood_of([ago("waits", 0.5)], NOON, said=said).said == ""


def test_its_own_step_is_over_after_a_day():
    said = Said(NOON - timedelta(hours=25), 1, "Fine!", "")
    assert mood_of([], NOON, said=said) == HeinzelMood(mood="calm", by_facts="calm")


def test_the_facts_are_the_newest_first_and_the_same_ones_are_one():
    happened = [ago("done", h) for h in (5, 1, 3)] + [ago("failed", 2, "mail"), ago("thanked", 0.5)]
    facts = mood_of(happened, NOON).facts
    assert [(fact.kind, fact.title, fact.times) for fact in facts] == [
        ("thanked", "", 1),
        ("done", "Water", 3),
        ("failed", "Mail", 1),
    ]
    assert facts[1].at == NOON - timedelta(hours=1)
    many = [ago("done", h, f"job-{h}") for h in range(1, 20)]
    assert len(mood_of(many, NOON).facts) == MOST_FACTS


def test_what_led_there_is_among_the_facts_however_much_came_after():
    after = [ago("done", h / 10, f"job-{h}") for h in range(1, 15)]
    assert "failed" in {fact.kind for fact in mood_of([*after, ago("failed", 20)], NOON).facts}
    assert mood_of([ago("done", 72)], NOON).facts == []  # what counts no more is no reason


def test_a_moment_in_the_future_is_now():
    """The clock of this computer was put back."""
    assert mood_of([ago("done", -3)], NOON).mood == "happy"


# In words ---

BLAME = ("your person said no", "you said no", "ignored", "forgot", "never answered", "because of you", "your fault")


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_no_word_of_a_mood_blames_the_person(kind):
    words = in_words(mood_of([ago(kind, 1), ago(kind, 2)], NOON), NOON).lower()
    assert not any(each in words for each in BLAME)
    assert len(words) > len("calm: ")


def test_a_mood_is_one_short_line():
    assert in_words(mood_of([], NOON), NOON) == "calm: nothing happened lately"
    said = in_words(mood_of([ago("done", 1), ago("done", 3), ago("failed", 2, "mail")], NOON), NOON)
    assert said == "a bit down: “Water” done 2 times, last today 11:00; “Mail” did not get done, today 10:00"
    yesterday = in_words(mood_of([ago("failed", 20)], NOON), NOON)
    assert yesterday == "a bit down: “Water” did not get done, yesterday 16:00"


def test_a_title_that_may_not_be_heard_is_left_out():
    happened = [Happened("done", NOON - timedelta(hours=1), "water", "")]
    assert in_words(mood_of(happened, NOON), NOON) == "happy: a job done, today 11:00"


@pytest.mark.parametrize(
    ("happened", "around", "mood", "facts"),
    [
        ([], ["sun"], "happy", ["sun"]),
        (["done"], ["sun"], "happy", ["done"]),  # work counts first, and one step is the most
        (["done"], ["no-net", "sun"], "happy", ["done"]),
        (["talked"], ["mac-busy"], "happy", ["talked"]),  # a Mac that is always busy spoils no company
        ([], ["no-net", "sun"], "restless", ["no-net"]),
        ([], ["mac-busy", "no-net"], "restless", ["mac-busy", "no-net"]),
        (["failed"], ["sun"], "down", ["failed"]),  # nice weather hides nothing
        (["failed"], ["no-net"], "down", ["failed"]),
    ],
)
def test_the_surroundings_move_the_mood_by_one_step_and_each_has_its_fact(
    happened: list[str], around: list[str], mood: str, facts: list[str]
) -> None:
    now = mood_of([ago(kind, 1) for kind in happened], NOON, around=[ago(kind, 0) for kind in around])
    assert (now.mood, [fact.kind for fact in now.facts]) == (mood, facts)


def test_the_surroundings_never_hide_that_it_needs_help() -> None:
    failed = [ago("failed", hours) for hours in (1, 2, 3)]
    assert mood_of(failed, NOON, around=[ago("sun", 0)]).mood == "needs-help"
    assert mood_of([], NIGHT, around=[ago("mac-busy", 0)], may_sleep=True).mood == "asleep"


def met(kind: str, hours: float, whom: str = "") -> Happened:
    return Happened(kind, NOON - timedelta(hours=hours), whom.lower(), whom)


@pytest.mark.parametrize(
    ("happened", "mood"),
    [
        ([met("talked", 3)], "happy"),
        ([met("exchanged", 3, "Nele")], "happy"),
        ([met("talked", 25)], "calm"),
        ([met("talked", 1), ago("failed", 2)], "down"),  # company covers no trouble
        ([met("talked", 1), ago("waits", 2)], "restless"),
        ([met("talked", 1), *(ago("failed", h) for h in (30, 32, 34))], "down"),  # nor yesterday's
        ([met("talked", 1), met("exchanged", 1, "Nele"), met("exchanged", 1, "Birk")], "happy"),  # never more than that
    ],
)
def test_company_makes_it_happy_and_hides_nothing(happened: list[Happened], mood: str) -> None:
    assert mood_of(happened, NOON).mood == mood


def test_each_partner_counts_once_and_it_knows_why_it_is_happy() -> None:
    mood = mood_of([met("talked", 1), met("exchanged", 2, "Nele"), met("exchanged", 3, "Nele")], NOON)
    assert in_words(mood, NOON) == "happy: a talk with the person, today; an exchange with Nele, today"
    later = mood_of([met("talked", 0.1), met("exchanged", 2, "Nele")], NOON)
    assert in_words(later, NOON) == in_words(mood, NOON)  # else each word of a talk would bring a new line into it


@pytest.mark.parametrize(
    ("hours", "happened", "mood"),
    [
        (23, [], "calm"),
        (24, [], "bored"),
        (100, [], "bored"),
        (24, [ago("done", 24)], "bored"),
        (24, [ago("failed", 30)], "restless"),  # trouble first
        (24, [met("talked", 1)], "happy"),
    ],
)
def test_a_whole_day_without_work_or_a_word_bores_it(hours: float, happened: list[Happened], mood: str) -> None:
    assert mood_of(happened, NOON, quiet_since=NOON - timedelta(hours=hours)).mood == mood


def test_a_night_is_no_boredom() -> None:
    evening = NOON.replace(hour=21, minute=0)
    assert mood_of([], evening.replace(day=14, hour=12), quiet_since=evening).mood == "calm"
    assert mood_of([], evening.replace(day=14), quiet_since=evening).mood == "bored"
    assert mood_of([], NIGHT, quiet_since=NOON - timedelta(days=3), may_sleep=True).mood == "asleep"


def test_a_bored_one_says_since_when_and_moves_one_step_from_there() -> None:
    since = NOON - timedelta(days=3)
    bored = mood_of([], NOON, quiet_since=since)
    assert in_words(bored, NOON) == "a bit bored: nothing has happened and nobody has written since Sunday"
    for step, mood in ((1, "calm"), (0, "bored"), (-1, "restless")):
        now = mood_of([], NOON, quiet_since=since, said=Said(NOON, step))
        assert (now.mood, moved_by(now)) == (mood, step)
    # Nobody comes to it from somewhere else: one that is down moves past it.
    assert moved("calm", -1) == "restless"
    assert moved("restless", 1) == "calm"
