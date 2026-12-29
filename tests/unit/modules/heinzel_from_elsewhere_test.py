"""What a wish that was written at another computer of the person may do: nothing that stays without a press here.

The same wishes count at once when they are written where the Heinzel lives (ADR 0243).
"""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._job_operations import jobs_view
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._person_profile import person_profile
from heinzel.modules.heinzel._rewind_operations import Rewinds
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._this_workspace import name_workspace
from heinzel.modules.heinzel._topics import Topics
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
        # What always stands, as the night's own, moves by itself when somebody has just written; no wish set it.
        times = [[one for one in own_times(self.crud, each).entries if not one.standing] for each in heinzels]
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
