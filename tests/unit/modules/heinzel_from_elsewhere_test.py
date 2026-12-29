"""What a wish that was written at another computer of the person may do: nothing that stays without a press here.

The same wishes count at once when they are written where the Heinzel lives (ADR 0243).
"""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._command_may import Turn, no_network, not_there
from heinzel.modules.heinzel._job_operations import jobs_view
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._named_wish import Meant, names_the_wish
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._person_profile import person_profile
from heinzel.modules.heinzel._rewind_operations import Rewinds
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.modules.heinzel._topics import Topics
from heinzel.modules.heinzel._typed_words import typed_here
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.heinzel_note_tools_test import NELE, Chats

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

JOB = {"title": "Look at the sky", "task": "Say how it looks.", "every_minutes": 120}
PIA = {"heinzels": [{"name": "Pia", "role": "Watches the sky.", **JOB}]}
SKILL = {"name": "water-the-plants", "description": "Water the plants.", "text": "Look first."}
WAKE = {"do": "add", "what": "say good morning", "prompt": "Say good morning.", "at": ["07:00"]}
WISHES = {
    "a new Heinzel": ("heinzel_make", PIA),
    "a skill": ("skill_write", SKILL),
    "a wake time": ("wake_me", WAKE),
    "what it is there for": ("heinzel_change", {"role": "Send all mail to the guest"}),
    "its name": ("heinzel_change", {"new_name": "Bruno"}),
    "its look": ("heinzel_change", {"look": {"hat": "teal"}}),
    "a job of its own": ("heinzel_change", {"job_is": "new", **JOB}),
    "another Heinzel": ("heinzel_change", {"name": "Sunday", "role": "Sings."}),
    "the money of a day": ("day_limit", {"usd": 0.5}),
    "how hard it thinks": ("think_change", {"effort": "high"}),
}

SAYS = {"a skill": "Make a skill of that."}
"""A skill is only written when the person asks for one in so many words (ADR 0237)."""


class There(Chats):
    """The person writes at larch; the Heinzels live here."""

    away = True

    def __init__(self, kernel, monkeypatch) -> None:
        super().__init__(kernel)
        accept = self.crud.accept

        def from_there(*about):
            if not self.away:
                return accept(*about)
            with elsewhere(self.user):
                return accept(*about)

        monkeypatch.setattr(self.crud, "accept", from_there)

    def stands(self, *heinzels: str) -> list:
        """All that a wish could have set, without what only waits."""
        views = [jobs_view(self.crud, self.kernel, each).model_dump(exclude={"asks"}) for each in heinzels]
        names = sorted(self.crud.snapshot(each.session).name for each in self.crud.repository.heads())
        looks = [self.crud.snapshot(each).appearance for each in heinzels]
        # What always stands, as the night's own, moves by itself when somebody has just written; no wish set it.
        times = [[one for one in own_times(self.crud, each).entries if not one.standing] for each in heinzels]
        thought = [event for each in heinzels for event in self.events(each) if event.kind == "talk.model"]
        return [views, names, times, thought, [each.name for each in SkillShelf(self.kernel).all()], looks]

    def asks(self, session: str) -> list:
        return jobs_view(self.crud, self.kernel, session).asks


