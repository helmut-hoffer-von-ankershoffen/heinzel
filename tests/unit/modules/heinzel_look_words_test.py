"""What a Heinzel is told of its look is what the person sees: hz's words and the drawing, held together (ADR 0220)."""

import re
from pathlib import Path

import pytest

from heinzel import HeinzelError, Module, Theme
from heinzel.kernel import DEFAULT_THEME
from heinzel.modules.heinzel import _look_now
from heinzel.modules.heinzel._look_now import dress_of, last_dress
from heinzel.modules.heinzel._look_words import (
    BY_AGE,
    CARRIED,
    HAIR_SHADES,
    USUAL,
    Dress,
    known_words,
    look_words,
    looks,
    name_of,
    new_in,
    whole_look,
)
from heinzel.modules.heinzel._session_models import HeinzelAppearance

pytestmark = pytest.mark.unit
DRAWING = Path("web/src/components/heinzel.ts").read_text(encoding="utf-8")


def _colour(name: str) -> str:
    """A colour that the drawing gives a name of its own, such as `const BOOTS`."""
    found = re.search(rf'^const {name} = "(#[0-9A-F]{{6}})";', DRAWING, re.MULTILINE)
    assert found, f"heinzel.ts has no {name}: say in `_look_words` what it draws now"
    return found[1]


def _table(name: str) -> dict[str, str]:
    """The colours of one of its tables, for the hair the first of each row."""
    found = re.search(
        rf"^(?:export )?const {name}\b[^=]*= \{{(.*?)\}}(?: as const)?;$", DRAWING, re.MULTILINE | re.DOTALL
    )
    assert found, name
    rows = re.findall(r'"?([\w-]+)"?: (?:\{ hair: )?"(#[0-9A-F]{6})"', found[1])
    return {value: colour for value, colour in rows if value not in {"brow", "light"}}


# The words and the drawing --------------------------------------------------------------------------------------------


def test_what_nobody_chose_has_the_name_of_what_is_drawn():
    """A red hat and brown trousers: whoever draws them otherwise finds here that a Heinzel has to know it too."""
    assert "palette?.hat ?? HATS.red" in DRAWING
    assert "palette?.shirt ?? SHIRTS.green" in DRAWING
    assert "trousers ? CLOTHES[trousers] : TROUSERS, boots ? CLOTHES[boots] : BOOTS" in DRAWING
    for default in ('hat_kind = "pointed"', 'hair_style = "short"', 'pattern = "plain"', 'age = "grown"'):
        assert default in DRAWING
    assert 'build = "regular"' in DRAWING
    drawn = {"hat": "red", "shirt": "green", "hat_kind": "pointed", "hair_style": "short", "pattern": "plain"}
    drawn |= {"trousers": name_of(_colour("TROUSERS")), "boots": name_of(_colour("BOOTS"))}
    assert drawn == USUAL
    assert (USUAL["trousers"], USUAL["boots"]) == ("brown", "dark brown")
    assert (HeinzelAppearance().age, HeinzelAppearance().build) == ("grown", "regular")


def test_hair_and_beard_that_come_with_an_age_are_the_drawn_ones():
    found = re.search(r"^const BY_AGE\b[^=]*= \{(.*?)^\};$", DRAWING, re.MULTILINE | re.DOTALL)
    assert found
    rows = re.findall(r'(\w+): \{ tip: (null|-?\d+), hair: "(#\w+)".*beard: "(\w+)" \}', found[1])
    assert {age: (name_of(hair, HAIR_SHADES), beard) for age, _, hair, beard in rows} == BY_AGE
    assert [age for age, tip, _, _ in rows if tip == "null"] == ["baby"]  # the only one that never has a hat


@pytest.mark.parametrize(
    ("table", "parts"), [("HATS", ("hat",)), ("SHIRTS", ("shirt",)), ("CLOTHES", ("trousers", "boots")), ("HAIRS", ())]
)
def test_each_colour_is_called_what_the_drawing_shows(table, parts):
    drawn = _table(table)
    assert drawn
    for value, colour in drawn.items():
        shades = HAIR_SHADES if table == "HAIRS" else None
        named = name_of(colour, shades) if shades else name_of(colour)
        assert named == value or colour == "#B5532F"  # rust on a hat is red-brown on a shirt
        for part in parts:
            assert value in looks()[part]


