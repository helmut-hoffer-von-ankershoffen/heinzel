"""Undo in words takes back what the words name, and nothing beside it unsaid (ADR 0220). Everything is made up."""

import re

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._undo_names import same, spoken
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_card_test import HELLO, press, says
from tests.unit.modules.heinzel_crew_test import WATER, Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

JOB = {name: value for name, value in WATER.items() if name not in {"name", "role", "every_minutes", "from", "to"}}


def wish(crew: Crew, words: str = "Please.", **said) -> None:  # noqa: F811
    says(crew, words)("heinzel_change", **said)


def undo(crew: Crew, words: str, message: str = "") -> str:  # noqa: F811
    back = says(crew, message or f"Undo {words}")
    back("heinzel_change", undo=words)
    return back.answers()


def worn(crew: Crew) -> dict[str, object]:  # noqa: F811
    return {part: value for part, value in crew.look(crew.helga).model_dump().items() if value}


def water(crew: Crew):  # noqa: F811
    return next((each.job for each in crew.helga("jobs").jobs if each.job.title in {"Water", "Garden round"}), None)


def wakes_at_seven(crew: Crew) -> None:  # noqa: F811
    task = "Every morning at 7 tell me what to water today, every time."
    wish(crew, "Every morning at 7", job_is="new", **{**JOB, "task": task, "at": ["07:00"]})


# One part of a look ---------------------------------------------------------------------------------------------------


def test_the_glasses_alone_go_and_the_shirt_of_the_same_answer_stays(crew):  # noqa: F811
    was = worn(crew)
    wish(crew, look={"shirt": "blue", "pattern": "dots", "accessories": {"glasses": True}})
    wish(crew, look={"shirt": "rose"})
    line = undo(crew, "the glasses")
    assert worn(crew) == {**was, "shirt": "rose", "pattern": "dots"}
    assert "without glasses" in line
    assert "shirt" not in line


def test_the_umbrella_goes_and_the_scarf_and_the_boots_stay(crew):  # noqa: F811
    wish(crew, look={"boots": "red", "accessories": {"scarf": True, "umbrella": True}})
    undo(crew, "umbrella")
    look = crew.look(crew.helga)
    assert (look.boots, look.accessories) == ("red", ["scarf"])


def test_the_curls_of_a_surprise_go_and_the_later_straw_hat_stays(crew):  # noqa: F811
    wish(crew, look={"hat_kind": "cap", "shirt": "purple", "hair_style": "curls", "boots": "teal"})
    wish(crew, look={"trousers": "red"})
    wish(crew, look={"hat_kind": "straw"})
    undo(crew, "the curls")
    look = crew.look(crew.helga)
    assert (look.hat_kind, look.shirt, look.boots, look.trousers) == ("straw", "purple", "teal", "red")
    assert look.hair_style in {None, "short"}


def test_the_last_one_and_the_whole_look_still_go_whole(crew):  # noqa: F811
    was = worn(crew)
    for words in ("last", "the outfit"):
        wish(crew, look={"shirt": "blue", "accessories": {"glasses": True}})
        undo(crew, words)
        assert worn(crew) == was


def test_a_part_taken_back_can_come_back_and_is_no_older_change(crew):  # noqa: F811
    wish(crew, role="Be funnier.")
    wish(crew, look={"shirt": "blue", "accessories": {"glasses": True}})
    undo(crew, "glasses")
    [part, *_] = crew.helga.changes()
    assert part.turn_id is not None
    with pytest.raises(HeinzelError, match="an undo already"):  # “undo” right after it takes nothing older unasked
        undo(crew, "last", "undo")
    crew.helga.undo(part)
    assert worn(crew)["accessories"] == ["glasses"]


def test_the_part_of_another_heinzel(crew):  # noqa: F811
    wish(crew, name="Anton", look={"shirt": "blue", "accessories": {"glasses": True}})
    says(crew, "Undo Anton's glasses")("heinzel_change", name="Anton", undo="glasses")
    look = crew.look(crew.of(crew.anton))
    assert (look.shirt, look.accessories) == ("blue", [])


# What is meant --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "part"),
    [("blaues Hemd", "shirt"), ("Brille", "accessories"), ("die Locken", "hair_style"), ("rote Stiefel", "boots")],
)
def test_german_words_name_a_change_too(crew, words, part):  # noqa: F811
    was = worn(crew)
    for look in ({"accessories": {"glasses": True}}, {"shirt": "blue"}, {"boots": "red"}, {"hair_style": "curls"}):
        wish(crew, look=look)
    now = worn(crew)
    undo(crew, words, f"Nimm {words} zurück.")
    assert worn(crew) == {**{name: value for name, value in now.items() if name != part}, **_only(was, part)}


def _only(look: dict[str, object], part: str) -> dict[str, object]:
    return {name: value for name, value in look.items() if name == part}


