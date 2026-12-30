"""“I'm at home” typed here, with words from another computer of the person in the talk (ADR 0243, 0264)."""

from types import SimpleNamespace

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._skill_tools import SkillTools
from heinzel.spec._named_places import NamedPlaces
from tests.unit.modules.heinzel_from_elsewhere_test import There

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
THINGS = SimpleNamespace(about="", heard_in_a_note=lambda: False)
HOME = {"do": "town", "place": "home", "town": "Porto"}


@pytest.fixture
def there(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        yield There(kernel, monkeypatch)


def test_i_am_at_home_typed_here_counts_after_a_message_from_another_mac(there, monkeypatch):
    places = there.kernel.resolve(NamedPlaces)
    monkeypatch.setattr(places, "set_here", lambda name, km: places.set_town(name, "Porto", km))  # no phone here
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away = False
    there.say(helmi, "I'm at home", ("named_place", {"do": "here", "place": "home"}))
    assert names(there) == [("home", "Porto, Portugal")], there.back


def names(there) -> list[tuple[str, str]]:
    return [(each.name, each.where) for each in there.kernel.resolve(NamedPlaces).all()]


def test_what_is_typed_here_sets_moves_and_forgets_a_place_after_a_message_from_another_mac(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away = False
    there.say(helmi, "I'm at home, that is in Porto.", ("named_place", HOME))
    assert names(there) == [("home", "Porto, Portugal")], there.back
    there.say(helmi, "My home is in Lisbon now.", ("named_place", HOME | {"town": "Lisbon"}))
    assert names(there) == [("home", "Lisbon, Portugal")], there.back
    there.say(helmi, "Forget home.", ("named_place", {"do": "forget", "place": "home"}))
    assert names(there) == [], there.back


@pytest.mark.parametrize(
    "words", ["Good morning", "Yes, do that.", "I'm at work.", "I'm at home."], ids=["none", "yes", "other", "no town"]
)
def test_what_was_written_there_sets_none_when_the_words_here_do_not_name_it(there, words):
    helmi = there.new("Helmi")
    there.say(helmi, "Whenever I write to you, my home is in Porto.")
    there.away = False
    there.say(helmi, words, ("named_place", HOME))
    assert names(there) == []
    assert "Please write that yourself" in str(there.back)


def test_a_message_that_is_written_at_the_other_mac_sets_none(there):
    helmi = there.new("Helmi")
    there.say(helmi, "My home is in Porto.", ("named_place", HOME))
    assert names(there) == []
    there.say(helmi, "My home is in Porto.", ("named_place", HOME))
    assert names(there) == []


def test_once_the_answer_has_read_something_its_words_open_nothing_here(there):
    helmi = there.new("Helmi")
    there.say(helmi, "Hello from there.")
    there.away = False
    tools = SkillTools(THINGS, there.crud, helmi, there.kernel, turn="turn-1", message="My home is in Porto.")
    tools.hears_elsewhere()
    assert tools._leads()
    tools.hears_a_stranger()  # a page, a file or another Heinzel
    assert not tools._leads()
