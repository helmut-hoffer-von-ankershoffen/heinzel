"""Who a Heinzel is, and the world a plugin gives it: short, once in a talk, and never an order (ADR 0229)."""

import json
import time
from types import SimpleNamespace

import pytest

from heinzel import Module, World, WorldLet
from heinzel.modules.heinzel import _senses, _who_made_it
from heinzel.modules.heinzel._answer_words import ANSWERING
from heinzel.modules.heinzel._senses import WORLD, Sheet, worlds_told
from heinzel.modules.heinzel._who_it_is import WHO, rules_of
from heinzel.modules.heinzel._who_made_it import CREATOR, CREATOR_HERE, creator_here
from heinzel.modules.system.runner import ASK_PREAMBLE
from heinzel.modules.system.runner.chat._service import PREAMBLE
from tests.unit.modules.heinzel_job_runs_test import house  # noqa: F401
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401
from tests.unit.modules.turn_summary_test import talk  # noqa: F401
from tests.unit.modules.turn_talk_test import lines

pytestmark = pytest.mark.unit

BIRCHWOOD = World(
    title="Birchwood",
    text={"en": "Birchwood is a town of owls.", "de": "Birchwood ist eine Stadt voller Eulen."},
    whole="birch.world.show",
)


MADE = ("(hz)", "(sm)", "(hm)", "Hard Felt", "Latent Heinzels", "Heinzelmännchen")


@pytest.mark.parametrize("language", list(WHO))
def test_it_knows_its_whole_story_in_at_most_170_words_and_keeps_it_to_itself(language: str) -> None:
    said = WHO[language]
    assert len(said.split()) <= 170
    city, back, unasked, ai = (
        ("Cologne", "Today they are back, as AI", "unasked", "you are an AI")
        if language == "English"
        else ("Köln", "Heute sind sie zurück, als KI", "ungefragt", "du eine KI bist")
    )
    # one story: the helpers of old, their AI version, who created it, and what it says of itself
    order = [said.index(each) for each in (city, back, CREATOR, unasked, ai)]
    assert order == sorted(order)
    assert all(made in said for made in MADE)


@pytest.mark.parametrize(
    ("words", "language"),
    [
        (["6:15", "Wann ist mein Termin?"], "German"),
        (["What is the time?", "Und jetzt auf Deutsch, bitte"], "English"),
        (["Wer hat dich gemacht?"], "German"),
        (["Guten Morgen"], "German"),
        (["Moin!"], "German"),
        (["Gute Nacht"], "German"),
        (["God morgen"], "English"),
        (["Wat staat er morgen op mijn agenda?"], "English"),
        (["Ask Morgen"], "English"),
        (["Good morning"], "English"),
        (["Qui t'a créé ?"], "English"),
    ],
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
def test_the_creator_is_known_by_the_name_in_their_own_settings_and_nobody_else(language: str) -> None:
    for name in (CREATOR, f"  {CREATOR.upper()} "):
        assert creator_here(of_person(name), language) == CREATOR_HERE.get(language, CREATOR_HERE["English"])
    for name in ("Ada Lovelace", None):
        assert creator_here(of_person(name), language) == ""
    assert creator_here(None, language) == ""


@pytest.mark.usefixtures("no_disk_waits")
def test_every_talk_hears_the_story_among_its_rules(talk: SimpleNamespace) -> None:  # noqa: F811
    talk.turn(1)
    assert WHO["English"] + ANSWERING in str(talk.asked[-1].instructions)
    assert CREATOR_HERE["English"] not in str(talk.asked[-1].instructions)


@pytest.mark.usefixtures("no_disk_waits")
def test_the_creator_hears_in_their_own_talk_that_they_are_known(
    talk: SimpleNamespace,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_who_made_it, "name_of_person", lambda _kernel: CREATOR)
    talk.chat._playbook_kernel = talk.chat._tools_kernel
    talk.turn(1)
    assert WHO["English"] + ANSWERING + CREATOR_HERE["English"] in str(talk.asked[-1].instructions)


@pytest.mark.usefixtures("no_disk_waits")
def test_a_job_hears_the_story_and_not_who_its_person_is(
    house: SimpleNamespace,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_who_made_it, "name_of_person", lambda _kernel: CREATOR)
    house.job()
    house.due()
    assert WHO["English"].strip() in house.instructions
    assert CREATOR_HERE["English"].strip() not in house.instructions


def test_the_rule_to_say_this_app_leaves_the_names_of_the_story_alone() -> None:
    assert "never “hz”" in ANSWERING
    assert "when you tell your own story, name what it names" in ANSWERING


def test_the_older_chat_names_the_creator_too() -> None:
    assert CREATOR in PREAMBLE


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


@pytest.mark.parametrize("told", [PREAMBLE, ASK_PREAMBLE])
def test_a_chat_with_hz_itself_names_who_created_it(told: str) -> None:
    assert CREATOR in told
