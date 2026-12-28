"""Pictures are found on Wikipedia, on Wikimedia Commons and on pages, and drawn anew by hz (ADR 0257)."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from heinzel.modules.heinzel import _picture_find as finding
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._picture_find import Finder, Missing, Picture, Wanted, kind_of
from heinzel.modules.heinzel._picture_text import Placed, in_words, named_in_text, reference, with_sources
from tests.unit.modules.heinzel_thing_fence_test import WEBP, with_notes
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac, png

pytestmark = pytest.mark.unit

PNG = png(400, 300)
FILES = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab"
PAGES = "https://commons.wikimedia.org/wiki"


def file_of(name: str, **more: str) -> dict:
    """What the public interface says of a file."""
    about = {"Artist": "<a href='x'>Ada</a>", "LicenseShortName": "CC BY 4.0", "ImageDescription": f"A <b>{name}</b>"}
    info = {
        "mime": "image/jpeg",
        "thumburl": f"{FILES}/{name}.jpg/1280px-{name}.jpg?utm_source=x",
        "descriptionurl": f"{PAGES}/File:{name}.jpg",
        "extmetadata": {key: {"value": value} for key, value in about.items()},
    }
    return {"title": f"File:{name}.jpg", "imageinfo": [info | more]}


class MadeWeb:
    """A made-up web: Wikipedia knows a robin and a wren, Commons has more, and every picture is the same."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.pages: dict[str, Brought] = {}
        self.commons = [file_of("Lark1"), file_of("Lark2"), file_of("Lark3")]

    def __call__(self, address: str, _room) -> Brought:
        self.asked.append(address)
        if (page := self.pages.get(address)) is not None:
            return page
        parts = urlsplit(address)
        if parts.path == "/w/api.php":
            said = {key: each[0] for key, each in parse_qs(parts.query).items()}
            return Brought(address, body=json.dumps({"query": self.answers(parts.hostname, said)}).encode())
        return Brought(address, media="image/jpeg", body=PNG)

    def answers(self, host: str, said: dict[str, str]) -> dict:
        if said["prop"] == "imageinfo":
            if host == "commons.wikimedia.org":
                return {"pages": self.commons}
            return {"pages": [file_of(each.removeprefix("File:")[:-4]) for each in said["titles"].split("|")]}
        if "gsrsearch" in said:
            return {"pages": [{"title": "List of birds", "pageimage": "Eagle.jpg", "index": 1}]}
        return {
            "normalized": [{"from": "robin", "to": "Robin"}],
            "redirects": [{"from": "Robin", "to": "European robin"}],
            "pages": [
                {"title": "European robin", "pageimage": "Robin.jpg"},
                {"title": "Wren", "pageimage": "Wren.jpg"},
                {"title": "Swift", "pageimage": "Swift.jpg", "pageprops": {"disambiguation": ""}},
            ],
        }


@pytest.fixture(autouse=True)
def drawn(monkeypatch):
    """The fence as a Mac has it, for a test that is not about it; what it was given."""
    given = []

    def picture(raw: bytes, kind: str, edge: int) -> fence.Picture:
        given.append((raw, kind, edge))
        return fence.Picture(b"\xff\xd8" + raw[:4], 400, 300, 1)

    monkeypatch.setattr(finding.fence, "picture", picture)
    return given


@pytest.fixture
def web():
    return MadeWeb()


def test_names_are_asked_for_together_and_each_picture_says_where_it_is_from(web):
    robin, wren = Finder(web).find([Wanted("robin"), Wanted("Wren")])
    assert (robin.said.source, robin.said.by, robin.said.licence) == (f"{PAGES}/File:Robin.jpg", "Ada", "CC BY 4.0")
    assert robin.said.words == "European robin: A Robin"
    assert wren.wanted.of == "Wren"
    assert len(web.asked) == 4  # one question for the articles, one for the files, and the two pictures
    assert not any("utm_" in each for each in web.asked)


def test_an_article_that_only_mentions_it_shows_something_else_and_commons_is_asked(web):
    [lark] = Finder(web).find([Wanted("Lark")])
    assert lark.said.source == f"{PAGES}/File:Lark1.jpg"
    web.commons = []
    [none] = Finder(web).find([Wanted("Swift")])
    assert none == Missing(Wanted("Swift"), "there is no picture of it on Wikipedia or Wikimedia Commons")


def test_several_of_one_thing_are_different_ones(web):
    found = Finder(web).find([Wanted("Wren", many=3)])
    assert [each.said.source.rpartition(":")[2] for each in found] == ["Wren.jpg", "Lark1.jpg", "Lark2.jpg"]