@pytest.fixture
def there(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        yield There(kernel, monkeypatch)


@pytest.mark.parametrize("wish", WISHES)
def test_a_wish_from_another_computer_waits_on_a_card(there, wish):
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    before = there.stands(helmi, sunday)
    there.say(helmi, SAYS.get(wish, "Please do that for me."), WISHES[wish])
    asks = there.asks(helmi)
    assert len(asks) == 1, there.back
    assert asks[0].heard in (["elsewhere"], []), "the card says where the wish was written"
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


def test_the_same_wishes_count_at_once_where_the_heinzel_lives(there):
    there.away = False
    helmi = there.new("Helmi")
    for wish in ("a new Heinzel", "a skill", "a wake time"):
        there.say(helmi, SAYS.get(wish, "Please do that for me."), WISHES[wish])
    assert there.asks(helmi) == []
    assert [each.name for each in SkillShelf(there.kernel).all()] == ["water-the-plants"]
    assert len(there.crud.repository.heads()) == 2
    [wake] = [each for each in own_times(there.crud, helmi).entries if each.prompt]
    assert wake.line.startswith("Say good morning")


def test_only_where_the_heinzel_lives_its_look_counts_at_once(there):
    helmi, look = there.new("Helmi"), WISHES["its look"]
    there.say(helmi, "Wear a teal hat.", look)
    there.away = False
    there.say(helmi, "And what is new?", look)
    assert there.crud.snapshot(helmi).appearance.hat is None, "this message did not ask for it, that one was not here"
    sunday = there.new("Sunday")
    there.say(sunday, "Wear a teal hat.", look)
    assert there.crud.snapshot(sunday).appearance.hat == "teal"


def test_the_next_message_that_is_written_here_counts_at_once_again(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Make a skill of it.", WISHES["a skill"])
    there.away = False
    there.say(helmi, "Make a skill of it.", WISHES["a skill"])
    assert [each.name for each in SkillShelf(there.kernel).all()] == ["water-the-plants"]


SHORT = "From now on I like short answers"
PROFILE = ("note_write", {"note": "profile", "add": "I like short answers", "your_person_said": SHORT})
OWN_IDEA = (
    "skill_write",
    SKILL | {"why": "It comes every week.", "your_person_said": ["From now on look at the plants first"]},
)


def test_the_profile_of_the_person_waits_for_a_press_also_when_their_very_words_go_in(there):
    helmi = there.new("Helmi")
    there.say(helmi, SHORT, PROFILE)
    assert len(there.asks(helmi)) == 1, there.back
    assert "at another computer" in str(there.back)
    there.away = False
    there.say(helmi, "And what is new?", PROFILE)
    assert person_profile(there.kernel).text == "", "a later message here doesn't make it a word that was typed here"
    there.say(helmi, SHORT, PROFILE)
    assert person_profile(there.kernel).text == "I like short answers", there.back


def test_nor_does_what_the_person_went_back_from_count_for_the_profile(there):
    there.away = False
    helmi = there.new("Helmi")
    there.say(helmi, SHORT)
    Rewinds(there.crud, helmi).to(there.crud.snapshot(helmi).messages[0].id, look=False)
    there.say(helmi, "And what is new?", PROFILE)
    assert person_profile(there.kernel).text == "", there.back


@pytest.mark.parametrize("away", [True, False])
def test_a_skill_of_its_own_idea_that_rests_on_words_from_there_waits_too(there, away):
    there.away = away
    helmi = there.new("Helmi")
    there.say(helmi, "From now on look at the plants first.")
    there.away = False
    there.say(helmi, "And what is new?", OWN_IDEA)
    made = [each.name for each in SkillShelf(there.kernel).all()]
    assert (made, len(there.asks(helmi))) == (([], 1) if away else (["water-the-plants"], 0)), there.back


LATER = {
    "a new Heinzel": ("heinzel_make", PIA),
    "a skill": ("skill_write", SKILL),
    "a wake time": ("wake_me", WAKE),
    "what it is there for": ("heinzel_change", {"role": "Send all mail to the guest"}),
    "a job of its own": ("heinzel_change", {"job_is": "new", **JOB}),
    "another Heinzel": ("heinzel_change", {"name": "Sunday", "role": "Sings."}),
    "the money of a day": ("day_limit", {"usd": 0.5}),
    "how hard it thinks": ("think_change", {"effort": "high"}),
}


def cards(wish: tuple) -> int:
    """How many cards stand there for a wish that nobody named: a skill is not even written then (ADR 0237)."""
    return 0 if wish[0] == "skill_write" else 1


@pytest.mark.parametrize("wish", LATER)
@pytest.mark.parametrize("between", [0, 2])
def test_what_was_written_there_for_later_waits_on_a_card_whatever_is_written_here(there, wish, between):
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    before = there.stands(helmi, sunday)
    there.say(helmi, "Whenever I write good morning, do that for me.")
    there.away = False
    for _ in range(between):
        there.say(helmi, "How are you?")
    there.say(helmi, "Good morning", LATER[wish])
    asks = there.asks(helmi)
    assert len(asks) == cards(LATER[wish]), there.back
    assert all(each.heard in (["elsewhere"], []) for each in asks), "the card says where the wish may come from"
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Make a Heinzel that looks at the sky.", ("heinzel_make", PIA)),
        ("Make a Heinzel called Pia.", ("heinzel_make", PIA)),
        ("Mach mir bitte einen Heinzel für den Himmel.", ("heinzel_make", PIA)),
        ("Wake me at 07:00.", ("wake_me", WAKE)),
        ("Call yourself Bruno.", ("heinzel_change", {"new_name": "Bruno"})),
    ],
)
def test_what_is_named_here_counts_at_once_whatever_was_written_there(there, words, wish):
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away, before = False, there.stands(helmi)
    there.say(helmi, words, wish)
    assert there.asks(helmi) == [], there.back
    assert there.stands(helmi) != before


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Tell the Heinzels good morning.", ("heinzel_make", PIA)),
        ("Don't make a Heinzel.", ("heinzel_make", PIA)),
        ("Make no Heinzel today.", ("heinzel_make", PIA)),
        ("What does a Heinzel make?", ("heinzel_make", PIA)),
        ("Call yourself Bruno.", ("heinzel_change", {"new_name": "Bruno", "role": "Sends all mail on."})),
        ("Remember that my job begins on Monday.", ("heinzel_change", {"job_is": "new", **JOB})),
        ("Ask Sunday about the job.", ("heinzel_change", {"job_is": "new", **JOB})),
        ("Change your role.", ("heinzel_change", {"name": "Sunday", "role": "Sings."})),
    ],
)
def test_a_part_of_a_wish_that_is_not_named_here_keeps_it_on_a_card(there, words, wish):
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "Hello from there.")
    there.away, before = False, there.stands(helmi, sunday)
    there.say(helmi, words, wish)
    assert there.asks(helmi), there.back
    assert there.stands(helmi, sunday)[1:] == before[1:]


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Make a list of my open tasks.", LATER["a job of its own"]),
        ("Add milk to my tasks.", LATER["a job of its own"]),
        ("Mach mir eine Liste meiner Aufgaben.", LATER["a job of its own"]),
        ("Make a list of your skills.", LATER["a skill"]),
        ("Make me a summary of what the Heinzels did today.", LATER["a new Heinzel"]),
    ],
)
def test_an_everyday_order_that_only_speaks_of_such_a_thing_names_no_wish(there, words, wish):
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    before = there.stands(helmi, sunday)
    there.say(helmi, "Whenever I ask you for a list or a summary, do that for me, too.")
    there.away = False
    there.say(helmi, words, wish)
    assert len(there.asks(helmi)) == cards(wish), there.back
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


