"""Another name, look or job after a stranger's words is a card, and Undo in words (ADR 0220). All of it is made up."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _crew
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._look_words import BY_AGE, Dress
from heinzel.modules.heinzel._mood_journal import _answers
from heinzel.modules.heinzel._outside_runs import pressed
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.heinzel_change_test import Person, helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import NIGHT, WATER, Crew, crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
HELLO = {"do": "add", "what": "says hello", "prompt": "Say hello.", "at": ["08:00"], "tell": "every-time"}
LIFT = {"title": "Lift", "task": "Every Sunday at 18:00, ask Mira whether she needs a lift."}


def press(crew: Crew, *, yes: bool = True):  # noqa: F811
    [ask] = crew.helga("jobs").asks
    crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=yes)
    return ask


# On a card ------------------------------------------------------------------------------------------------------------


def test_a_teal_hat_that_its_person_did_not_ask_for_is_a_card_and_one_press_puts_it_on(crew):  # noqa: F811
    before = crew.look(crew.helga)
    said = crew.tools("", stranger=True)("heinzel_change", look={"hat": "teal"})
    assert "stands on a card" in said
    assert "Helga would look different: a teal hat" in said
    assert crew.look(crew.helga) == before
    ask = press(crew)
    assert (ask.other.itself.look.hat, ask.after_reading) == ("teal", True)
    assert crew.look(crew.helga) == before.model_copy(update={"hat": "teal"})
    assert crew.helga("jobs").asks == []
    [change] = crew.helga.changes()
    assert (change.by, change.asked, change.after_reading) == ("person", True, True)


def test_what_it_wears_already_is_no_card(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat": "teal"})
    for more in ({}, {"stranger": True}):
        with pytest.raises(HeinzelError, match="It is so already"):
            crew.tools(**more)("heinzel_change", look={"hat": "teal"})
    assert crew.helga("jobs").asks == []
    assert len(crew.helga.changes()) == 1


def test_the_usual_hat_is_red_already_so_a_red_one_is_no_card(crew):  # noqa: F811
    """A card asked for a red hat where the person saw a red one: nobody had chosen that one."""
    assert crew.look(crew.of(crew.anton)).hat is None
    for more in ({}, {"stranger": True}):
        with pytest.raises(HeinzelError, match="It is so already"):
            crew.tools(**more)("heinzel_change", name="Anton", look={"hat": "red"})
    assert crew.helga("jobs").asks == []
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "red", "shirt": "blue"})
    press(crew)
    now = crew.look(crew.of(crew.anton))
    assert (now.hat, now.shirt) == (None, "blue")
    crew.tools()("heinzel_change", name="Anton", look={"hat": "teal"})
    crew.tools()("heinzel_change", name="Anton", look={"hat": "red"})
    assert crew.look(crew.of(crew.anton)).hat == "red"


@pytest.mark.parametrize(
    "look",
    [{"hat_kind": "pointed"}, {"hair_style": "short"}, {"pattern": "plain"}, {"beard": "short"}, {"shirt": "green"}],
)
def test_every_usual_part_is_there_already_so_it_is_no_card(crew, look):  # noqa: F811
    """The card showed the same picture twice: a part that nobody chose is drawn in its usual way."""
    assert crew.look(crew.of(crew.anton)).beard is None
    for more in ({}, {"stranger": True}):
        with pytest.raises(HeinzelError, match="It is so already"):
            crew.tools(**more)("heinzel_change", name="Anton", look=look)
    assert crew.helga("jobs").asks == []


@pytest.mark.parametrize(
    ("today", "wish", "says"),
    [
        ({"age": "old"}, {"hair": "white"}, "It is so already"),
        ({"age": "baby"}, {"hair": "blond"}, "It is so already"),
        ({"age": "baby"}, {"beard": "long"}, "A baby has no beard"),
        ({"age": "baby"}, {"hat_kind": "straw"}, "A baby has no beard and no hat"),
        ({"age": "baby"}, {"hat": "teal"}, "A baby has no beard and no hat"),
    ],
)
def test_what_nobody_could_see_is_no_card_and_is_said(crew, today, wish, says):  # noqa: F811
    """Each of these was drawn the same before and after, and still asked for a yes."""
    crew.tools()("heinzel_change", name="Anton", look=today)
    before = crew.look(crew.of(crew.anton))
    for more in ({}, {"stranger": True}):
        with pytest.raises(HeinzelError, match=says):
            crew.tools(**more)("heinzel_change", name="Anton", look=wish)
    assert crew.helga("jobs").asks == []
    assert crew.look(crew.of(crew.anton)) == before


def test_the_hair_of_each_age_is_the_one_that_is_drawn():
    drawing = (Path(__file__).parents[3] / "web/src/components/heinzel.ts").read_text(encoding="utf-8")
    line = r'^  (\w+): \{(?: tip: [^,]+,)? hair: "(#\w+)", brow: "(#\w+)", light: "(#\w+)"'
    drawn = [(name, colours) for name, *colours in re.findall(line, drawing, re.MULTILINE)]
    ages = {name: colours for name, colours in drawn if name in {"baby", "young", "grown", "old"}}
    assert len(ages) == 4
    same = {age: name for age, its in ages.items() for name, colours in drawn if name not in ages and colours == its}
    assert same == {"baby": "blond", "old": "white"}
    assert same.items() <= {age: hair for age, (hair, _) in BY_AGE.items()}.items()


def test_the_part_that_can_be_seen_is_done_and_the_other_one_is_said(crew):  # noqa: F811
    said = crew.tools()("heinzel_change", name="Anton", look={"age": "baby", "beard": "long"})
    assert "A baby has no beard" in said
    assert (crew.look(crew.of(crew.anton)).age, crew.look(crew.of(crew.anton)).beard) == ("baby", None)
    said = crew.tools(stranger=True)("heinzel_change", name="Anton", look={"shirt": "blue", "hat": "teal"})
    assert "stands on a card" in said
    assert "A baby has no beard and no hat" in said
    press(crew)
    now = crew.look(crew.of(crew.anton))
    assert (now.shirt, now.hat) == ("blue", None)
    crew.tools()("heinzel_change", look={"hat_kind": "none"})
    crew.tools()("heinzel_change", look={"hat": "teal"}, role="Be funny.")  # who names its colour wants a hat on
    assert (crew.look(crew.helga).hat_kind, crew.look(crew.helga).hat) == (None, "teal")
    assert crew.helga("jobs").role == "Be funny."


def test_a_hat_that_comes_with_its_colour_is_put_on(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat_kind": "none"})
    crew.tools()("heinzel_change", look={"hat_kind": "straw", "hat": "teal"})
    assert (crew.look(crew.helga).hat_kind, crew.look(crew.helga).hat) == ("straw", "teal")


def test_a_beard_is_measured_by_the_age_that_is_wished_with_it(crew):  # noqa: F811
    """An old one has a long beard where nobody chose: a short one is something else, though a grown one has it."""
    crew.tools()("heinzel_change", name="Anton", look={"age": "old", "beard": "short"})
    now = crew.look(crew.of(crew.anton))
    assert (now.age, now.beard) == ("old", "short")


def test_the_same_things_in_another_order_are_no_card(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"accessories": ["scarf", "glasses"]})
    with pytest.raises(HeinzelError, match="It is so already"):
        crew.tools(stranger=True)("heinzel_change", look={"accessories": ["glasses", "scarf"]})
    assert crew.helga("jobs").asks == []


def test_where_a_theme_draws_the_hat_a_red_one_is_new(crew, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_crew, "dress_of", lambda _: Dress({"hat": "#1A2F6B"}))
    assert "a dark blue pointed hat" in crew.everybody()["Anton"]["looks"]
    tools = crew.tools()
    tools("heinzel_change", name="Anton", look={"hat": "red"})
    assert crew.look(crew.of(crew.anton)).hat == "red"
    assert "Anton looks different now: a red hat." in tools.answers()


def test_a_look_that_is_so_already_does_not_hold_back_the_rest_of_the_wish(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat": "teal"})
    assert "is so already" in crew.tools()("heinzel_change", look={"hat": "teal"}, role="Be funny.")
    assert crew.helga("jobs").role == "Be funny."


def test_a_second_wish_joins_the_card_that_waits(crew):  # noqa: F811
    crew.tools("")("heinzel_change", look={"hat": "teal"})
    crew.tools(stranger=True)("heinzel_change", look={"shirt": "blue"}, new_name="Hella")
    press(crew)
    now = crew.look(crew.helga)
    assert (now.hat, now.shirt) == ("teal", "blue")
    assert "Hella" in crew.everybody()


@pytest.mark.parametrize(
    ("today", "first", "then", "put_on"),
    [
        ({"age": "baby"}, {"age": "grown"}, {"hat_kind": "straw"}, {"age": "grown", "hat_kind": "straw"}),
        ({"age": "baby"}, {"age": "grown"}, {"beard": "long"}, {"age": "grown", "beard": "long"}),
        ({"hat_kind": "none"}, {"hat_kind": "straw"}, {"hat": "teal"}, {"hat_kind": "straw", "hat": "teal"}),
        ({"age": "old"}, {"age": "grown"}, {"hair": "white"}, {"age": "grown", "hair": "white"}),
        ({}, {"age": "old"}, {"beard": "short"}, {"age": "old", "beard": "short"}),
        ({}, {"shirt": "blue", "hat": "teal"}, {"hat": "red"}, {"shirt": "blue"}),
    ],
)
def test_a_second_wish_is_measured_with_the_card_that_waits(crew, today, first, then, put_on):  # noqa: F811
    """A straw hat for a baby that the card makes grown was dropped, and hz still said it stands on the card."""
    if today:  # he is grown without anybody choosing it
        crew.tools()("heinzel_change", name="Anton", look=today)
    before = crew.look(crew.of(crew.anton))
    tools = crew.tools(stranger=True)
    tools("heinzel_change", name="Anton", look=first)
    said = tools("heinzel_change", name="Anton", look=then)
    assert "stands on a card" in said
    assert "A baby has no" not in said
    press(crew)
    assert crew.look(crew.of(crew.anton)) == before.model_copy(update=put_on)


@pytest.mark.parametrize(
    ("first", "then"),
    [
        ({"hat_kind": "straw"}, {"hat_kind": "pointed"}),
        ({"hat": "teal"}, {"hat": "red"}),
        ({"shirt": "blue"}, {"shirt": "green"}),
        ({"age": "old"}, {"age": "grown"}),
    ],
)
def test_a_second_wish_that_ends_where_it_is_today_takes_the_card_away(crew, first, then):  # noqa: F811
    """The card went on asking for the straw hat after the person wanted the pointed one again."""
    anton = crew.of(crew.anton)
    before = crew.look(anton)
    tools = crew.tools(stranger=True)
    tools("heinzel_change", name="Anton", look=first)
    [old] = crew.helga("jobs").asks
    said = tools("heinzel_change", name="Anton", look=then)
    assert "the card that waited is gone" in said
    assert "stands on a card" not in said
    assert crew.helga("jobs").asks == []
    with pytest.raises(HeinzelError, match="not open any more"):
        crew.helga("answer-ask", ask_id=old.ask_id, digest=old.digest, yes=True)
    assert crew.look(anton) == before
    with crew.helga.user.local("cli"):
        events = crew.helga.crud.repository.control_read(crew.helga.session).events
    assert [each for each in _answers(events) if each.kind == "turned-down"] == []  # nobody said no to it
    assert pressed(events, [old.ask_id]) == {}
    tools("heinzel_change", name="Anton", look=first)
    assert len(crew.helga("jobs").asks) == 1


def test_what_else_stands_on_the_card_stays_when_the_look_is_taken_back(crew):  # noqa: F811
    tools = crew.tools(stranger=True)
    tools("heinzel_change", name="Anton", look={"hat": "teal"}, new_name="Tick")
    said = tools("heinzel_change", name="Anton", look={"hat": "red"})
    assert "stands on a card" in said
    before = crew.look(crew.of(crew.anton))
    ask = press(crew)
    assert (ask.other.itself.name, ask.other.itself.look) == ("Tick", None)
    assert crew.look(crew.of(crew.anton)) == before


def test_a_wish_that_takes_the_card_away_does_not_hold_back_a_new_job(crew):  # noqa: F811
    tools = crew.tools("", stranger=True)  # with a word of its person the look would be on at once
    tools("heinzel_change", look={"hat_kind": "straw"})
    said = tools("heinzel_change", look={"hat_kind": "pointed"}, job_is="new", at=["18:00"], **LIFT)
    assert "stands on a card" in said
    assert "the card that waited is gone" in said
    [ask] = crew.helga("jobs").asks
    assert ask.other.job_is == "new"


def test_what_the_person_changed_meanwhile_stays_and_makes_the_card_another_one(crew):  # noqa: F811
    crew.tools("")("heinzel_change", look={"hat": "teal"})
    [old] = crew.helga("jobs").asks
    crew.tools()("heinzel_change", look={"shirt": "green"})
    assert [each.digest for each in crew.helga("jobs").asks] == [old.digest]
    crew.tools()("heinzel_change", look={"hat": "blue"})
    with pytest.raises(HeinzelError, match="not the text you saw"):
        crew.helga("answer-ask", ask_id=old.ask_id, digest=old.digest, yes=True)
    press(crew)
    now = crew.look(crew.helga)
    assert (now.hat, now.shirt) == ("teal", "green")


def test_the_same_for_another_heinzel(crew):  # noqa: F811
    tools = crew.tools(stranger=True)
    tools("heinzel_change", name="Anton", look={"hat": "teal"}, new_name="Tick", role="Be short.")
    press(crew)
    assert crew.look(crew.of(crew.anton)).hat == "teal"
    assert "Tick" in crew.everybody()
    assert crew.of(crew.anton)("jobs").role == "Be short."


def test_a_name_that_somebody_took_meanwhile_can_only_be_said_no_to(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_change", new_name="Pia")
    crew.tools()("heinzel_make", heinzels=[WATER])
    [ask] = crew.helga("jobs").asks
    assert "Somebody else is called Pia" in ask.problem
    with pytest.raises(HeinzelError):
        crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    assert "Helga" in crew.everybody()


@pytest.mark.parametrize("name", ["", "Anton"])
def test_a_job_comes_and_goes_from_a_card(crew, name):  # noqa: F811
    person = crew.of(crew.anton) if name else crew.helga
    [first] = [job.job.title for job in person("jobs").jobs]
    tools = crew.tools(stranger=True)
    said = tools("heinzel_change", name=name, job_is="new", title="The house", task="Look at it.", at=["08:00"])
    assert "would have one more job: every day at 08:00" in said
    assert len(person("jobs").jobs) == 1
    press(crew)
    assert {job.job.title for job in person("jobs").jobs} == {first, "The house"}
    assert "one job less" in tools("heinzel_change", name=name, job_is="gone", job=first)
    press(crew)
    assert [job.job.title for job in person("jobs").jobs] == ["The house"]


def test_a_look_and_a_pause_of_the_same_one_stand_beside_each_other(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"}, state="pause")
    assert len(crew.helga("jobs").asks) == 2
    crew.tools(stranger=True)("heinzel_change", name="Anton", state="retire")
    [ends] = crew.helga("jobs").asks
    assert ends.other.state == "retire"


# Undo in words --------------------------------------------------------------------------------------------------------


def test_undo_alone_takes_back_the_last_change_and_the_one_before_after_a_yes(crew):  # noqa: F811
    tools = crew.tools()
    tools("heinzel_change", role="Be funnier.")
    crew.tools()("heinzel_change", look={"hat": "teal"})
    back = crew.tools("undo")
    back("heinzel_change", undo="last")
    assert crew.look(crew.helga).hat == "ochre"
    assert crew.helga("jobs").role == "Be funnier."
    assert "Helga looks as before again: an ochre hat." in back.answers()
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    assert crew.helga("jobs").role == "Be funnier."
    says(crew, "yes")("heinzel_change", undo="last")
    assert crew.helga("jobs").role == "Writes a brief."
    with pytest.raises(HeinzelError, match="Nothing was changed here"):
        crew.tools("undo")("heinzel_change", undo="last")
    assert [each.turn_id for each in crew.helga.changes()[:2]] == [
        interactive_turn_id(f"said-{crew.turn - 1}"),
        f"turn-{crew.turn - 3}",
    ]


def test_undo_alone_takes_back_all_that_the_last_answer_did(crew):  # noqa: F811
    crew.tools()("heinzel_change", role="Be funnier.")
    tools = crew.tools("Two more, and a teal hat for you and Anton.")
    tools("heinzel_make", heinzels=[WATER, NIGHT])
    tools("heinzel_change", look={"hat": "teal"})
    tools("heinzel_change", name="Anton", look={"hat": "teal"})
    crew.tools("undo")("heinzel_change", undo="last")
    assert set(crew.everybody()) == {"Helga", "Anton", "Pip"}
    assert (crew.look(crew.helga).hat, crew.look(crew.of(crew.anton)).hat) == ("ochre", None)
    assert crew.helga("jobs").role == "Be funnier."


def test_undo_alone_takes_back_all_of_a_pressed_card(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"}, role="Be short.")
    press(crew)
    crew.tools("undo")("heinzel_change", undo="last")
    assert crew.look(crew.of(crew.anton)).hat is None
    assert crew.of(crew.anton)("jobs").role != "Be short."


def test_undo_with_a_word_finds_the_change_that_brought_it(crew):  # noqa: F811
    crew.tools()("heinzel_change", role="Be warm.")
    crew.tools()("heinzel_change", role="Be warm. Be funnier.")
    crew.tools()("heinzel_change", look={"hat": "teal"})
    crew.tools("undo funnier")("heinzel_change", undo="funny")
    assert crew.helga("jobs").role == "Be warm."
    assert crew.look(crew.helga).hat == "teal"


def test_a_word_that_names_nothing_gets_the_latest_ones_told(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat": "teal"})
    with pytest.raises(HeinzelError, match=r"The latest are: change-\d+ \(Helga: ") as told:
        crew.tools("undo the shoes")("heinzel_change", undo="shoes")
    change = str(told.value).split("The latest are: ")[1].split()[0]
    crew.tools("undo the shoes")("heinzel_change", undo=change)
    assert crew.look(crew.helga).hat == "ochre"


def test_after_a_mail_no_undo_is_said_in_words(crew):  # noqa: F811
    """A page may say "undo until nothing is left", so then only the button takes something back."""
    crew.tools()("heinzel_change", role="Be funnier.")
    crew.tools("a teal hat", stranger=True)("heinzel_change", look={"hat": "teal"})
    for message in ("undo", "undo funnier", "What does the mail say?", ""):
        back = crew.tools(message, stranger=True)
        if message:
            assert "Nothing is undone yet" in back("heinzel_change", undo="last")
        for _ in range(2):
            with pytest.raises(HeinzelError, match="Undo button"):
                back("heinzel_change", undo="last")
    assert crew.helga("jobs").role == "Be funnier."
    assert crew.look(crew.helga).hat == "teal"


def test_one_message_takes_back_one_thing(crew):  # noqa: F811
    crew.tools()("heinzel_change", role="Be warm.")
    crew.tools()("heinzel_change", role="Be warm. Be funnier.")
    crew.tools()("heinzel_change", look={"hat": "teal"})
    back = crew.tools("undo")
    with pytest.raises(HeinzelError, match="hz can't tell which"):
        back("heinzel_change", undo="shoes")  # a call that took nothing back does not count
    back("heinzel_change", undo="last")
    for words in ("last", "funnier"):
        with pytest.raises(HeinzelError, match="taken back already"):
            back("heinzel_change", undo=words)
    assert crew.look(crew.helga).hat == "ochre"
    assert crew.helga("jobs").role == "Be warm. Be funnier."
    crew.tools("undo funnier too")("heinzel_change", undo="funnier")
    assert crew.helga("jobs").role == "Be warm."


def says(crew: Crew, text: str, **more):  # noqa: F811
    """The tools of the turn that answers this message, which stands in the journal like any of the person's."""
    request = MessageRequest(request_id=f"said-{crew.turn + 1}", text=text)
    with crew.helga.user.local("web-session"):
        crew.helga.crud.accept(crew.helga.session, request)
    return crew.tools(text, turn=interactive_turn_id(request.request_id), **more)


