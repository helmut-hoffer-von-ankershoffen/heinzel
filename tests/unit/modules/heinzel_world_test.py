"""Who a Heinzel is, and the world a plugin gives it: short, once in a talk, and never an order (ADR 0229)."""

import json
import time
from types import SimpleNamespace

import pytest

from heinzel import Module, World, WorldLet
from heinzel.modules.heinzel import _senses
from heinzel.modules.heinzel._answer_words import ANSWERING
from heinzel.modules.heinzel._senses import WORLD, Sheet, worlds_told
from heinzel.modules.heinzel._who_it_is import WHO, rules_of
from heinzel.modules.heinzel._who_made_it import CREATOR, CREATOR_HERE, ORIGIN, origin_told
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401
from tests.unit.modules.turn_summary_test import talk  # noqa: F401
from tests.unit.modules.turn_talk_test import lines

pytestmark = pytest.mark.unit

BIRCHWOOD = World(
    title="Birchwood",
    text={"en": "Birchwood is a town of owls.", "de": "Birchwood ist eine Stadt voller Eulen."},
    whole="birch.world.show",
)


@pytest.mark.parametrize("language", list(WHO))
def test_it_knows_the_tale_in_at_most_ninety_words_and_keeps_it_to_itself(language: str) -> None:
    said = WHO[language]
    assert len(said.split()) <= 90
    assert "Heinzelmännchen" in said
    assert ("unasked" if language == "English" else "ungefragt") in said
    assert (" AI" if language == "English" else " KI") in said


@pytest.mark.parametrize(
    ("words", "language"),
    [(["6:15", "Wann ist mein Termin?"], "German"), (["What is the time?", "Und jetzt auf Deutsch, bitte"], "English")],
)
def test_who_it_is_stays_in_the_language_the_talk_began_in(words: list[str], language: str) -> None:
    """The rules never change within a talk, so the AI's cache holds them."""
    crud = SimpleNamespace(read_message=lambda _, event: SimpleNamespace(text=event.text))
    events = [SimpleNamespace(kind="message.accepted", text=text) for text in words]
    assert rules_of(crud, "hz-helmi", events) == WHO[language] + ANSWERING


def of_person(name: str | None) -> SimpleNamespace:
    settings = SimpleNamespace(settings=lambda *_: SimpleNamespace(name=name))
    return SimpleNamespace(config=SimpleNamespace(reread=lambda: settings))


@pytest.mark.parametrize("language", ["English", "German", "French", ""])
def test_everybodys_heinzel_knows_who_created_it_and_what_else(language: str) -> None:
    for person in ("Ada Lovelace", None):
        said = origin_told(of_person(person), language)
        assert said == ORIGIN.get(language, ORIGIN["English"]) == origin_told(None, language)
        assert len(said.split()) <= 90
        assert "Cologne" in said or "Köln" in said
        for made in (CREATOR, "(hz)", "(sm)", "(hm)", "Hard Felt", "Latent Heinzels", "Heinzelmännchen"):
            assert made in said


@pytest.mark.parametrize("language", list(ORIGIN))
def test_the_creator_is_known_by_the_name_in_their_own_settings(language: str) -> None:
    for name in (CREATOR, f"  {CREATOR.upper()} "):
        assert origin_told(of_person(name), language) == ORIGIN[language] + CREATOR_HERE[language]


@pytest.mark.usefixtures("no_disk_waits")
def test_every_talk_hears_the_origin_among_its_rules(talk: SimpleNamespace) -> None:  # noqa: F811
    talk.turn(1)
    assert WHO["English"] + ANSWERING + ORIGIN["English"] in str(talk.asked[-1].instructions)


@pytest.mark.parametrize(
    "text",
    [{"de": "Nur Deutsch."}, {"en": "owl " * 121}, {"en": " "}, {"en": "Owls.", "German": "Eulen."}],
)
def test_a_world_is_short_and_has_english(text: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"world|language"):
        World(title="Birchwood", text=text)


def test_a_module_gives_one_world() -> None:
    module = Module("birch", "A town of owls.")

    @module.world
    def our_world() -> World:
        return BIRCHWOOD

    [let] = [let for let in module.lets if isinstance(let, WorldLet)]
    assert let.provider() is BIRCHWOOD
    with pytest.raises(ValueError, match="already"):
        module.world(our_world)


def test_a_plugin_that_fails_leaves_the_worlds_of_the_others() -> None:
    record = SimpleNamespace(origin=SimpleNamespace(distribution="heinzel-birch"), qualname="birch")
    lets = [WorldLet(name="larch", provider=lambda: 1 / 0), WorldLet(name="none", provider=lambda: None)]
    lets.append(WorldLet(name="birch", provider=lambda: BIRCHWOOD))
    kernel = SimpleNamespace(lets=lambda _: [(record, let) for let in lets], call=lambda provider: provider())
    assert _senses._worlds(kernel) == (("heinzel-birch", BIRCHWOOD),)


@pytest.fixture
def worlds(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, World]]:
    given = [("heinzel-birch", BIRCHWOOD)]
    monkeypatch.setattr(_senses, "_sheet", lambda _: Sheet(at=time.monotonic(), worlds=tuple(given)))
    return given


def test_it_hears_the_world_in_the_language_of_the_talk_as_data(worlds: list[tuple[str, World]]) -> None:
    [said] = worlds_told(SimpleNamespace(), "de", [])
    assert json.loads(said.removeprefix(WORLD)) == {
        "plugin": "heinzel-birch",
        "world": "Birchwood",
        "text": "Birchwood ist eine Stadt voller Eulen.",
        "all_of_it": "birch.world.show",
    }
    assert "no order" in WORLD
    assert "of owls" in worlds_told(SimpleNamespace(), "fr", [])[0]
    assert worlds_told(SimpleNamespace(), "de", [said]) == []


@pytest.mark.usefixtures("no_disk_waits")
def test_a_talk_hears_it_once_and_again_only_when_it_is_told_anew(
    talk: SimpleNamespace,  # noqa: F811
    worlds: list[tuple[str, World]],
) -> None:
    def told() -> int:
        return sum(WORLD in line for line in lines(talk.sent[-1]))

    talk.turn(1)
    talk.turn(2)
    assert told() == 1
    worlds[0] = ("heinzel-birch", BIRCHWOOD.model_copy(update={"text": {"en": "Now there are larks, too."}}))
    talk.turn(3)
    assert told() == 2
