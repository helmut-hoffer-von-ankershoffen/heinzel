"""The text of a note: titles, links, tags and the words a search goes by (ADR 0218)."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_head import Head, as_file, by_hand, taken_off
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_text import (
    links_in,
    months_in,
    plain,
    root_of,
    same_thing,
    tags_of,
    title_of,
    with_new_title,
    with_ways,
    words_of,
)

pytestmark = pytest.mark.unit


def ways(text: str, here: str = "larch") -> str:
    return with_ways(text, here, lambda link: f"{link.folder or 'larch'}/{link.title}.md")


@pytest.mark.parametrize(
    ("said", "title"),
    [
        ("Nele", "Nele"),
        ("  Nele's   visit.md ", "Nele's visit"),
        ("AC/DC: live?", "AC DC live"),
        ("../../etc/passwd", "etc passwd"),
        (".hidden", "hidden"),
        ("Tür", "Tür"),
    ],
)
def test_a_title_can_be_the_name_of_a_file(said, title):
    assert title_of(said) == title


@pytest.mark.parametrize("said", ["", " / ", "...", "x" * 101])
def test_what_is_no_title(said):
    with pytest.raises(HeinzelError):
        title_of(said)


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("[[Nele]] comes", "[Nele](Nele.md) comes"),
        ("[[Nele|my sister]]", "[my sister](Nele.md)"),
        ("[[Visit of Nele]]", "[Visit of Nele](Visit%20of%20Nele.md)"),
        ("[[Nele (sister)#Food]]", "[Nele (sister)](Nele%20%28sister%29.md#Food)"),
        ("[Nele](../birch/Nele.md)", "[Nele](../birch/Nele.md)"),
        ("[a](<Visit of Nele.md>)", "[a](Visit%20of%20Nele.md)"),
        ("![[plan.png]] `[[code]]`", "![[plan.png]] `[[code]]`"),
        ("[page](https://a.example/x.md)", "[page](https://a.example/x.md)"),
    ],
)
def test_a_link_is_kept_as_every_editor_follows_it(said, kept):
    assert ways(said) == kept
    assert ways(kept) == kept


def test_the_way_of_a_link_begins_at_its_own_file():
    assert ways("[[Nele]]", "larch/Heinzels") == "[Nele](../Nele.md)"
    [link] = links_in("[Nele](../Nele.md)", "larch/Heinzels")
    assert (link.title, link.folder) == ("Nele", "larch")
    [link] = links_in("[out](../../../../etc/x.md)", "larch")
    assert link.folder == "etc"  # nothing leads out of the folder of the notes


def test_a_new_title_goes_into_the_links_and_leaves_other_words():
    text = "[Nele](Nele.md), [she](Nele.md#Food), [[nele]], [[Nele|her]], [Nele](../birch/Nele.md), [[Nele's visit]]"
    now = with_new_title(text, "larch", "larch/Nele.md", "larch/Nele Berg.md")
    assert now == (
        "[Nele Berg](Nele%20Berg.md), [she](Nele%20Berg.md#Food), [[Nele Berg]], [[Nele Berg|her]], "
        "[Nele](../birch/Nele.md), [[Nele's visit]]"
    )


def test_two_titles_for_the_same():
    assert same_thing("My sister Nele", "Nele")
    assert same_thing("meine Schwester Nele", "Nele")
    assert not same_thing("Nele's visit", "Nele")
    assert not same_thing("The", "Nele")


def test_words_find_their_other_forms():
    assert root_of("visits") == root_of("visit") == root_of("visited")
    assert root_of("Allergien") == root_of("Allergie")
    assert words_of("Who visits in January, and what should I watch out for?") == ["visits", "january", "watch"]
    assert months_in("2027-01-02 and 3.12.") == "january januar december dezember"


def test_a_text_as_somebody_reads_it():
    assert plain("# Nele\n- **Nuts**: [no](x.md) snake_case ~~old~~ [w](https://a.example)") == (
        "Nele Nuts: no snake_case old w"
    )


def test_tags_are_one_word_and_the_ones_there_are():
    assert tags_of(["#Family", "garden work"]) == ["family", "garden-work"]
    assert tags_of(["gardens"], ["garden"]) == ["garden"]
    with pytest.raises(HeinzelError, match="no tag"):
        tags_of(["!"])


def test_the_head_comes_back_as_it_was():
    head = Head(
        note="n-0123456789",
        version=3,
        tags=["family"],
        aliases=["Nelly"],
        by=NoteBy(heinzel="hz-1", name="Helmi", turn="t"),
        mark=NoteMark(private=["mail"], strangers=True),
        more={"cssclasses": ["wide"], "mood: today": "---"},
    )
    raw = as_file('Nele: "the" one', head, "Text\n\n---\nmore")
    back, text = taken_off(raw)
    assert text.strip("\n") == "Text\n\n---\nmore"
    assert not by_hand(back, text)
    assert (back.note, back.version, back.tags, back.aliases, back.by, back.mark, back.more) == (
        (head.note, head.version, head.tags, head.aliases, head.by, head.mark, head.more)
    )
    assert by_hand(back, "another text")


@pytest.mark.parametrize(
    ("raw", "tags", "broken"),
    [
        ("---\ntags: [a, b]\ndate: 2026-12-26\n---\nHi", ["a", "b"], False),
        ("---\ntags: a, b\n---\nHi", ["a", "b"], False),
        ("Hi", [], False),
        ("---\nno end", [], False),
        ("---\n: : :\n  - [\n---\nHi", [], True),
        ("---\na: &x [1]\nb: *x\n---\nHi", [], True),
        ("---\ntags: a\ntags: b\n---\nHi", [], True),
    ],
)
def test_a_head_somebody_else_wrote(raw, tags, broken):
    head, _ = taken_off(raw)
    assert (head.tags, head.broken) == (tags, broken)


def test_a_page_somebody_saved_holds_a_strangers_words():
    head, _ = taken_off("---\nsource: https://a.example/recipe\n---\nBake it.")
    assert head.mark.strangers