def _wakes(crew: Crew) -> list[str]:  # noqa: F811
    with crew.helga.user.local("cli"):
        return [each.line for each in own_times(crew.helga.crud, crew.helga.session).entries if not each.standing]


def test_undo_of_a_part_of_its_schedule_says_what_went_and_reaches_nothing_older(crew):  # noqa: F811
    """It was taken back, but the model heard "It is so already", tried again, and the change before that went too."""
    crew.tools()("heinzel_change", role="Be funnier.")
    crew.tools("Say hello at eight.")("wake_me", **HELLO)
    assert _wakes(crew) == ["Says hello, every day at 08:00"]
    back = crew.tools("undo that")
    assert "Undone: “says hello” is gone." in back("heinzel_change", undo="last")
    assert _wakes(crew) == []
    assert back.answers("Done.").count("Undone: “says hello” is gone.") == 1
    for words in ("last", "funnier"):
        with pytest.raises(HeinzelError, match="taken back already"):
            back("heinzel_change", undo=words)
    assert crew.helga("jobs").role == "Be funnier."


def test_undo_says_whether_a_part_of_its_schedule_went_or_is_there_again(crew):  # noqa: F811
    """A real AI dropped it with wake_me for the first "undo that", so the second one brought it back, unsaid."""
    crew.tools("Say hello at eight.")("wake_me", **HELLO)
    with crew.helga.user.local("cli"):
        [entry] = [one for one in own_times(crew.helga.crud, crew.helga.session).entries if not one.standing]
    crew.tools("At nine.")("wake_me", do="change", entry=entry.entry_id, at=["09:00"])
    assert "Undone: “says hello” comes every day at 08:00 now." in crew.tools("undo")("heinzel_change", undo="last")
    crew.tools("undo that")("wake_me", do="drop", entry=entry.entry_id)
    assert "Undone: “says hello” is there again." in crew.tools("undo that")("heinzel_change", undo="last")
    assert _wakes(crew) == ["Says hello, every day at 08:00"]


