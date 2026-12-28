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
from heinzel.modules.heinzel._skill_shelf import SkillShelf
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