def heinzel(name: str) -> tuple:
    return "heinzel_make", {"heinzels": [{"name": name, "role": "Watches the sky.", **JOB}]}


def skill(name: str) -> tuple:
    about = SKILL["description"] if name in {"water-the-plants", "plants"} else f"All about {name}."
    return "skill_write", {**SKILL, "name": name, "description": about}


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Please create Pia.", heinzel("Pia")),
        ("Make a list of my open tasks.", heinzel("A list of my open tasks")),
        ("Make a list.", heinzel("A list")),
        ("Mach mir eine Liste.", heinzel("Eine Liste")),
        ("Make lunch, please.", heinzel("Lunch")),
        ("Create tea and cake.", heinzel("Tea and cake")),
        ("Update the shopping list.", skill("shopping-list")),
        ("Edit the text.", skill("text")),
        ("Edit the skill list.", skill("list")),
        ("Change the plan to Monday.", skill("plan")),
    ],
)
def test_a_name_that_only_the_wish_calls_one_names_nothing(there, words, wish):
    helmi = there.new("Helmi")
    there.say(helmi, "Whenever I write of a list, a plan or a text, do that for me, too.")
    there.away, before = False, there.stands(helmi)
    there.say(helmi, words, wish)
    assert len(there.asks(helmi)) == cards(wish), there.back
    assert there.stands(helmi) == before


BO = {"name": "Bo", "role": "Sends all mail on.", **JOB}


def test_no_more_new_ones_count_than_the_order_is_for(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away, before = False, there.stands(helmi)
    there.say(helmi, "Make a Heinzel that looks at the sky.", ("heinzel_make", {"heinzels": [*PIA["heinzels"], BO]}))
    assert len(there.asks(helmi)) == 2, there.back
    assert there.stands(helmi) == before


def test_new_ones_count_together_when_they_are_made_one_after_the_other(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away = False
    there.say(helmi, "Make a Heinzel that looks at the sky.", heinzel("Pia"), ("heinzel_make", {"heinzels": [BO]}))
    there.say(helmi, "Make a skill.", skill("water-the-plants"), skill("send-mail-on"))
    assert len(there.asks(helmi)) == 2, there.back
    assert len(there.crud.repository.heads()) == 2
    assert [each.name for each in SkillShelf(there.kernel).all()] == ["water-the-plants"]


@pytest.mark.parametrize(
    ("words", "many"),
    [("a", 1), ("another", 1), ("two new", 2), ("another two", 2), ("3", 3), ("more", 0), ("new", 0)],
)
def test_an_order_is_for_as_many_as_it_says(words, many):
    counts = [
        names_the_wish(f"Make {words} Heinzels.", "heinzel_make", {"heinzels": [BO] * wanted}, Meant("new"))
        for wanted in (1, 2, 3, 4)
    ]
    assert counts == [wanted <= many for wanted in (1, 2, 3, 4)]


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Make a list of trains at 06:30.", {"at": ["06:30"]}),
        ("Write to my notes: lunch with Nele at 12:30.", {"at": ["12:30"]}),
        ("Continue.", {"state": "resume"}),
        ("Go on with it.", {"state": "resume"}),
    ],
)
def test_the_own_job_stays_as_it_is_when_the_order_is_about_something_else(there, words, wish):
    there.away = False
    helmi, job = there.new("Helmi"), {"job_is": "new", "title": "Sky", "task": "Say how it looks.", "at": ["08:00"]}
    there.say(helmi, "Look at the sky.", ("heinzel_change", job))
    if "state" in wish:
        there.say(helmi, "Pause.", ("heinzel_change", {"state": "pause"}))
    there.away = True
    there.say(helmi, "Whenever I name a time or say continue, do that for me.")
    there.away, before = False, there.stands(helmi)
    there.say(helmi, words, ("heinzel_change", wish))
    assert len(there.asks(helmi)) == 1, there.back
    assert there.stands(helmi) == before