def _twice(crew: Crew) -> None:  # noqa: F811
    """One answer changed two things, the next one its schedule; that is taken back again."""
    tools = says(crew, "Be funnier, and wear teal.")
    tools("heinzel_change", role="Be funnier.")
    tools("heinzel_change", look={"hat": "teal"})
    says(crew, "Say hello at eight.")("wake_me", **HELLO)
    says(crew, "undo that")("heinzel_change", undo="last")
    assert _wakes(crew) == []


def _older(crew: Crew) -> tuple[str, str | None]:  # noqa: F811
    return crew.helga("jobs").role, crew.look(crew.helga).hat


@pytest.mark.parametrize(
    "message",
    [
        *("undo", "undo it", "Undo that once more!", "mach das nochmal rückgängig", "Thanks!", "ok, undo that"),
        *("Yes, I said undo that!", "Ja, mach das rückgängig", "Undo that before I forget", "undo now"),
    ],
)
def test_a_second_undo_names_what_is_older_and_waits_for_an_answer(crew, message):  # noqa: F811
    _twice(crew)
    again = says(crew, message)
    with pytest.raises(HeinzelError, match=r"Done before it was: Helga: .*; Helga: ") as told:
        again("heinzel_change", undo="last")
    assert "Be funnier" in str(told.value)
    ids = [each.change_id for each in crew.helga.changes()]
    for words in ("last", "funnier", *ids):  # the model can't answer for its person
        with pytest.raises(HeinzelError, match="Nothing was taken back now"):
            again("heinzel_change", undo=words)
    assert _older(crew) == ("Be funnier.", "teal")