def test_the_blue_shirt_is_the_change_that_brought_it_and_the_later_one_is_asked_about(crew):  # noqa: F811
    was = crew.look(crew.helga).shirt
    wish(crew, look={"shirt": "blue"})
    wish(crew, look={"shirt": "purple"})
    with pytest.raises(HeinzelError, match="later changes of the same thing would go too: A purple shirt"):
        undo(crew, "the blue shirt")
    assert crew.look(crew.helga).shirt == "purple"
    says(crew, "yes")("heinzel_change", undo="last")
    assert crew.look(crew.helga).shirt == was


def test_a_part_that_was_asked_about_goes_alone_after_the_yes(crew):  # noqa: F811
    was = crew.look(crew.helga).shirt
    wish(crew, look={"shirt": "blue", "accessories": {"scarf": True}})
    wish(crew, look={"shirt": "purple"})
    with pytest.raises(HeinzelError, match="would go too"):
        undo(crew, "the blue shirt")
    says(crew, "yes")("heinzel_change", undo="last")
    look = crew.look(crew.helga)
    assert (look.shirt, look.accessories) == (was, ["scarf"])


@pytest.mark.parametrize("words", ["the time", "time", "08:30", "die Uhrzeit", "half past... 8:30 Uhr"])
def test_the_time_of_a_job_goes_and_the_job_stays(crew, words):  # noqa: F811
    wakes_at_seven(crew)
    wish(crew, "At half past eight instead", job="Water", at=["08:30"])
    undo(crew, words)
    assert water(crew).when.times == ["07:00"]


def test_today_is_the_place_and_no_word_of_the_task(crew):  # noqa: F811
    wakes_at_seven(crew)
    wish(crew, "On Today", job="Water", today=True)
    undo(crew, "today")
    assert (water(crew) is not None, water(crew).today) == (True, False)


@pytest.mark.parametrize("words", ["the time", "today", "every time", "07:00"])
def test_what_a_new_job_says_names_not_the_job(crew, words):  # noqa: F811
    wakes_at_seven(crew)
    with pytest.raises(HeinzelError, match="hz can't tell which"):
        undo(crew, words)
    assert water(crew) is not None


def test_a_new_job_is_named_by_its_title_and_what_came_later_is_asked_about(crew):  # noqa: F811
    wakes_at_seven(crew)
    wish(crew, "At nine", job="Water", at=["09:00"])
    with pytest.raises(HeinzelError, match="would go too"):
        undo(crew, "the job Water")
    says(crew, "yes, all of it")("heinzel_change", undo="last")
    assert water(crew) is None


def test_the_time_that_is_named_is_the_one_that_goes(crew):  # noqa: F811
    wakes_at_seven(crew)
    wish(crew, "At 08:30", job="Water", at=["08:30"])
    wish(crew, "At 09:15", job="Water", at=["09:15"])
    with pytest.raises(HeinzelError, match=r"would go too: .*09:15"):
        undo(crew, "08:30")
    assert water(crew).when.times == ["09:15"]
    says(crew, "yes")("heinzel_change", undo="last")
    assert water(crew).when.times == ["07:00"]


@pytest.mark.parametrize(
    ("said", "words", "field"),
    [
        ({"days": ["mon"]}, "Mondays", "when"),
        ({"days": ["mon"]}, "the days", "when"),
        ({"tell": "never"}, "the notifications", "tell"),
        ({"thinking": "thorough"}, "thinking", "thinking"),
        ({"title": "Garden round"}, "the name", "title"),
        ({"title": "Garden round"}, "Garden round", "title"),
        ({"task": "Say what to water, in rhymes."}, "the rhymes", "task"),
        ({"skill": "prune-roses"}, "the skill", "skill"),
    ],
)
def test_each_part_of_a_job_has_a_name_that_a_later_change_does_not_hide(crew, said, words, field):  # noqa: F811
    wakes_at_seven(crew)
    was = getattr(water(crew), field)
    wish(crew, "This too", job="Water", **said)
    title = said.get("title", "Water")
    wish(crew, "On Today", job=title, today=True)
    undo(crew, words)
    assert (getattr(water(crew), field), water(crew).today) == (was, True)


def test_a_name_and_a_text_that_came_later_are_asked_about(crew):  # noqa: F811
    wish(crew, role="Always terse.")
    wish(crew, role="Always terse. Knows bees.")
    with pytest.raises(HeinzelError, match=r"would go too: There for: Always terse\. Knows bees"):
        undo(crew, "terse")
    assert crew.helga("jobs").role == "Always terse. Knows bees."
    wish(crew, new_name="Rosa")
    wish(crew, new_name="Ruth")
    with pytest.raises(HeinzelError, match="would go too: Its name is Ruth"):
        undo(crew, "Rosa")
    assert "Ruth" in crew.everybody()


def test_after_an_undo_a_time_is_name_enough(crew):  # noqa: F811
    wakes_at_seven(crew)
    wish(crew, "At nine", job="Water", at=["09:00"])
    wish(crew, look={"hat": "teal"})
    undo(crew, "last", "undo")
    undo(crew, "09:00", "Undo 9:00 too")
    assert water(crew).when.times == ["07:00"]