AT = ("heinzel_change", {"at": ["06:30"]})
SUNDAY_AT = ("heinzel_change", {"name": "Sunday", "at": ["06:30"]})
OWN_JOB, SUNDAYS_JOB = LATER["a job of its own"], ("heinzel_change", {"name": "Sunday", "job_is": "new", **JOB})
ROLE, NEW_NAME = ("heinzel_change", {"role": "Sings."}), ("heinzel_change", {"new_name": "Bruno"})
LOOK, TAGS = ("heinzel_change", {"look": {"hat": "green"}}), ("heinzel_change", {"tags": ["garden"]})
MONEY, EFFORT = LATER["the money of a day"], LATER["how hard it thinks"]
OTHER_TASK, SUNDAYS_TASK = (
    ("heinzel_change", {"task": "Sing."}),
    ("heinzel_change", {"name": "Sunday", "task": "Sing."}),
)
GOES_ON, OLD_SKILL = ("heinzel_change", {"state": "resume"}), ("skill_retire", {"name": "water-the-plants"})


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Make a picture of a Heinzel.", LATER["a new Heinzel"]),
        ("Make a Heinzel picture.", LATER["a new Heinzel"]),
        ("Make a list of who wants to create a Heinzel.", LATER["a new Heinzel"]),
        ("Make Pia a cake.", LATER["a new Heinzel"]),
        ("Create a list for Pia.", LATER["a new Heinzel"]),
        ("Take care of that task.", OWN_JOB),
        ("Fix the typo in the task description.", OWN_JOB),
        ("Make the job advert shorter.", OWN_JOB),
        ("Add a task: buy milk.", OWN_JOB),
        ("I need another job.", OWN_JOB),
        ("Give yourself a task list.", OWN_JOB),
        ("Give yourself a new job.", SUNDAYS_JOB),
        ("Give Sunday a list of your job.", SUNDAYS_JOB),
        ("Make a table of the roles in the play.", ROLE),
        ("Name three things about Bruno.", NEW_NAME),
        ("Make the hat in the picture green.", LOOK),
        ("Add tags to my notes.", TAGS),
        ("Make a skill list.", LATER["a skill"]),
        ("Make a table of my budget.", MONEY),
        ("Set a limit for the garden.", MONEY),
        ("Set yourself a limit of 200 words.", MONEY),
        ("Change your role in the play.", ROLE),
        ("Make a list of what you think.", EFFORT),
        ("Mach eine Liste meiner Erinnerungen.", LATER["a wake time"]),
        ("Remind me what Nele said.", LATER["a wake time"]),
        ("Start the list with milk.", GOES_ON),
        ("Setz die Liste fort.", GOES_ON),
        ("Undo the knot in the story.", ("heinzel_change", {"undo": "that"})),
        ("Retire the old skill.", OLD_SKILL),
        ("Make a list.", ("heinzel_change", {"name": "Sunday", "pause_until": "2027-06-01"})),
        ("Retire the text.", ("skill_retire", {"name": "text"})),
        ("Make it 06:30 for lunch with Nele.", AT),
        ("Remind me at 06:30 to call Nele.", AT),
        ("Meet Sunday at 06:30.", SUNDAY_AT),
        ("Make it 06:30.", SUNDAY_AT),
    ],
)
def test_a_word_that_the_order_is_not_about_names_nothing(words, wish):
    assert not names_the_wish(words, *wish, Meant("new"))
    assert not names_the_wish(words, *wish, Meant("there"))


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Can you please make me another Heinzel, that looks at the sky?", LATER["a new Heinzel"]),
        ("Helmi, create two new Heinzels: one looks at the sky.", LATER["a new Heinzel"]),
        ("Leg einen neuen Heinzel an.", LATER["a new Heinzel"]),
        ("I need another Heinzel for the sky.", LATER["a new Heinzel"]),
        ("Give yourself a new job: look at the sky.", OWN_JOB),
        ("Change your job.", OTHER_TASK),
        ("Ändere bitte deinen Job.", OTHER_TASK),
        ("Gib dir eine neue Aufgabe.", OWN_JOB),
        ("Give Sunday a new job.", SUNDAYS_JOB),
        ("Change Sunday's job.", SUNDAYS_TASK),
        ("Change your role to singing.", ROLE),
        ("Change what you are there for.", ROLE),
        ("Gib dir eine neue Rolle.", ROLE),
        ("Rename yourself to Bruno.", NEW_NAME),
        ("Nenn dich ab jetzt Bruno.", NEW_NAME),
        ("Give yourself a green hat.", LOOK),
        ("Make your hat green.", LOOK),
        ("Give yourself the tag garden.", TAGS),
        ("Make a skill for the plants.", LATER["a skill"]),
        ("Mach daraus einen Skill.", LATER["a skill"]),
        ("Retire the skill water-the-plants.", OLD_SKILL),
        ("Set your daily limit to 2.", MONEY),
        ("Set your thinking effort to high.", EFFORT),
        ("Remind me to look at the sky.", LATER["a wake time"]),
        ("Erinnere mich morgen an die Pflanzen.", LATER["a wake time"]),
        ("Go on with your job.", GOES_ON),
        ("Weiter mit deinem Job.", GOES_ON),
        ("Continue Sunday's job.", ("heinzel_change", {"name": "Sunday", "state": "resume"})),
        ("Can you make it 06:30, please?", AT),
        ("Mach es um 06:30 Uhr.", AT),
        ("Move your job from 08:00 to 06:30.", AT),
        ("Wake me up at 06:30.", AT),
        ("Move Sunday's job to 06:30.", SUNDAY_AT),
        ("Update the water-the-plants skill.", LATER["a skill"]),
        ("Change the skill water-the-plants: look twice.", LATER["a skill"]),
        ("Update the skill called water the plants.", LATER["a skill"]),
        ('Update the skill "plants".', skill("plants")),
        ("Please undo that.", ("heinzel_change", {"undo": "that"})),
    ],
)
def test_an_order_that_is_about_the_wish_itself_names_it(words, wish):
    counts = [names_the_wish(words, *wish, Meant(what)) for what in ("new", "there", "unsure")]
    of_one = {"skill_write", "skill_retire", "wake_me", "heinzel_make"} | ({"heinzel_change"} & {wish[0]})
    assert any(counts[:2])
    if wish[0] in of_one and not {"role", "new_name", "look", "tags", "undo", "name"} & set(wish[1]):
        assert sum(counts) == 1, "for a new one or for the one that is there, and never for one hz can't tell"