@pytest.mark.parametrize("answer", ["Yes, both", "please", "undo it", "mach das", "do it", "oui", "undo that"])
def test_the_next_message_is_the_answer_whatever_its_words(crew, answer):  # noqa: F811
    _twice(crew)
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    says(crew, answer)("heinzel_change", undo="last")
    assert _older(crew) == ("Writes a brief.", "ochre")


def test_an_answer_can_take_a_part_of_what_was_asked(crew):  # noqa: F811
    _twice(crew)
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    says(crew, "Only what you are there for")("heinzel_change", undo="funnier")
    assert _older(crew) == ("Writes a brief.", "teal")


def test_what_was_sent_before_the_question_or_after_another_message_is_no_answer(crew):  # noqa: F811
    _twice(crew)
    first, second = says(crew, "undo"), says(crew, "undo!")  # tapped twice: both wait before the first is answered
    for each in (first, second):
        with pytest.raises(HeinzelError, match="Nothing was taken back now"):
            each("heinzel_change", undo="last")
    says(crew, "What is the time?")
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    assert _older(crew) == ("Be funnier.", "teal")


def test_an_answer_that_names_another_heinzel_takes_nothing_of_the_one_asked_about(crew):  # noqa: F811
    """ "No, Anton's": the older change of Helga stays, and Anton's is asked about in its turn."""
    anton = crew.of(crew.anton)
    was = anton("jobs").role
    says(crew, "Anton shorter")("heinzel_change", name="Anton", role="Be short.")
    _twice(crew)
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    with pytest.raises(HeinzelError, match="Anton"):
        says(crew, "No, Anton's")("heinzel_change", name="Anton", undo="last")
    assert (*_older(crew), anton("jobs").role) == ("Be funnier.", "teal", "Be short.")
    with pytest.raises(HeinzelError, match="Helga"):  # nor the other way round
        says(crew, "No, yours")("heinzel_change", name="Helga", undo="last")
    assert anton("jobs").role == "Be short."
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "Anton's then")("heinzel_change", name="Anton", undo="last")
    says(crew, "yes")("heinzel_change", undo="last")
    assert (*_older(crew), anton("jobs").role) == ("Be funnier.", "teal", was)