def test_what_it_carries_has_its_drawn_colours():
    named = {"umbrella": "CANOPY_COLOUR", "sunglasses": "LENS", "glasses": "FRAME", "scarf": "SCARF"}
    assert {what: name_of(_colour(const)) for what, const in named.items()} | {"feather": "green"} == CARRIED
    assert "[HATS.green, HATS.teal].some((each) => each === hat) ? BUCKLE : HATS.green" in DRAWING
    assert (_colour("BELT"), _colour("BUCKLE")) == ("#5D3A1A", "#F2B233")  # brown, with a golden one


# All of a look --------------------------------------------------------------------------------------------------------


def test_every_part_is_named_with_what_is_seen_and_a_star_where_nobody_chose():
    assert whole_look(HeinzelAppearance()) == (
        "a red pointed hat*, short light brown hair*, a short light brown beard*, a green shirt without a pattern*, "
        "a brown belt with a golden buckle, brown trousers*, dark brown boots*, grown up*, neither slim nor round*, "
        "nothing else on or in hand (* the usual: nobody chose it)"
    )


def test_what_somebody_chose_has_no_star():
    look = HeinzelAppearance(
        age="old", build="round", hat="green", hat_kind="straw", hair="black", hair_style="braids", shirt="blue"
    )
    look = look.model_copy(update={"beard": "none", "pattern": "dots", "trousers": "slate", "boots": "red"})
    look = look.model_copy(update={"accessories": ["umbrella", "glasses", "feather"]})
    assert whole_look(look) == (
        "a straw hat with a green band, black braids, no beard, a blue dotted shirt, a brown belt with a golden "
        "buckle, grey trousers, red boots, old, round, a blue umbrella, glasses with black rims, a golden feather"
    )
    assert whole_look(HeinzelAppearance(), brief=True) == (
        "a red pointed hat, short light brown hair, a short light brown beard, a green shirt without a pattern, "
        "brown trousers, dark brown boots, grown up"
    )


def test_a_baby_has_no_hat_and_no_beard_whatever_was_chosen():
    said = whole_look(HeinzelAppearance(age="baby", hat="blue", beard="long"))
    assert said.startswith("no hat because a baby wears none, short blond hair*, no beard, ")
    assert "blue" not in said


# What is different ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("new", "english", "german"),
    [
        ({"hat": "blue"}, "a blue hat", "Mütze in Blau"),
        ({"hat": "blue", "hat_kind": "top-hat"}, "a blue top hat", "Zylinder in Blau"),
        ({"hat_kind": "none"}, "no hat on", "ohne Hut"),
        ({"hair": "black", "hair_style": "braids"}, "black braids", "schwarze Zöpfe"),
        ({"shirt": "rose", "pattern": "checks"}, "a pink checked shirt", "kariertes Hemd in Rosa"),
        ({"accessories": ["scarf"]}, "a scarf", "Schal"),
        ({"age": "old"}, "old, white hair, a long beard", "alt, weißes Haar, langer Bart"),
        ({"hat": "red"}, "a red hat", "Mütze in Rot"),  # chosen now, and it looks the same
        ({"hat_kind": "none", "hat": "blue"}, "no hat on, a blue hat (not seen while no hat is on)", None),
    ],
)
def test_a_change_is_told_as_somebody_sees_it(new, english, german):
    was, look = HeinzelAppearance(), HeinzelAppearance(**new)
    assert look_words(look, was) == english
    assert german is None or look_words(look, was, "German") == german
    assert look_words(was, look)  # and back
    assert look_words(was, was) == ""


def test_the_words_on_the_undo_button_know_every_look_a_change_can_name():
    """A change is kept in English, and the button speaks German too: it finds each part again by its words."""
    base = HeinzelAppearance()
    for part, values in looks().items():
        for value in values:
            for beside in (
                {},
                {"hat": "purple"},
                {"hat_kind": "none"},
                {"age": "baby"},
                {"hair": "grey", "pattern": "dots"},
            ):
                look = HeinzelAppearance.model_validate(base.model_dump() | beside | {part: value})
                for said in (look_words(look, base), look_words(base, look)):
                    assert [each for each in said.split(", ") if each and each not in known_words()] == []


# A theme --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("colour", "name"),
    [
        *(("#1A2F6B", "dark blue"), ("#fff", "white"), ("#000", "black"), ("#FFCC00", "yellow"), ("#C62828", "red")),
        *(
            ("#2E7D32", "dark green"),
            ("#6A1B9A", "purple"),
            ("#795548", "brown"),
            ("#F06292", "rose"),
            ("#9E9E9E", "slate"),
        ),
    ],
)
def test_a_colour_of_a_theme_is_called_by_the_nearest_name(colour, name):
    assert name_of(colour) == name