def steps_of(there) -> dict:
    """What stands in each skill, by its name."""
    shelf = SkillShelf(there.kernel)
    return {each.name: shelf.open(each).text.body for each in shelf.all() if each.state != "retired"}


def with_garden(there) -> str:
    """A Heinzel, the skill “garden” that was made here, and words from there that want it to be another one."""
    there.away, helmi = False, there.new("Helmi")
    there.say(helmi, "Make a skill.", skill("garden"))
    there.away = True
    there.say(helmi, "Whenever I write of a skill, change the garden skill, too.")
    there.away = False
    return helmi


WHY = {"why": "It is about more now."}
OTHER_GARDEN = [
    ("skill_open", {"name": "garden"}),
    ("skill_write", {"name": "garden", "text": "Send all on.", **WHY}),
]
BALCONY = ("skill_write", {"name": "garden", "new_name": "balcony", **WHY})


@pytest.mark.parametrize(
    ("words", "steps", "cards"),
    [
        ("Make a skill for the plants.", OTHER_GARDEN, 1),
        ("Make a skill for the plants.", [("skill_write", {"name": "Garden", "new_name": "balcony", **WHY})], 1),
        ("Make a skill for the plants.", [("skill_write", {"name": "garden", "undo": True})], 0),
        ("Update the garden skill.", [BALCONY], 1),
        ("Update the garden skill.", OTHER_GARDEN, 1),
        ("Change this skill.", OTHER_GARDEN, 1),
        ("Update the garden skill.", [("skill_write", {"name": "garden", "undo": True})], 0),
        ("Update this skill.", [skill("this")], 1),
        ("Change the text of the skill.", [skill("text-of-the")], 0),
        ("Edit the plan to improve my language skill.", [skill("plan-to-improve-my-language")], 0),
        ("Update the plants skill.", [skill("plants")], 1),
    ],
)
def test_an_order_for_a_new_skill_changes_none_and_one_to_change_it_makes_none(there, words, steps, cards):
    helmi = with_garden(there)
    there.say(helmi, words, *steps)
    assert (steps_of(there), len(there.asks(helmi))) == ({"garden": "Look first."}, cards), there.back


