"""What a wish that was written at another computer of the person may do: nothing that stays without a press here.

The same wishes count at once when they are written where the Heinzel lives (ADR 0243).
"""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._command_may import Turn, no_network, not_there
from heinzel.modules.heinzel._job_operations import jobs_view
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._named_wish import names_the_wish
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._own_view import own_times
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
    "a job of its own": ("heinzel_change", {"job_is": "new", **JOB}),
    "another Heinzel": ("heinzel_change", {"name": "Sunday", "role": "Sings."}),
    "the money of a day": ("day_limit", {"usd": 0.5}),
    "how hard it thinks": ("think_change", {"effort": "high"}),
}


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
        times = [own_times(self.crud, each).entries for each in heinzels]
        thought = [event for each in heinzels for event in self.events(each) if event.kind == "talk.model"]
        return [views, names, times, thought, [each.name for each in SkillShelf(self.kernel).all()]]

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
    there.say(helmi, "Please do that for me.", WISHES[wish])
    asks = there.asks(helmi)
    assert len(asks) == 1, there.back
    assert asks[0].heard in (["elsewhere"], []), "the card says where the wish was written"
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


def test_the_same_wishes_count_at_once_where_the_heinzel_lives(there):
    there.away = False
    helmi = there.new("Helmi")
    for wish in ("a new Heinzel", "a skill", "a wake time"):
        there.say(helmi, "Please do that for me.", WISHES[wish])
    assert there.asks(helmi) == []
    assert [each.name for each in SkillShelf(there.kernel).all()] == ["water-the-plants"]
    assert len(there.crud.repository.heads()) == 2
    [wake] = [each for each in own_times(there.crud, helmi).entries if each.prompt]
    assert wake.line.startswith("Say good morning")


def test_the_next_message_that_is_written_here_counts_at_once_again(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Make a skill of it.", WISHES["a skill"])
    there.away = False
    there.say(helmi, "Make a skill of it.", WISHES["a skill"])
    assert [each.name for each in SkillShelf(there.kernel).all()] == ["water-the-plants"]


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
    assert len(asks) == 1, there.back
    assert asks[0].heard in (["elsewhere"], []), "the card says where the wish may come from"
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Make a Heinzel that looks at the sky.", ("heinzel_make", PIA)),
        ("Please create Pia.", ("heinzel_make", PIA)),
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
    assert len(there.asks(helmi)) == 1, there.back
    assert [each for each in there.stands(helmi, sunday) if each not in before] == []


OWN_JOB, SUNDAYS_JOB = LATER["a job of its own"], ("heinzel_change", {"name": "Sunday", "job_is": "new", **JOB})
ROLE, NEW_NAME = ("heinzel_change", {"role": "Sings."}), ("heinzel_change", {"new_name": "Bruno"})
LOOK, TAGS = ("heinzel_change", {"look": {"hat": "green"}}), ("heinzel_change", {"tags": ["garden"]})
MONEY, EFFORT = LATER["the money of a day"], LATER["how hard it thinks"]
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
    ],
)
def test_a_word_that_the_order_is_not_about_names_nothing(words, wish):
    assert not names_the_wish(words, *wish)


@pytest.mark.parametrize(
    ("words", "wish"),
    [
        ("Can you please make me another Heinzel, that looks at the sky?", LATER["a new Heinzel"]),
        ("Helmi, create two new Heinzels: one looks at the sky.", LATER["a new Heinzel"]),
        ("Leg einen neuen Heinzel an.", LATER["a new Heinzel"]),
        ("I need another Heinzel for the sky.", LATER["a new Heinzel"]),
        ("Give yourself a new job: look at the sky.", OWN_JOB),
        ("Change your job.", OWN_JOB),
        ("Ändere bitte deinen Job.", OWN_JOB),
        ("Gib dir eine neue Aufgabe.", OWN_JOB),
        ("Give Sunday a new job.", SUNDAYS_JOB),
        ("Change Sunday's job.", SUNDAYS_JOB),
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
        ("Please undo that.", ("heinzel_change", {"undo": "that"})),
    ],
)
def test_an_order_that_is_about_the_wish_itself_names_it(words, wish):
    assert names_the_wish(words, *wish)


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
    assert wakes_after(there, helmi, "Go on.", "resume", away=False) == ["on"]


def test_a_small_tile_of_hz_stands_on_today_at_once(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Count my notes on Today.", ("widget", {"do": "make", "shows": "note-count", "place": "today"}))
    [kept] = ArtifactJournal(there.crud).kept(helmi)
    assert kept.artifact.places == ["today"], there.back