def test_words_with_other_endings_and_times_said_otherwise_are_the_same():
    assert spoken("Mondays at 7 pm") == {"mon", "at", "19:00"}
    assert spoken("montags um 19 Uhr") == {"mon", "um", "19:00"}
    assert spoken("50 cents, 08.30 and 12 am") == {"50", "cents", "08:30", "and", "00:00"}
    assert same("9", "09:00")
    assert not same("9", "19:00")
    assert same("rote", "rot")
    assert not same("cap", "capital")


# What has no Undo in words --------------------------------------------------------------------------------------------


def did(crew: Crew, tool: str, status: str = "completed", **more) -> None:  # noqa: F811
    """One finished step of an answer of its own, as the turn writes it down."""
    says(crew, f"Now {tool}")
    turn = f"turn-of-{crew.turn}"
    with (
        crew.helga.user.local("cli"),
        crew.helga.crud.repository.control_writer(crew.helga.session) as writer,
    ):
        writer.append(
            "interactive.tool", key=f"{turn}-1-{status}", turn=turn, data={"tool": tool, "status": status, **more}
        )


BESIDE = {
    "tag:follow": "who follows a topic",
    "note:write": "a note was written",
    "note:delete": "a note was deleted",
    "tag:join": "two tags",
    "todo": "your checklist",
    "skill:write": "a skill was written",
    "skill:retire": "a skill was put away",
    "mood:set": "how you are",
    "message:send": "wrote to another",
}


@pytest.mark.parametrize("tool", BESIDE)
def test_undo_that_reaches_not_past_what_has_no_undo_in_words(crew, tool):  # noqa: F811
    wish(crew, role="Looks after the garden.")
    did(crew, tool, about="n-1")
    with pytest.raises(HeinzelError, match=f"done here last is that .*{BESIDE[tool]}") as told:
        undo(crew, "last", "undo that")
    assert "Looks after the garden" in str(told.value)
    assert crew.helga("jobs").role == "Looks after the garden."
    says(crew, "yes, that one")("heinzel_change", undo="last")
    assert crew.helga("jobs").role == "Writes a brief."


def test_the_same_for_the_limit_which_says_what_it_was(crew):  # noqa: F811
    wish(crew, role="Looks after the garden.")
    says(crew, "50 cents a day at most")("day_limit", usd=0.5)
    with pytest.raises(HeinzelError, match=re.escape("day_limit with usd 1 ")) as told:
        undo(crew, "last", "undo that")
    assert "$0.50 a day" in str(told.value)
    with pytest.raises(HeinzelError, match="day_limit with usd 1 "):
        undo(crew, "the limit")
    assert crew.helga("jobs").role == "Looks after the garden."


def test_with_nothing_older_it_says_what_it_was(crew):  # noqa: F811
    did(crew, "tag:follow")
    with pytest.raises(HeinzelError, match="tag_follow puts that right"):
        undo(crew, "last", "undo that")


@pytest.mark.parametrize(
    ("tool", "status", "more"),
    [
        ("todo:read", "completed", {}),
        ("note:write", "completed", {}),
        ("note:read", "completed", {}),
        ("skill:write", "completed", {"proposed": True}),
        ("tag:follow", "denied", {}),
    ],
)
def test_what_changed_nothing_holds_no_undo_back(crew, tool, status, more):  # noqa: F811
    wish(crew, role="Looks after the garden.")
    did(crew, tool, status, **more)
    undo(crew, "last", "undo that")
    assert crew.helga("jobs").role == "Writes a brief."


def test_a_wish_that_names_the_older_change_goes_at_once(crew):  # noqa: F811
    wish(crew, look={"shirt": "blue"})
    did(crew, "tag:follow")
    undo(crew, "the shirt")
    assert crew.look(crew.helga).shirt != "blue"


def test_undo_of_an_answer_says_what_of_it_stays(crew):  # noqa: F811
    tools = says(crew, "Wear teal, and 50 cents a day at most")
    turn = interactive_turn(crew)
    with crew.helga.user.local("cli"), crew.helga.crud.repository.control_writer(crew.helga.session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={})
    tools("day_limit", usd=0.5)
    tools("heinzel_change", look={"hat": "teal"})
    back = says(crew, "undo that")
    assert "Not taken back, so say it: what your jobs may use" in back("heinzel_change", undo="last")


def interactive_turn(crew: Crew) -> str:  # noqa: F811
    from heinzel.modules.heinzel._turn_activity import interactive_turn_id

    return interactive_turn_id(f"said-{crew.turn}")


def test_a_question_about_another_heinzel_lists_each_change_once(crew):  # noqa: F811
    wish(crew, name="Anton", look={"hat": "teal"})
    with pytest.raises(HeinzelError, match="hz can't tell which") as told:
        says(crew, "Undo Anton's skirt")("heinzel_change", name="Anton", undo="skirt")
    assert str(told.value).count("change-") == 1


def test_a_pressed_card_and_a_part_of_its_schedule_are_named_too(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"}, role="Be short.")
    press(crew)
    says(crew, "Say hello at eight.")("wake_me", **HELLO)
    undo(crew, "hello")
    assert crew.look(crew.of(crew.anton)).hat == "teal"