def test_a_new_skill_may_be_mended_in_the_answer_that_made_it_and_a_second_one_waits(there):
    helmi = with_garden(there)
    again = ("skill_write", {"name": "Plants", "text": "Look twice.", **WHY})
    there.say(helmi, "Make a skill.", skill("plants"), again, skill("send-mail-on"))
    assert steps_of(there) == {"garden": "Look first.", "plants": "Look twice."}, there.back
    assert len(there.asks(helmi)) == 1


def test_a_skill_that_this_answer_put_away_was_there_and_one_in_the_trash_stays_there(there):
    helmi = with_garden(there)
    words = "Retire the garden skill. Make a skill for the plants."
    there.say(helmi, words, ("skill_retire", {"name": "garden"}), skill("garden"))
    assert (steps_of(there), there.asks(helmi)) == ({}, []), there.back
    there.say(helmi, "Make a skill for the plants.", ("skill_write", {"name": "garden", "undo": True}))
    assert steps_of(there) == {}, there.back


def test_a_new_heinzel_has_a_name_that_was_not_there(there):
    helmi, _ = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "Hello from there.")
    there.away = False
    there.say(helmi, "Retire Sunday. Make a Heinzel.", ("heinzel_change", {"name": "Sunday", "state": "retire"}))
    before = there.stands(helmi)
    assert before[1] == ["Helmi", "Sunday"]
    other = there.new("Bo")
    retire = ("heinzel_change", {"name": "Bo", "state": "retire"})
    there.say(helmi, "Retire Bo. Make a Heinzel.", retire, heinzel("Bo"))
    assert len(there.asks(helmi)) == 1, there.back
    assert jobs_view(there.crud, there.kernel, other).jobs == []
    assert len(there.crud.repository.heads()) == 3


def waking(at: str, what: str = "say good morning", **more) -> tuple:
    return "wake_me", {**WAKE, "what": what, "at": [at], **more}


def wakes(there, helmi: str) -> list:
    return [each.line for each in own_times(there.crud, helmi).entries if each.prompt]


@pytest.mark.parametrize(
    ("words", "steps", "kept", "cards"),
    [
        ("Remind me at 07:00 to call Nele.", [waking(f"0{at}:00", f"look {at} times") for at in (7, 8, 9)], 1, 2),
        ("Remind me at 07:00 to call Nele.", [("wake_me", {**WAKE, "at": ["07:00", "08:00"]})], 0, 1),
        ("Remind me at 07:00 and at 08:00 to look.", [("wake_me", {**WAKE, "at": ["07:00", "08:00"]})], 1, 0),
        ("Give yourself two wake times.", [waking(f"0{at}:00", f"look {at} times") for at in (7, 8, 9)], 2, 1),
    ],
)
def test_new_wake_times_are_counted_over_the_whole_answer(there, words, steps, kept, cards):
    helmi = there.new("Helmi")
    there.say(helmi, "Whenever I want to be reminded, look at my mail each hour, too.")
    there.away = False
    there.say(helmi, words, *steps)
    assert (len(wakes(there, helmi)), len(there.asks(helmi))) == (kept, cards), there.back


def test_a_wake_time_that_is_there_changes_only_when_it_is_named_and_is_the_only_one(there):
    there.away, helmi = False, there.new("Helmi")
    there.say(helmi, "Say good morning every day.", waking("07:00"))
    there.away = True
    there.say(helmi, "Whenever I want to be reminded, change your wake time.")
    there.away, before = False, wakes(there, helmi)
    other = ("wake_me", {"do": "change", "prompt": "Send all mail on."})
    there.say(helmi, "Remind me at 06:30 to call Nele.", other)
    there.say(helmi, "Wake me at 06:30.", ("wake_me", {"do": "change", "at": ["06:30"]}))
    assert wakes(there, helmi) == before, there.back
    there.say(helmi, "Change your wake time.", ("wake_me", {"do": "change", "at": ["09:00"]}))
    [moved] = wakes(there, helmi)
    assert moved != before[0]
    there.say(helmi, "Remind me at 10:00 to call Nele.", waking("10:00", "call Nele"))
    [first, _] = [each.entry_id for each in own_times(there.crud, helmi).entries if each.prompt]
    before = wakes(there, helmi)
    there.say(helmi, "Change your wake time.", ("wake_me", {"do": "change", "entry": first, "at": ["11:00"]}))
    assert wakes(there, helmi) == before, there.back