def test_its_own_name_never_takes_the_newer_change_of_another_heinzel(crew):  # noqa: F811
    """“Undo yours” and “Helga, undo that” may both come with her name: hz names both, and nothing goes yet."""
    says(crew, "Be funnier.")("heinzel_change", role="Be funnier.")
    says(crew, "Anton in teal")("heinzel_change", name="Anton", look={"hat": "teal"})
    anton = crew.of(crew.anton)
    for words in ("last", "teal"):
        with pytest.raises(HeinzelError, match="hz can't tell which") as told:
            says(crew, "undo yours")("heinzel_change", name="Helga", undo=words)
        assert "(Helga: " in str(told.value)
        assert "(Anton: " in str(told.value)
    assert (crew.helga("jobs").role, crew.look(anton).hat) == ("Be funnier.", "teal")
    [own] = [each.change_id for each in crew.helga.changes() if each.undo and "funnier" in each.line]
    says(crew, "undo yours")("heinzel_change", name="Helga", undo=own)
    assert (crew.helga("jobs").role, crew.look(anton).hat) == ("Writes a brief.", "teal")


def test_a_number_that_two_heinzels_have_is_taken_only_with_a_name(crew):  # noqa: F811
    says(crew, "Be funnier.")("heinzel_change", role="Be funnier.")
    [own] = [each.change_id for each in crew.helga.changes() if each.undo]
    anton, number = crew.of(crew.anton), 0
    while own not in [each.change_id for each in anton.changes()]:
        number += 1
        assert number < 20
        says(crew, "Anton again")("heinzel_change", name="Anton", role=f"Be short, {number}.")
    with pytest.raises(HeinzelError, match="hz can't tell which"):
        says(crew, "undo that")("heinzel_change", undo=own)
    assert crew.helga("jobs").role == "Be funnier."