def test_a_theme_dresses_what_nobody_chose_and_says_what_it_draws_itself():
    dress = Dress({"hat": "#1A2F6B", "scarf": "#FFFFFF"}, frozenset({"hat-grown", "outfit-old"}), snow=True)
    said = whole_look(HeinzelAppearance(), dress)
    assert "a dark blue pointed hat* with snow on it (the app's theme draws a picture of its own over it), " in said
    assert "a white scarf with light stripes that the app's theme puts on" in said
    assert "draws clothes" not in said
    assert "draws clothes of its own over shirt and trousers" in whole_look(HeinzelAppearance(age="old"), dress)
    assert whole_look(HeinzelAppearance(hat="red"), dress).startswith("a red pointed hat with snow on it")


def test_a_red_hat_is_new_where_the_theme_draws_a_blue_one():
    today = HeinzelAppearance()
    assert new_in(today, {"hat": "red"}) == {}
    assert new_in(today, {"hat": "red"}, Dress({"hat": "#1A2F6B"})) == {"hat": "red"}
    assert new_in(today, {"hat": "blue"}, Dress({"hat": "#1F88E0"})) == {"hat": "blue"}  # nearly, but not the same


def test_the_theme_in_force_is_the_one_the_app_shows(make_kernel, monkeypatch):
    monkeypatch.setattr(_look_now, "_last", {})
    winter = Module("winter", "A made-up theme.")
    look = {"palette": {"hat": "#1A2F6B"}, "decorations": ["snow"]}
    winter.theme(Theme.model_validate(DEFAULT_THEME.model_dump() | {"name": "winter", "title": "W", "heinzel": look}))
    kernel = make_kernel(builtins=True, winter=winter)
    monkeypatch.delenv("HZ_SYSTEM_THEME__NAME", raising=False)
    assert dress_of(kernel) is None  # it is there, and nobody picked it
    monkeypatch.setenv("HZ_SYSTEM_THEME__NAME", "winter")
    assert dress_of(kernel) == Dress({"hat": "#1a2f6b"}, frozenset(), snow=True) == last_dress()
    assert dress_of(None) is None


# A theme that dresses them -------------------------------------------------------------------------------------------


def test_the_scarf_of_a_theme_is_not_said_to_come_or_go():
    snow, bare, scarf = Dress(snow=True), HeinzelAppearance(), HeinzelAppearance(accessories=["scarf"])
    assert look_words(scarf, bare, dress=snow) == "a scarf (the app's theme puts one on anyway)"
    assert look_words(bare, scarf, dress=snow) == "without a scarf of its own (the app's theme still puts one on)"
    assert look_words(bare, scarf, "German", snow).startswith("ohne eigenen Schal (das Theme")
    for off in ({"accessories": {"scarf": False}}, {"scarf": False}):
        with pytest.raises(HeinzelError, match=r"theme puts it on every Heinzel.*Settings, under Appearance"):
            new_in(bare, off, snow)
        assert new_in(bare, off) == {}
    assert new_in(bare, {"accessories": {"scarf": False}, "hat": "blue"}, snow) == {"hat": "blue"}


def test_what_lies_under_a_picture_of_the_theme_is_said_so():
    costume = Dress(layers=frozenset({"hat-grown", "outfit-grown"}))
    under, was = "(under what the app's theme draws)", HeinzelAppearance()
    new = HeinzelAppearance(trousers="black", hat="blue", shirt="blue", boots="red")
    assert look_words(new, was, dress=costume) == (
        f"a blue hat {under}, a blue shirt {under}, black trousers {under}, red boots"
    )
    assert "Hose in Schwarz (unter dem Bild aus dem Theme der App)" in look_words(new, was, "German", costume)
    old = {"age": "old"}  # the theme has no picture for this age
    assert under not in look_words(new.model_copy(update=old), was.model_copy(update=old), dress=costume)
    straw = was.model_copy(update={"hat_kind": "straw"})
    assert look_words(straw, was, dress=costume) == "a straw hat"  # the theme's hat is drawn on a pointed one


@pytest.mark.parametrize("dress", [Dress(snow=True), Dress(layers=frozenset({"hat-grown", "outfit-grown"}))])
def test_the_undo_button_knows_the_words_about_a_theme(dress):
    new = HeinzelAppearance(hat="teal", shirt="rose", pattern="dots", trousers="black", accessories=["scarf"])
    for one, other in ((new, HeinzelAppearance()), (HeinzelAppearance(), new)):
        assert all(each in known_words() for each in look_words(one, other, dress=dress).split(", "))