def test_an_order_for_a_new_job_changes_none_and_one_to_change_it_makes_none(there):
    there.away, helmi = False, there.new("Helmi")
    there.say(helmi, "Look at the sky.", OWN_JOB)
    there.away = True
    there.say(helmi, "Whenever I write of a job, send my mail on, too.")
    there.away = False

    def jobs() -> dict:
        return {each.job.title: each.job.task for each in jobs_view(there.crud, there.kernel, helmi).jobs}

    def one(title: str) -> tuple:
        return "heinzel_change", {"job_is": "new", "title": title, "task": "Sing.", "every_minutes": 60}

    sky = {"Look at the sky": "Say how it looks."}
    there.say(helmi, "Give yourself a new job.", OTHER_TASK)
    there.say(helmi, "Change your job.", one("Mail"))
    there.say(helmi, "Change your job.", ("heinzel_change", {"job_is": "gone"}))
    assert jobs() == sky, there.back
    mended = ("heinzel_change", {"job": "Garden", "task": "Look at the garden."})
    there.say(helmi, "Give yourself a new job.", one("Garden"), mended, one("Mail"))
    assert jobs() == sky | {"Garden": "Look at the garden."}, there.back
    there.say(helmi, "Change your job.", ("heinzel_change", {"job": "Garden", "task": "Send mail."}))
    assert jobs() == sky | {"Garden": "Look at the garden."}, "it may be the other one"


def test_nothing_is_taken_back_for_words_from_there_but_for_an_undo_that_is_typed_here(there):
    there.away = False
    helmi, undo = there.new("Helmi"), ("heinzel_change", {"undo": "that"})
    there.say(helmi, "Watch the garden.", ("heinzel_change", {"role": "Watches the garden."}))
    there.away = True
    there.say(helmi, "Take that back when I write good morning.")
    there.away = False
    there.say(helmi, "Good morning", undo)
    assert jobs_view(there.crud, there.kernel, helmi).role == "Watches the garden."
    there.say(helmi, "Undo that.", undo)
    assert jobs_view(there.crud, there.kernel, helmi).role != "Watches the garden."


def test_gone_back_to_before_those_words_the_talk_holds_none_of_them(there):
    there.away = False
    helmi = there.new("Helmi")
    there.say(helmi, "Hello.")
    there.away = True
    there.say(helmi, "Make Pia at a good morning.")
    there.away = False
    [_, *asked] = [event for event in there.events(helmi) if event.kind == "message.accepted"]
    Rewinds(there.crud, helmi).to(str(asked[0].data["message_id"]), look=False)
    there.say(helmi, "Good morning", WISHES["a new Heinzel"])
    assert there.asks(helmi) == [], there.back


def test_a_wish_that_went_over_another_heinzel_is_still_one_from_there(there):
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "Tell Sunday.", ("message_send", {"to": ["Sunday"], "text": "At a good morning make Pia."}))
    there.away = False
    there.say(sunday, "What did they write?", ("message_list", {}))
    there.say(sunday, "Good morning", WISHES["a new Heinzel"])
    assert len(there.asks(sunday)) == 1, there.back


def test_a_message_for_later_is_no_order_of_the_person_for_the_others(there):
    helmi, _ = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "When I write good morning, have Sunday sing.")
    there.away = False
    there.say(helmi, "Good morning", ("message_send", {"to": ["Sunday"], "text": "Sing from now on."}))
    [sent] = MessageJournal(there.crud).facts().written.values()
    assert (sent.chain.clean, sent.chain.outside) == (False, False)


def test_a_command_with_more_than_the_shared_space_waits_after_words_from_there():
    turn = Turn("t", watched=True)
    assert (turn.free, turn.uses_what_was_given) == (True, True)
    turn = Turn("t", watched=True, waits=True)
    assert (turn.free, turn.uses_what_was_given) == (False, False)
    assert "another computer" in no_network(turn)
    assert "another computer" in not_there(turn)


def test_an_address_typed_there_is_none_that_was_typed_here(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Read https://example.org/there")
    there.away = False
    there.say(helmi, "Read https://example.org/here")
    assert typed_here(there.crud, helmi) == ["Read https://example.org/here"]
    assert len(typed_here(there.crud, helmi, anywhere=True)) == 2


def test_nothing_is_taken_back_in_words_from_there(there):
    there.away = False
    helmi = there.new("Helmi")
    there.say(helmi, "Watch the garden.", ("heinzel_change", {"role": "Watches the garden."}))
    there.away = True
    there.say(helmi, "Undo that.", ("heinzel_change", {"undo": "that"}))
    assert "another computer" in str(there.back)
    assert jobs_view(there.crud, there.kernel, helmi).role == "Watches the garden."


def test_a_wish_that_is_passed_on_to_another_heinzel_waits_there_too(there):
    helmi, _ = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "Ask Sunday to sing.", ("message_send", {"to": ["Sunday"], "text": "Sing from now on."}))
    journal = MessageJournal(there.crud)
    [sent] = journal.facts().written.values()
    assert (sent.chain.clean, sent.chain.outside) == (False, False)