def test_a_yes_reaches_what_was_done_in_the_chat_of_another_heinzel(crew):  # noqa: F811
    anton = crew.of(crew.anton)
    was = anton("jobs").role
    with crew.helga.user.local("cli"):
        JobJournal(crew.helga.crud).set_role(crew.anton, "Be loud.")
    says(crew, "a teal hat")("heinzel_change", look={"hat": "teal"})
    says(crew, "undo")("heinzel_change", undo="last")
    with pytest.raises(HeinzelError, match="Be loud"):
        says(crew, "undo Anton's")("heinzel_change", name="Anton", undo="last")
    says(crew, "yes")("heinzel_change", undo="last")
    assert anton("jobs").role == was


@pytest.mark.parametrize(("message", "words"), [("Helga, undo that", "Helga"), ("undo that for me", "for")])
def test_a_name_or_a_small_word_names_no_change(crew, message, words):  # noqa: F811
    _twice(crew)
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, message)("heinzel_change", undo=words)
    assert _older(crew) == ("Be funnier.", "teal")


def test_a_turn_that_runs_again_may_ask_about_something_else(crew):  # noqa: F811
    _twice(crew)
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        says(crew, "undo")("heinzel_change", undo="last")
    turn = interactive_turn_id(f"said-{crew.turn}")
    crew.helga.undo(next(each for each in crew.helga.changes() if each.parts[0].what == "look" and each.undo))
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        crew.tools("undo", turn=turn)("heinzel_change", undo="last")
    says(crew, "yes")("heinzel_change", undo="last")
    assert _older(crew) == ("Writes a brief.", "ochre")


