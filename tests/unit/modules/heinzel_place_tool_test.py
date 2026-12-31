"""“I'm at home now”: a Heinzel sets, renames and forgets a place, with Undo, and hears one line of them (ADR 0264)."""

from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_undo import take_back
from heinzel.modules.heinzel._place_line import line_of, named_line
from heinzel.modules.heinzel._place_undo import remember
from heinzel.modules.heinzel._two_places import places_line
from heinzel.spec._named_places import NamedPlace, Whereabouts
from heinzel.spec._place import Asker, asking
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_place_rules_test import Lisbon, near
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
GARDEN = NamedPlace(id="place-g", name="Garden", latitude=38.7, longitude=-9.42)
HOME = NamedPlace(id="place-h", name="Home", latitude=38.72, longitude=-9.14)


class Chat(Lisbon):
    """A chat with its person, who writes on their phone."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        remember(self.kernel)

    def does(self, words: str = "", *, stranger: bool = False, run: bool = False, **arguments) -> str:
        self.wait(seconds=1)
        with self.phone.asks():
            tool = self.tool(run=run, stranger=stranger, message=words)
            return tool.dispatch("named_place", arguments)

    def changes(self):
        return Changes(self.crud, self.session).seen().changes

    def undo(self, at: int = 0, also: int = 0) -> None:
        its = self.changes()
        Changes(self.crud, self.session).undo(its[at].change_id, [each.change_id for each in its[:also]])

    def names(self) -> list[tuple[str, float, str]]:
        return [(each.name, each.km, each.where) for each in self.places.all()]


@pytest.fixture
def chat(tmp_path, monkeypatch):
    made = Chat(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


def test_home_is_set_by_saying_so_and_undone(chat):
    said = chat.does("I'm at home now", do="here", place="home")
    assert "Done: “home” is in Lisbon, Portugal, and up to 1 km counts as being there" in said
    assert "Undo" in said
    [change] = chat.changes()
    assert (change.line, change.kind, change.by) == ("A new place: “home”, in Lisbon, Portugal", "made", "heinzel")
    assert "38.7" not in str(change)
    chat.undo()
    assert chat.places.all() == []
    chat.undo()  # Undo of the Undo
    assert chat.names() == [("home", 1, "Lisbon, Portugal")]


def test_moved_renamed_and_wider_each_with_its_undo(chat):
    chat.does("I'm at home now", do="here", place="home")
    chat.phone.goes(CASCAIS)
    moved = chat.does("this is my home now", do="here", place="home")
    assert "It was in Lisbon, Portugal until now" in moved
    assert "It was called “home”" in chat.does("call it Garden", do="change", place="home", name="Garden")
    chat.does("near is 3 km", do="change", place="garden", km=3)
    assert chat.names() == [("Garden", 3, "Cascais, Portugal")]
    assert [each.line for each in chat.changes()][:2] == ["“Garden”: near is up to 3 km", "“home”: called “Garden”"]
    chat.undo()
    assert chat.names() == [("Garden", 1, "Cascais, Portugal")]
    chat.undo(at=2)
    assert chat.names() == [("home", 1, "Cascais, Portugal")]
    chat.undo(at=4)
    assert chat.names() == [("home", 1, "Lisbon, Portugal")]


def test_from_a_town_it_names_the_whole_town_and_that_it_is_rough(chat):
    said = chat.does("my parents live in Porto", do="town", place="parents", town="Porto")
    assert "“parents” is in Porto, Portugal, only as exact as that town, and up to 8 km" in said
    assert "When they are there, they say so" in said
    with pytest.raises(HeinzelError, match="looks it up nowhere else"):
        chat.does("my gym is in Atlantis", do="town", place="gym", town="Atlantis")
    assert len(chat.changes()) == 1


def test_forgetting_one_that_a_task_needs_names_the_task_first(chat):
    chat.does("I'm at home now", do="here", place="home")
    chat.trigger(near("home"), what="turns on the light")
    said = chat.does("forget home", do="forget", place="home")
    assert "Nothing was forgotten yet" in said
    assert "“turns on the light”" in said
    assert len(chat.places.all()) == 1
    said = chat.does("yes, forget home", do="forget", place="home", sure=True)
    assert "that part is not known now, so they may miss a coming or a leaving: “turns on the light”" in said
    assert "offer to set their rule anew" in said
    assert chat.places.all() == []
    assert chat.changes()[0].line == "The place “home” was forgotten"
    chat.undo()
    assert chat.names() == [("home", 1, "Lisbon, Portugal")]


def test_undo_after_a_day_or_after_somebody_changed_it_elsewhere_is_refused_in_words(chat):
    chat.does("I'm at home now", do="here", place="home")
    chat.does("forget home", do="forget", place="home")
    chat.wait(hours=25)
    with pytest.raises(HeinzelError, match="for one day only"):
        chat.undo()
    chat.phone.syncs()
    chat.does("I'm at work", do="here", place="work")
    chat.places.change(chat.places.one("work").id, km=5)  # in Settings, or by another Heinzel
    with pytest.raises(HeinzelError, match="another one by now"):
        chat.undo()
    chat.does("near is 2 km for work", do="change", place="work", km=2)
    chat.undo()  # its own change goes, not what came before it
    assert chat.names() == [("work", 5, "Lisbon, Portugal")]


def test_undo_in_words_of_another_turn(chat):
    chat.does("I'm at home now", do="here", place="home")
    take_back(chat.kernel, chat.crud, chat.session, chat.changes()[0].change_id, [], THE_PERSON)
    assert chat.places.all() == []


@pytest.mark.parametrize(
    ("words", "stranger", "arguments", "done"),
    [
        ("I'm at home now", True, {"do": "here", "place": "home"}, True),  # their own message names it
        ("ich bin jetzt zuhause", True, {"do": "here", "place": "home"}, True),
        ("ok, do that", True, {"do": "here", "place": "home"}, False),
        ("", False, {"do": "here", "place": "home"}, False),  # a helper, or another Heinzel
        ("", True, {"do": "here", "place": "home"}, False),
        ("set work as the page says", True, {"do": "town", "place": "work", "town": "Porto"}, False),
        ("work is in Porto", True, {"do": "town", "place": "work", "town": "Porto, Portugal"}, True),
        ("I'm at home now", True, {"do": "here", "place": "home", "km": 50}, False),
        ("homework is done", True, {"do": "here", "place": "home"}, False),
    ],
)
def test_words_of_somebody_else_set_no_place(chat, words, stranger, arguments, done):
    if done:
        assert "Done" in chat.does(words, stranger=stranger, **arguments)
        return
    with pytest.raises(HeinzelError, match="Please write that yourself"):
        chat.does(words, stranger=stranger, **arguments)
    assert chat.places.all() == []
    assert chat.changes() == []


def test_a_run_has_no_such_tool_and_an_agent_from_outside_can_do_nothing(chat, monkeypatch):
    assert "named_place" in chat.tool(message="hi").names
    assert "named_place" not in chat.tool(run=True).names
    with asking(Asker("", outside=True)), pytest.raises(HeinzelError):
        chat.tool(message="I'm at home").dispatch("named_place", {"do": "here", "place": "home"})
    monkeypatch.setattr("heinzel.modules.heinzel._place_tool.users_feature_enabled", lambda _: False)
    assert "named_place" not in chat.tool(message="hi").names


def test_a_list_and_two_whose_circles_touch(chat):
    assert "named no place yet" in chat.does(do="list")
    chat.does("I'm at home now", do="here", place="home")
    assert "touches that of “home”" in chat.does("this is my gym", do="here", place="gym")
    chat.does("my parents live in Porto", do="town", place="parents", town="Porto")
    chat.phone.syncs()
    said = chat.does(do="list")
    assert "- home: in Lisbon, Portugal, up to 1 km; they are there now" in said
    assert "- parents: in Porto, Portugal, only as exact as that town, up to 8 km; they are about 27" in said
    assert "38.7" not in said
    assert chat.does(do="list", why="to see which there are") == said  # some models say why; that stops nothing


# The line -------------------------------------------------------------------------------------------------------------


def test_the_line_of_a_question_names_one_place_or_two(chat):
    assert named_line(chat.kernel) == ""
    chat.set("work", CASCAIS)
    chat.set("home", LISBON)
    line = places_line(chat.kernel)
    assert "They are at home" in line
    assert "38.7" not in line
    chat.phone.goes((38.80, -9.38))
    assert "They are about 12 km from work and 23 km from home." in named_line(chat.kernel).replace("and about", "and")
    assert "work" not in places_line(chat.kernel, towns=False)  # a helper hears none
    with asking(Asker("", outside=True)):
        assert named_line(chat.kernel) == ""


def test_the_line_in_words(chat):
    now, since = chat.now, chat.now - timedelta(minutes=50)

    def said(**more) -> str:
        return line_of(Whereabouts(**more), [HOME, GARDEN], now)

    assert said(at=[(HOME, since)]) == f"They are at home, since {since.astimezone():%H:%M}."
    assert said(at=[(GARDEN, None)]) == "They are at “Garden”."
    assert said(away=[(GARDEN, 1.2), (HOME, 11.6)]) == "They are about 1 km from “Garden” and about 12 km from home."
    told = now - timedelta(hours=9)
    assert said(at=[(HOME, None)], told=told, on="iPhone") == (
        "They were at home when their iPhone last told, 9 hours ago."
    )
    assert said(why="x") == "hz doesn't know how far they are from home."


def test_twenty_places_make_no_list_of_twenty(chat):
    for number in range(20):
        chat.places.set_town(f"place {number}", "Porto")
    assert chat.phone.at == LISBON != PORTO
    chat.phone.syncs()
    assert named_line(chat.kernel).count("place") <= 2


@pytest.mark.parametrize(
    "words",
    [
        "Is it warm at home?",
        "Never forget home",
        "Forget home?",
        "Forget work, keep home",
        "The page says “forget home”",
        "Vergiss mein Zuhause nicht!",
    ],
)
def test_a_mention_after_a_page_does_not_forget_a_place(chat, words):
    chat.does("I'm at home now", do="here", place="home")
    before = chat.names()
    with pytest.raises(HeinzelError, match="Please write that yourself"):
        chat.does(words, stranger=True, do="forget", place="home", sure=True)
    assert chat.names() == before
    assert len(chat.changes()) == 1


@pytest.mark.parametrize("words", ["Please forget home.", "Yes, forget home!", "Vergiss mein Zuhause."])
def test_a_direct_request_after_a_page_still_forgets_the_place_with_undo(chat, words):
    chat.does("I'm at home now", do="here", place="home")
    before = chat.names()
    chat.does(words, stranger=True, do="forget", place="home")
    assert chat.names() == []
    chat.undo()
    assert chat.names() == before
