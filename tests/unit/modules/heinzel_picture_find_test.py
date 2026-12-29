"""Pictures are found on Wikipedia, on Wikimedia Commons and on pages, and drawn anew by hz (ADR 0257)."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from heinzel.modules.heinzel import _page_fetch
from heinzel.modules.heinzel import _picture_find as finding
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._picture_find import Finder, Missing, Picture, Wanted, kind_of
from heinzel.modules.heinzel._picture_pause import ALL, Pauses
from heinzel.modules.heinzel._picture_text import Placed, finds_one, in_words, named_in_text, reference, with_sources
from tests.unit.modules.heinzel_thing_fence_test import WEBP, with_notes
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac, png

pytestmark = pytest.mark.unit

PNG = png(400, 300)
FILES = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab"
PAGES = "https://commons.wikimedia.org/wiki"


def file_of(name: str, **more: str | int) -> dict:
    """What the public interface says of a file."""
    about = {"Artist": "<a href='x'>Ada</a>", "LicenseShortName": "CC BY 4.0", "ImageDescription": f"A <b>{name}</b>"}
    info = {
        "mime": "image/jpeg",
        "width": 4000,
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

    def picture(raw: bytes, kind: str, longest: int) -> fence.Picture:
        given.append((raw, kind, longest))
        return fence.Picture(b"\xff\xd8" + raw[:4], 400, 300, 1)

    monkeypatch.setattr(finding.fence, "picture", picture)
    return given


@pytest.fixture(autouse=True)
def nobody_is_left_alone():
    """The pauses are those of the whole process."""
    ALL._until.clear()
    yield
    ALL._until.clear()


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


def test_a_narrow_file_is_taken_smaller_without_another_question_for_its_original_is_soon_refused(web):
    original = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Lark1.jpg"
    web.commons = [file_of("Lark1", width=800, thumburl=f"{original}?a", url=f"{original}?b")]
    [lark] = Finder(web).find([Wanted("Lark")])
    assert lark.said.address == "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Lark1.jpg/500px-Lark1.jpg"
    assert original not in web.asked
    assert sum("commons.wikimedia.org/w/api.php" in each for each in web.asked) == 1


class Time:
    """A clock that goes on only while somebody waits."""

    def __init__(self) -> None:
        self.now, self.waited = 0.0, []

    def __call__(self) -> float:
        return self.now

    def wait(self, seconds: float) -> None:
        self.waited.append(seconds)
        self.now += seconds


def finder(web, time: Time, pauses: Pauses | None = None) -> Finder:
    return Finder(web, clock=time, wait=time.wait, pauses=pauses or Pauses(time))


def test_a_host_that_says_less_often_is_asked_again_and_every_picture_is_had(web):
    refused = dict[str, int]()

    def busy(address: str, room) -> Brought:
        if "api.php" not in address and refused.setdefault(address, 0) < 2:
            refused[address] += 1
            return Brought(address, _page_fetch._CLOSED[429])
        return web(address, room)

    time = Time()
    found = finder(busy, time).find([Wanted("Robin"), Wanted("Wren")])
    assert [type(each) for each in found] == [Picture, Picture]
    assert time.now >= 2.0


def test_a_long_wait_holds_for_every_thread_and_for_the_next_answer(web):
    time, tried = Time(), []

    def busy(address: str, _room) -> Brought:
        tried.append(address)
        return Brought(address, _page_fetch._CLOSED[429], wait=48.0)

    pauses = Pauses(time)
    found = finder(busy, time, pauses).find([Wanted(f"Lark {n}", many=2) for n in range(10)])
    assert len(tried) == 1
    assert time.waited == []
    assert {each.why for each in found} == {finding._BUSY}
    finder(busy, time, pauses).find([Wanted("Robin")])  # another answer, a moment later
    assert len(tried) == 1
    time.now += 48.0
    assert isinstance(finder(web, time, pauses).find([Wanted("Robin")])[0], Picture)


def test_a_short_wait_is_kept_as_the_host_says_it(web):
    time, refused = Time(), []

    def busy(address: str, room) -> Brought:
        if not refused:
            refused.append(address)
            return Brought(address, _page_fetch._CLOSED[429], wait=9.0)
        return web(address, room)

    assert isinstance(finder(busy, time).find([Wanted("Robin")])[0], Picture)
    assert time.waited == [9.0]


class Towns(MadeWeb):
    """A web of towns: each article begins with a flag, and has old maps, arms and photos in it."""

    def __init__(self) -> None:
        super().__init__()
        self.commons, self.items, self.inside, self.lead = [], {}, {}, "Flag of {}.svg"
        self.allowed, self.rooms = 1000, []

    def __call__(self, address: str, room) -> Brought:
        if "/w/api.php" in address:
            self.rooms.append(room)
            if len(self.rooms) > self.allowed:
                return Brought(address, _page_fetch._CLOSED[429], wait=48.0)
        return super().__call__(address, room)

    def answers(self, host: str, said: dict[str, str]) -> dict:
        if "gsrsearch" in said:
            return {"pages": self.commons if host == "commons.wikimedia.org" else []}
        titles = said["titles"].split("|")
        assert len(titles) <= 50
        if said["prop"] == "imageinfo":
            return {"pages": [self.about(each) for each in titles]}
        if said["prop"] == "images":
            assert host == "de.wikipedia.org"
            return {"pages": [{"title": each, "images": self.names(each)} for each in titles]}
        if host == "www.wikidata.org":
            return {"pages": [{"title": each, "pageimage": self.items[each]} for each in titles if each in self.items]}
        return {
            "pages": [
                {
                    "title": each,
                    "pageimage": self.lead.format(each),
                    "pageprops": {"wikibase_item": f"Q{number}"},
                }
                for number, each in enumerate(titles, 1)
            ]
        }

    def names(self, town: str) -> list[dict]:
        return [{"title": f"Datei:{each}"} for each in self.inside.get(town, [])]

    @staticmethod
    def about(title: str) -> dict:
        name = title.removeprefix("File:")
        mime = {"svg": "image/svg+xml", "png": "image/png"}.get(name.rpartition(".")[2], "image/jpeg")
        thumb = f"{FILES}/{name}/1280px-{name}"
        return file_of("x", mime=mime, thumburl=thumb, descriptionurl=f"{PAGES}/File:{name}") | {"title": title}


@pytest.fixture
def towns():
    return Towns()


def names_of(found) -> list[str]:
    return [each.said.file for each in found]


def test_a_town_gives_its_photo_and_not_its_flag(towns):
    towns.items = {"Q1": "Skyline.jpg"}
    towns.inside = {
        "Köln": ["Aachen.jpg", "Köln 1411.jpg", "Köln.svg", "Wappen Köln.jpg", "Kölner Dom.jpg"],
        "Ulm": ["Someone.jpg", "Wappen Ulm.png"],
    }
    koeln, dom, ulm = Finder(towns, language="de").find([Wanted("Köln", many=2), Wanted("Ulm")])
    assert names_of([koeln, dom]) == ["Skyline.jpg", "Kölner Dom.jpg"]
    # Nothing in its article is a photo of it, so it is the flag, and hz knows that it is one.
    assert (ulm.said.file, ulm.said.drawing) == ("Flag of Ulm.svg", True)
    assert not koeln.said.drawing


def test_a_photo_in_the_article_goes_before_its_flag_also_when_wikidata_has_none(towns):
    towns.inside = {"Ulm": ["Ulmer Münster.jpg"]}
    assert names_of(Finder(towns, language="de").find([Wanted("Ulm")])) == ["Ulmer Münster.jpg"]
    assert names_of(Finder(towns, language="de").find([Wanted("Ulm", many=2)])[:2]) == [
        "Ulmer Münster.jpg",
        "Flag of Ulm.svg",
    ]


def test_a_photo_taken_only_by_its_name_is_a_guess_and_one_wikidata_names_is_none(towns):
    towns.inside = {"Portugal": ["Someone Portugal.jpg"]}
    [someone] = Finder(towns, language="de").find([Wanted("Portugal")])
    assert (someone.said.file, someone.said.guess) == ("Someone Portugal.jpg", True)
    towns.items = {"Q1": "Coast.jpg"}
    coast, someone = Finder(towns, language="de").find([Wanted("Portugal", many=2)])
    assert (coast.said.file, coast.said.guess) == ("Coast.jpg", False)
    assert someone.said.guess


def test_whoever_asks_for_the_flag_gets_the_flag(towns):
    towns.items, towns.lead = {"Q1": "Skyline.jpg"}, "Flagge Ulm.svg"
    assert names_of(Finder(towns, language="de").find([Wanted("Flagge Ulm")])) == ["Flagge Ulm.svg"]
    assert not any("wikidata" in each for each in towns.asked)


def test_two_photos_of_ten_towns_and_then_five_more_need_few_questions(towns):
    first = [f"Town{letter}" for letter in "abcdefghij"]
    more = [f"Village{letter}" for letter in "abcde"]
    towns.inside = {each: [f"{each} {n}.jpg" for n in range(9)] for each in (*first, *more)}
    towns.allowed, time = 20, Time()
    pauses = Pauses(time)
    found = finder_de(towns, time, pauses).find([Wanted(each, many=2) for each in first])
    found += finder_de(towns, time, pauses).find([Wanted(each) for each in more])
    assert [type(each) for each in found] == [Picture] * 25
    assert not any(each.said.drawing for each in found)
    assert len(towns.rooms) <= 12
    assert time.waited == []


def finder_de(web, time: Time, pauses: Pauses) -> Finder:
    return Finder(web, language="de", clock=time, wait=time.wait, pauses=pauses)


def test_wikimedia_hears_which_program_asks_and_no_other_site_does(towns):
    rooms = {}

    def noted(address: str, room) -> Brought:
        rooms[urlsplit(address).hostname] = room.agent
        return towns(address, room)

    Finder(noted, language="de").find([Wanted("Ulm"), Wanted("a larch", "https://larch.org/a.jpg")])
    assert rooms.pop("larch.org") == "Heinzel/1"
    assert set(rooms.values()) == {"Heinzel/1 (https://heinzel.team/)"}


def test_a_search_that_does_not_work_is_not_there_is_none_and_the_article_gives_more(web):
    inside = [{"title": f"File:{each}"} for each in ("Sign.png", "Nest.jpg", "Wren in song.jpg")]
    answers = web.answers
    web.answers = lambda host, said: (
        {"pages": [{"title": "Wren", "images": inside}]} if said["prop"] == "images" else answers(host, said)
    )

    def broken(address: str, room) -> Brought:
        if "gsrsearch" in address:
            return Brought(address, body=b'{"error": {"code": "cirrussearch-too-busy-error"}}')
        return web(address, room)

    *had, missing, lark = Finder(broken).find([Wanted("Wren", many=5), Wanted("Lark")])
    assert [each.said.source.rpartition(":")[2] for each in had] == ["Wren.jpg", "Wren in song.jpg", "Nest.jpg"]
    down = "the search of Wikipedia and Wikimedia Commons does not work right now"
    assert (missing.why, missing.lacks) == (down, 2)
    assert lark == Missing(Wanted("Lark"), down)


def test_a_wikipedia_that_does_not_answer_is_not_there_is_none():
    [robin] = Finder(lambda address, _: Brought(address, "it did not answer")).find([Wanted("Robin")])
    assert "does not answer right now" in robin.why


@pytest.mark.parametrize(
    ("page", "many"),
    [
        ("https://en.wikipedia.org/wiki/Wren", 3),
        ("https://en.wikipedia.org/wiki/Swift", 1),
        ("https://commons.wikimedia.org/wiki/File:Wren.jpg", 3),
        ("https://larch.org/a", 2),
    ],
)
def test_the_words_beside_an_address_go_nowhere_when_only_the_address_was_let_out(web, page, many):
    web.pages["https://larch.org/a"] = Brought("https://larch.org/a", media="text/html", body=b"<p>none</p>")
    found = Finder(web).find([Wanted("Otto Mayer has cancer", page, many)], by_name_too=False)
    assert web.asked
    assert not any("otto" in each.casefold() or "cancer" in each.casefold() for each in web.asked)
    assert {each.wanted.of for each in found} == {"Otto Mayer has cancer"}  # the answer still names it so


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


@pytest.mark.parametrize(
    "title",
    ["'https://other.net'", "(https://other.net)", '"https://other.net \\" x"', '"a\nb https://other.net"', "x y"],
)
def test_no_way_to_write_a_title_names_another_source(title):
    text = f"See ![x](picture:f-abcdef/1x1 {title}) there"
    made = with_sources(text, {"f-abcdef": ROBIN})
    assert "other.net" not in made
    assert made in {'See ![x](picture:f-abcdef/1280x640 "https://larch.org/a") there', "See x there"}
    nested = with_sources(f"![a [b]](picture:f-abcdef/1x1 {title.replace(chr(10), ' ')})", {"f-abcdef": ROBIN})
    assert "picture:" not in nested


def test_an_address_of_a_picture_below_its_words_is_taken_away():
    made = with_sources("![x][1]\n\n[1]: picture:f-abcdef/1x1 'https://other.net'\nEnd", {"f-abcdef": ROBIN})
    assert made == "![x][1]\n\n\nEnd"


@pytest.mark.parametrize(
    "way",
    ["pict&#117;re:", "pict&#x75;re:", "picture\\:", "PICTURE:", "picture&colon;", "&#80;icture:"],
)
def test_no_odd_way_to_write_the_address_names_another_source(way):
    odd = f"{way}f-abcdef/1x1 'https://other.net'"
    assert with_sources(f"See ![x]({odd}) there", {"f-abcdef": ROBIN}) == "See x there"
    assert finds_one(odd)
    for before in ("", "> ", "- ", "> 1. "):
        made = with_sources(f"![x][1]\n\n{before}[1]: {odd}\nEnd", {"f-abcdef": ROBIN})
        assert made == "![x][1]\n\n\nEnd"


@pytest.mark.parametrize("label", ["a\\]b", "a\nb", "a\\\nb"])
def test_a_name_of_an_address_with_a_bracket_or_a_break_names_no_other_source(label):
    odd = f"[{label}]: picture:f-abcdef/1x1 'https://other.net'"
    for before in ("", "> "):
        assert with_sources(f"![x][{label}]\n\n{before}{odd}\nEnd", {"f-abcdef": ROBIN}).endswith("\n\n\nEnd")


def test_many_open_brackets_on_a_line_take_no_time():
    text = "![" * 16_000 + " picture:"
    began = time.process_time()
    assert with_sources(text, {"f-abcdef": ROBIN}) == text
    assert time.process_time() - began < 3


def test_what_only_looks_like_it_stays():
    text = "A [picture](https://larch.org/picture:1), ![x](https://larch.org/PICTURE.png) and [1]: a picture: nice"
    assert with_sources(text, {"f-abcdef": ROBIN}) == text