def test_a_second_undo_does_not_bring_back_whom_the_first_sent_away(crew):  # noqa: F811
    says(crew, "One for water")("heinzel_make", heinzels=[WATER])
    says(crew, "undo")("heinzel_change", undo="last")
    assert "Pia" not in crew.everybody()
    with pytest.raises(HeinzelError, match="Nothing was changed here"):
        says(crew, "undo")("heinzel_change", undo="last")
    assert "Pia" not in crew.everybody()
    says(crew, "Bring Pia back")("heinzel_change", name="Pia", undo="last")
    assert "Pia" in crew.everybody()


def test_the_same_after_one_came_back_from_being_retired(crew):  # noqa: F811
    crew.tools()("heinzel_change", role="Be funnier.")
    crew.tools()("heinzel_change", name="Anton", state="retire")
    crew.tools("undo")("heinzel_change", undo="last")
    assert "Anton" in crew.everybody()
    with pytest.raises(HeinzelError, match="Nothing was taken back now"):
        crew.tools("undo")("heinzel_change", undo="last")
    assert crew.helga("jobs").role == "Be funnier."


def test_what_was_done_after_an_undo_goes_with_the_next_one_at_once(crew):  # noqa: F811
    crew.tools()("heinzel_change", role="Be funnier.")
    crew.tools("undo")("heinzel_change", undo="last")
    crew.tools()("heinzel_change", look={"hat": "teal"})
    crew.tools("undo")("heinzel_change", undo="last")
    assert crew.look(crew.helga).hat == "ochre"