def test_a_link_to_a_file_or_an_article_is_asked_for_there(web):
    file, article = f"{FILES}/Oak_tree.jpg/800px-Oak_tree.jpg", "https://de.m.wikipedia.org/wiki/Wren"
    oak, wren = Finder(web).find([Wanted("oak", file), Wanted("wren", article)])
    assert (oak.said.source, wren.said.source) == (f"{PAGES}/File:Oak tree.jpg", f"{PAGES}/File:Wren.jpg")
    assert any(each.startswith("https://de.wikipedia.org/w/api.php") for each in web.asked)
    assert file not in web.asked


def test_a_page_gives_the_picture_it_names_for_itself(web):
    page = (
        '<title>Larches</title><meta property="og:image" content="/big.jpg?a=1&amp;b=2">'
        '<img src="/logo.png"><figure><img src="/two.jpg" width="900"><figcaption>Two larches</figcaption></figure>'
    )
    web.pages["https://larch.org/a"] = Brought("https://larch.org/a", media="text/html", body=page.encode())
    one, two = Finder(web).find([Wanted("a larch", "https://larch.org/a", 2)])
    assert (one.said.address, one.said.source) == ("https://larch.org/big.jpg?a=1&b=2", "https://larch.org/a")
    assert (one.said.words, two.said.words) == ("Larches", "Two larches")


def test_a_page_without_one_is_looked_for_by_name_only_when_nothing_private_was_read(web):
    web.pages["https://larch.org/a"] = Brought("https://larch.org/a", "it can't be found")
    wanted = [Wanted("Wren", "https://larch.org/a")]
    assert isinstance(Finder(web).find(wanted)[0], Picture)
    web.asked.clear()
    assert Finder(web).find(wanted, by_name_too=False) == [Missing(wanted[0], "it can't be found")]
    assert web.asked == ["https://larch.org/a"]


def test_a_picture_is_told_by_its_bytes_and_a_drawing_that_is_a_program_is_none(web, drawn):
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    for number, body in enumerate((svg, b"<html>no</html>", b"MZ")):
        address = f"https://larch.org/{number}.png"
        web.pages[address] = Brought(address, media="image/png", body=body)
        assert isinstance(Finder(web).find([Wanted("x", address)], by_name_too=False)[0], Missing)
    assert drawn == []
    assert [kind_of(each) for each in (PNG, WEBP, b"GIF89a", b"\0\0\0\x1cftypavif", b"\xff\xd8\xff\xe0", svg)] == [
        "png",
        "webp",
        "gif",
        "avif",
        "jpeg",
        None,
    ]


def test_it_ends_when_it_takes_too_long(web):
    times = iter([0.0, *[finding.SECONDS + 1] * 50])
    [found] = Finder(web, clock=lambda: next(times)).find([Wanted("Wren", "https://larch.org/a")], by_name_too=False)
    assert found.why == "it took too long"
    assert web.asked == []


def test_an_answer_of_the_interface_that_is_none_finds_nothing(web):
    def broken(address: str, _room) -> Brought:
        return Brought(address, body=b"[1]" if "commons" in address else b"{")

    assert isinstance(Finder(broken).find([Wanted("Wren")])[0], Missing)
    web.commons = [file_of("Lark1", descriptionurl="https://evil.net/x"), file_of("Song", mime="audio/ogg")]
    assert isinstance(Finder(web).find([Wanted("Lark")])[0], Missing)


@on_a_mac
def test_the_fence_draws_it_anew_without_the_place_where_it_was_taken(monkeypatch):
    monkeypatch.undo()
    first = fence.picture(png(1600, 900), "png", 1600).jpeg
    noted = with_notes(first)
    [found] = Finder(lambda address, _: Brought(address, body=noted)).find([Wanted("x", "https://larch.org/a.jpg")])
    assert (found.width, found.height) == (1280, 720)
    assert b"GPSLatitude" in noted
    assert b"GPSLatitude" not in found.jpeg


# In the words of an answer --------------------------------------------------------------------------------------------

ROBIN = Placed(1280, 640, "https://larch.org/a")


def test_the_answer_says_where_each_picture_is_from_and_drops_what_hz_does_not_have():
    line = reference("Robin [the bird]", "f-abcdef", ROBIN)
    assert line == "![Robin the bird](picture:f-abcdef/1280x640)"
    text = f"- {line}\n- [![x](picture:f-abcdeg/9x9)](https://evil.net)\n- ![spy](https://evil.net/a.png)\n![cut](pict"
    made = with_sources(text, {"f-abcdef": ROBIN})
    assert made.split("\n") == [
        '- ![Robin the bird](picture:f-abcdef/1280x640 "https://larch.org/a")',
        "- x",
        "- ![spy](https://evil.net/a.png)",
        "",
    ]
    assert with_sources(made, {"f-abcdef": ROBIN}) == made
    assert named_in_text(text) == ["f-abcdef", "f-abcdeg"]
    assert in_words(made).startswith("- Robin the bird (https://larch.org/a)\n")