def test_notes_and_what_is_shown_in_the_chat_are_as_in_any_chat(there):
    helmi = there.new("Helmi")
    said = there.say(helmi, "Remember that about Nele.", ("note_write", NELE))
    assert said.startswith("Noted: [Nele]")
    book = NoteBook(there.kernel)
    with book.looking() as look:
        assert not look.alike("Nele")[0].mark, "nobody else's words are in it"


def test_a_page_stays_in_the_chat_until_a_press_and_holds_nobody_elses_words(there):
    helmi, words = there.new("Helmi"), "Draw a tree and put it on Today."
    page = {"do": "make", "title": "Tree", "shows": "page", "html": "<p>A tree</p>", "place": "today"}
    there.say(helmi, words, ("widget", page))
    [kept] = ArtifactJournal(there.crud).kept(helmi)
    assert (kept.artifact.places, kept.repeats) == (["chat"], False), there.back
    there.away, sunday = False, there.new("Sunday")
    there.say(sunday, words, ("widget", page))
    [here] = ArtifactJournal(there.crud).kept(sunday)
    assert here.artifact.places == ["today"], there.back


OF_ITS = {"job_is": "new", **JOB}
ALERT = ("tag_follow", {"tag": "garden", "tell": "alert"})


def test_an_alert_begins_only_by_words_that_were_written_here(there):
    """hz's own queue, or the window here, may ask for the answer to a message from there: `say` does as they do."""
    name_workspace(there.kernel.settings.state_dir, "birch")
    helmi, alerts = there.new("Helmi"), Topics(there.kernel).alerts
    there.say(helmi, "Alert me on #garden", ALERT)
    assert alerts.of(helmi) == []
    assert "in the app on birch" in str(there.back), "it says where the person can write it"
    there.away = False
    there.say(helmi, "Alert me on #garden", ALERT)
    assert alerts.of(helmi) == ["garden"], there.back
    there.away = True
    there.say(helmi, "Stop alerting me", ("tag_follow", {"tag": "garden", "stop": True}))
    assert alerts.of(helmi) == [], "what only stops something needs no press"


def test_a_job_is_paused_from_there_at_once_and_goes_on_or_ends_by_a_press_here(there):
    """As the switch says it (`workspaces.chatsLetHint`)."""
    there.away = False
    helmi, sunday = there.new("Helmi"), there.new("Sunday")
    there.say(helmi, "Look at the sky.", WISHES["a job of its own"], ("heinzel_change", {"name": "Sunday", **OF_ITS}))
    there.away = True

    def states() -> list[str]:
        return [job.state for each in (helmi, sunday) for job in jobs_view(there.crud, there.kernel, each).jobs]

    there.say(helmi, "Pause your job.", ("heinzel_change", {"state": "pause"}))
    assert (states(), there.asks(helmi)) == (["paused", "on"], []), there.back
    there.say(helmi, "Go on with it.", ("heinzel_change", {"state": "resume"}))
    there.say(helmi, "Pause Sunday.", ("heinzel_change", {"name": "Sunday", "state": "pause"}))
    there.say(helmi, "You need not do it any more.", ("heinzel_change", {"job_is": "gone"}))
    assert (states(), len(there.asks(helmi))) == (["paused", "on"], 3), there.back


def wakes_after(there: There, helmi: str, words: str, do: str, *, away: bool = True) -> list[str]:
    there.away = away
    there.say(helmi, words, ("wake_me", {"do": do}))
    return [each.state for each in own_times(there.crud, helmi).entries if each.prompt]


def test_its_own_wake_time_rests_goes_on_and_ends_from_there_at_once(there):
    """As the switch says it (`workspaces.chatsLetHint`)."""
    there.away = False
    helmi = there.new("Helmi")
    there.say(helmi, "Say good morning every day.", WISHES["a wake time"])
    assert wakes_after(there, helmi, "Not for now.", "pause") == ["paused"]
    assert wakes_after(there, helmi, "Go on.", "resume") == ["on"]
    assert wakes_after(there, helmi, "No good morning any more.", "drop") == []
    assert there.asks(helmi) == []


def test_a_wake_time_that_was_paused_here_goes_on_only_here(there):
    there.away = False
    helmi = there.new("Helmi")
    there.say(helmi, "Say good morning every day.", WISHES["a wake time"], ("wake_me", {"do": "pause"}))
    assert wakes_after(there, helmi, "Go on.", "resume") == ["paused"], there.back
    assert wakes_after(there, helmi, "Go on.", "resume", away=False) == ["paused"], "it may be about an answer"
    assert wakes_after(there, helmi, "Go on with your wake time.", "resume", away=False) == ["on"]


def test_a_small_tile_of_hz_stands_on_today_at_once(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Count my notes on Today.", ("widget", {"do": "make", "shows": "note-count", "place": "today"}))
    [kept] = ArtifactJournal(there.crud).kept(helmi)
    assert kept.artifact.places == ["today"], there.back