def test_all_that_one_answer_did_goes_also_where_a_part_is_in_its_schedule(crew):  # noqa: F811
    tools = crew.tools("Say hello at eight, and wear teal.")
    tools("heinzel_change", look={"hat": "teal"})
    tools("wake_me", **HELLO)
    back = crew.tools("undo")
    back("heinzel_change", undo="last")
    assert (crew.look(crew.helga).hat, _wakes(crew)) == ("ochre", [])
    assert "Undone: “says hello” is gone." in back.answers()
    assert "Helga looks as before again: an ochre hat." in back.answers()


def test_undo_reaches_what_was_done_with_another_one_here(crew):  # noqa: F811
    crew.tools()("heinzel_change", look={"hat": "teal"})
    crew.tools()("heinzel_change", name="Anton", state="pause")
    crew.tools("undo")("heinzel_change", undo="last")
    assert [job.state for job in crew.of(crew.anton)("jobs").jobs] == ["on"]
    assert crew.look(crew.helga).hat == "teal"
    [last, *_] = crew.helga("changes").elsewhere
    assert (last.turn_id, len(last.changes)) == (f"turn-{crew.turn}", 1)


def test_undo_of_a_pressed_card_about_another_one(crew):  # noqa: F811
    crew.tools(stranger=True)("heinzel_change", name="Anton", look={"hat": "teal"})
    press(crew)
    crew.tools("undo")("heinzel_change", undo="last")
    assert crew.look(crew.of(crew.anton)).hat is None


def test_undo_of_one_that_was_made_or_retired(crew):  # noqa: F811
    crew.tools()("heinzel_make", heinzels=[WATER])
    crew.tools("undo")("heinzel_change", undo="last")
    assert "Pia" not in crew.everybody()
    crew.tools()("heinzel_change", name="Anton", state="retire")
    back = crew.tools("undo")
    back("heinzel_change", name="Anton", undo="last")
    assert "Anton is back." in back.answers()
    assert "Anton" in crew.everybody()


def test_an_undo_that_names_nothing_is_not_about_last_week(crew, monkeypatch):  # noqa: F811
    crew.tools()("heinzel_make", heinzels=[NIGHT])

    class Later(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return datetime.now(tz) + timedelta(days=8)

    monkeypatch.setattr("heinzel.modules.heinzel._crew_tools.datetime", Later)
    with pytest.raises(HeinzelError, match="hz can't tell which"):
        crew.tools("undo")("heinzel_change", undo="last")
    assert "Nele" in crew.everybody()


def test_undo_goes_alone(crew):  # noqa: F811
    with pytest.raises(HeinzelError, match="undo goes alone"):
        crew.tools()("heinzel_change", undo="last", look={"hat": "teal"})


# Times in a task ------------------------------------------------------------------------------------------------------


def test_a_task_says_no_time_and_a_new_time_leaves_no_old_one_behind(crew):  # noqa: F811
    crew.tools()(
        "heinzel_make", heinzels=[{"name": "Fiete", "role": "Asks.", "at": ["18:00"], "days": ["sun"], **LIFT}]
    )
    fiete = crew.named("Fiete")
    assert fiete.job().task == "Ask Mira whether she needs a lift."
    fiete("save-job", job_id=fiete.job().job_id, **LIFT, at=["18:00"], days=["sun"])  # the person's own words stay
    assert fiete.job().task == LIFT["task"]
    crew.tools()("heinzel_change", name="Fiete", at=["18:30"], days=["sun"])
    assert (fiete.job().task, fiete.job().when.times) == ("Ask Mira whether she needs a lift.", ["18:30"])


def test_the_same_from_a_card_and_for_its_own_job(crew):  # noqa: F811
    crew.tools()("heinzel_change", job_is="new", at=["18:00"], days=["sun"], **LIFT)
    crew.tools()("heinzel_change", job="Lift", task=LIFT["task"], at=["18:30"])
    [lift] = [job.job for job in crew.helga("jobs").jobs if job.job.title == "Lift"]
    assert lift.task == "Ask Mira whether she needs a lift."
    crew.tools(stranger=True)("heinzel_change", name="Anton", task="At 9:00, say the time.", at=["09:00"])
    [ask] = crew.helga("jobs").asks
    assert ask.other.job.task == "Say the time."
