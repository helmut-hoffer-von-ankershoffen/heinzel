"""A Heinzel makes files: letters, tables, charts, dates and pages, in versions, and only where it may."""

import io
import re
import threading
import time
import zipfile
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _make_fence
from heinzel.modules.heinzel._make_dates import Event, calendar_file
from heinzel.modules.heinzel._make_drawing import Chart, chart_svg, drawing_svg, web_page
from heinzel.modules.heinzel._make_sheet import as_csv, sheet_of
from heinzel.modules.heinzel._make_words import parts_of
from heinzel.modules.heinzel._space_record import STRANGER, Whose
from heinzel.modules.heinzel._thing_fence import pdf_text
from tests.unit.modules.heinzel_made_files_test import all_on, garden  # noqa: F401 - fixtures
from tests.unit.modules.heinzel_make_picture_test import Pip
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "all_on"), on_a_mac]

LETTER = """Mira Example
Lärchenweg 3
04109 Größenhain

# Kündigung

Sehr geehrte Frau Jäger-Öztürk,

zum *31. März 2027* kündige ich den Kellerraum.

| Was | Preis |
|---|--:|
| Regal | 40,00 € |
"""
NEW = {"name": "new.txt", "content": "hello"}
PARTY = "what,count,each,cost\nsausages,40,1.20,=B2*C2\nloaves,12,3.50,=B3*C3\ntotal,,,=ROUND(SUM(D2:D3),2)\n"


class Maker(Pip):
    """A chat whose Heinzel makes files."""

    def makes(self, text: str, *calls: dict[str, Any]) -> list[Any]:
        """One message, and what the tool answered to each call."""
        return self.does(text, "file_make", *calls)


@pytest.fixture
def pip(make_kernel) -> Maker:
    kernel = make_kernel(builtins=True)
    return Maker(kernel, kernel.resolve(CurrentUser))


def inside(raw: bytes, name: str) -> str:
    """One part of an Office file."""
    return zipfile.ZipFile(io.BytesIO(raw)).read(name).decode()


def test_a_letter_is_the_same_as_word_and_as_pdf_and_its_first_page_is_seen(pip):
    word, pdf = pip.makes(
        "A letter", {"name": "Brief.docx", "content": LETTER}, {"name": "Brief.pdf", "content": LETTER}
    )
    assert (word["is in"], word["pages"], pdf["pages"]) == ("Files/Brief.docx", 1, 1)
    assert len(pip.pictures) == 2
    said = re.sub(r"<[^>]+>", " ", inside(pip.there["Brief.docx"], "word/document.xml"))
    _, [page] = pdf_text(pip.there["Brief.pdf"])
    for words in ("Lärchenweg 3", "04109 Größenhain", "Frau Jäger-Öztürk", "31. März 2027", "40,00 €"):
        assert words in said
        assert words in page


def test_an_excel_table_calculates_and_the_csv_has_the_values(pip):
    excel, table = pip.makes(
        "As both", {"name": "party.xlsx", "content": PARTY}, {"name": "party.csv", "content": PARTY}
    )
    sheet = inside(pip.there["party.xlsx"], "xl/worksheets/sheet1.xml")
    assert "<f>B2*C2</f><v>48</v>" in sheet
    assert "<f>ROUND(SUM(D2:D3),2)</f><v>90</v>" in sheet
    assert '<c r="C2" s="2"><v>1.2</v></c>' in sheet
    assert pip.there["party.csv"].decode().splitlines()[-1] == "total,,,90.00"
    assert "D4 =ROUND(SUM(D2:D3),2) is 90.00" in excel["formulas"]
    assert table["rows"] == 4


@pytest.mark.parametrize(
    ("said", "shown"),
    [
        ("04109", "04109"), ("+49 30 1", "+49 30 1"), ("19%", "19%"), ("=1/4", "0.25"), ("=10%*5", "0.50"),
        ("=2^3+1", "9"), ('=IF(2>1,"yes","no")', "yes"), ("=-2+5", "3"), ("=AVERAGE(1,2,6)", "3"), ('="a"&2', "a2"),
        ("=ROUND(2.345,2)", "2.35"), ("2027-04-17", "2027-04-17"),
    ],
)  # fmt: skip
def test_what_a_cell_is(said, shown):
    assert as_csv(sheet_of(f"x\n{said}\n")).splitlines()[1] == shown


def test_a_day_is_a_day_and_a_comma_is_a_point_where_semicolons_part():
    cells = sheet_of("what;when;euro\nRegal;2027-04-17;12,50\n")
    assert cells[1][1].value == date(2027, 4, 17)
    assert cells[1][2].value == 12.5


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("=WEBSERVICE(A1)", "doesn't know WEBSERVICE"),
        ("='[other.xlsx]S'!A1", "can't read"),
        ("=A2+1", "round in a circle"),
        ("=1/0", "divides by nothing"),
        ("=cmd|' /C calc'!A0", "hz"),
        ("=SUM(1", "is missing"),
        ("=" + "(" * 5000, "formula"),
    ],
)
def test_a_formula_that_reaches_out_or_goes_wrong_is_told_with_its_place(said, why):
    with pytest.raises(HeinzelError, match=re.escape("The formula in A2")) as told:
        sheet_of(f"x\n{said}\n")
    assert why in str(told.value)


def test_dates_keep_their_time_on_the_clock_across_the_change_of_summer_time():
    days = [Event(title="Rehearsal", start=f"{day}T19:30", place="hall, 1") for day in ("2027-03-26", "2027-03-29")]
    raw, told = calendar_file(days, ZoneInfo("Europe/Berlin"))
    text = raw.decode()
    assert re.findall(r"DTSTART:(\S+)", text) == ["20270326T183000Z", "20270329T173000Z"]
    assert len(set(re.findall(r"UID:(\S+)", text))) == 2
    assert "LOCATION:hall\\, 1" in text
    assert "Friday 2027-03-26 19:30" in told[0]
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))


def test_an_hour_that_is_not_there_is_told():
    with pytest.raises(HeinzelError, match="clocks go forward"):
        calendar_file([Event(title="Night", start="2027-03-28T02:30")], ZoneInfo("Europe/Berlin"))


@pytest.mark.parametrize("kind", ["bar", "line", "pie"])
def test_a_chart_is_drawn_and_seen(pip, kind):
    chart = {"kind": kind, "title": "Rain", "labels": ["Jan", "Feb"], "series": [{"name": "mm", "values": [60, 45]}]}
    [said] = pip.makes("Draw it", {"name": "rain.png", "chart": chart})
    assert said["is in"] == "Files/rain.png"
    assert pip.there["rain.png"].startswith(b"\x89PNG")
    assert len(pip.pictures) == 1


def test_a_chart_whose_numbers_do_not_fit_is_told():
    with pytest.raises(HeinzelError, match="2 labels"):
        chart_svg(Chart.model_validate({"labels": ["a", "b"], "series": [{"values": [1]}]}))


EVIL = (
    '<svg viewBox="0 0 9 9" onload="x()"><script>1</script><foreignObject><b/></foreignObject><image href="http://e.v/a"/>'
    '<a href="javascript:1"><rect/></a><rect fill="url(http://e.v/b)" width="9" height="9"/><use href="http://e.v/c#d"/>'
    '<style>@import "http://e.v/d";</style><circle r="2" fill="url(#g)"/><animate attributeName="href" to="x"/></svg>'
)


def test_a_drawing_has_no_script_and_reaches_nothing():
    svg, gone, _ = drawing_svg(EVIL)
    assert not re.search(r"e\.v|script|onload|foreign|animate|<image", svg)
    assert "url(#g)" in svg
    assert "script" in gone


def test_a_drawing_may_begin_as_an_xml_file():
    svg, _, size = drawing_svg('<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"/>')
    assert svg.startswith("<svg")
    assert size == (9, 9)


@pytest.mark.parametrize("said", ['<!DOCTYPE s [<!ENTITY a "b">]><svg/>', "<p>no</p>", "<svg><g></svg>"])
def test_what_is_no_drawing_is_told(said):
    with pytest.raises(HeinzelError):
        drawing_svg(said)


def test_a_web_page_has_no_script_and_loads_nothing():
    page, gone = web_page(
        f"<html><head><base href='http://e.v'><link rel=stylesheet href='http://e.v/a.css'><style>b{{color:red;"
        f"background:u\\rl(http://e.v/x) ururl(a)l(http://e.v/y)}}</style></head>"
        f"<body onload=x><img src='http://e.v/i'><img srcset='http://e.v/i'>"
        f"<iframe src='http://e.v'></iframe><form action='http://e.v'><input></form><b style='background:url(http://e.v)'>"
        f"Grüße &lt;script&gt;</b><a href='javas&#99;ript:1'>a</a><a href='https://ok.example'>b</a>{EVIL}</body></html>",
        "Larch",
    )
    assert not re.search(r"(?i)e\.v|<script|onload|javascript|<form|<input|<base|<link|<iframe|srcset", page)
    assert "default-src 'none'" in page
    assert "Grüße &lt;script&gt;" in page
    assert 'href="https://ok.example"' in page
    assert "script" in gone


FAR = "https://evil.invalid/x"
LOADING = [
    f"background:image-set('{FAR}' 1x)",
    f"background:-webkit-image-set('{FAR}' 1x)",
    f"background:ur<l({FAR})",
    f"background:&#117;rl({FAR})",
    f"background:u\\72l({FAR})",
    f"background:u\\rl({FAR})",
    f"background:ururl(a)l({FAR})",
    f"background:ur/**/l({FAR})",
    f"background:image('{FAR}')",
    f"background:src('{FAR}')",
    f"--far:'{FAR}'",
    "--far:'//evil.invalid/x'",
]
SHEETS = [
    *(f"p{{color:red;{each}}}" for each in LOADING),
    f"@im<port '{FAR}';",
    f"@import '{FAR}';",
    f"@im@import 'a';port '{FAR}';",
]


def rule_is_first(page: str) -> bool:
    """The rule for the browser counts only in the head, and only for what comes after it."""
    begins = re.compile(
        r'<!DOCTYPE html>\n<html[^<>]*><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
    )
    return bool(begins.match(page)) and page.count("<head>") == page.count("<body") == page.count("<html") == 1


@pytest.mark.parametrize("sheet", SHEETS)
def test_no_style_of_a_page_or_a_drawing_reaches_out(sheet):
    for said in (f"<style>{sheet}</style><p>x", f"<svg><style>{sheet}</style></svg><p>x", f"<p>x<style>{sheet}"):
        page, gone = web_page(said, "Larch")
        assert "evil.invalid" not in page
        assert rule_is_first(page)
        assert gone
    svg, gone, _ = drawing_svg(f'<svg viewBox="0 0 9 9"><style>{sheet.replace("<", "&lt;")}</style></svg>')
    assert "evil.invalid" not in svg
    assert gone


@pytest.mark.parametrize("style", LOADING)
def test_no_style_of_a_single_part_reaches_out(style):
    page, _ = web_page(f'<body style="{style}"><p style="{style}">x</p><svg><g mask="{style[11:]}"/></svg>', "Larch")
    assert "evil.invalid" not in page
    said = style.replace("<", "&lt;")
    svg, _, _ = drawing_svg(f'<svg viewBox="0 0 9 9" style="{said}"><g style="{said}"/><g mask="{said[11:]}"/></svg>')
    assert "evil.invalid" not in svg


@pytest.mark.parametrize(
    "said",
    [
        "<html><!-- <head> --><body><p>x</p></body></html>",
        "<!-- <html><head> --><p>x</p>",
        "<html><template><head></head></template><body><p>x</p></body></html>",
        "<html><body><p>x</p><head></head></body></html>",
        "<html><head><title>a</title></head><body><p>x</p></body></html>",
        "<header>a</header><p>x</p>",
        "<p>x</p>",
        "",
    ],
)
def test_the_rule_for_the_browser_is_always_the_first_thing_in_the_head(said):
    page, _ = web_page(said, "Larch")
    assert rule_is_first(page)
    assert page.index("Content-Security-Policy") < page.index("<body")
    assert ("<p>x</p>" in page) == bool(said)


def test_a_page_keeps_its_look():
    page, gone = web_page(
        "<html lang='de' class='wide'><head><title>Lärche &amp; Birke</title><meta name=viewport content='width=9'>"
        "<style>@import url(https://fonts.example/a?w=1;2&d=swap);\n/* http://a.b */ ul>li::before{content:'\\2022 '}"
        "@media (max-width:9px){p{fill:url(#g);color:red}}</style></head>"
        "<body class='plain' style='margin:0'><h1>Hallo</h1><p title='see https://a.example'>x</p></body></html>",
        "other",
    )
    assert "<title>Lärche &amp; Birke</title>" in page
    assert '<html lang="de" class="wide">' in page
    assert '<body class="plain" style="margin:0"><h1>Hallo</h1><p title="see https://a.example">x</p></body>' in page
    assert "ul>li::before{content:'•'}@media (max-width:9px){p{fill:url(#g);color:red}}</style>" in page
    assert "fonts.example" not in page
    assert "swap" not in page
    assert gone == ["style that loads something"]


def test_a_long_or_deep_text_is_answered_soon():
    began = time.monotonic()
    many = 100_000
    web_page(f"<style>{'ur' * many}url(a){'l(a)' * many}</style>", "Larch")
    web_page(f"<style>{'/*' * many}{'@import' * many}</style>", "Larch")
    web_page(f"<style>p{{fill:url({' ' * many}x)}}</style>", "Larch")
    drawing_svg(f'<svg viewBox="0 0 9 9">{"<a/>" * many}</svg>')
    assert time.monotonic() - began < 10
    with pytest.raises(HeinzelError, match="deep"):
        drawing_svg(f'<svg viewBox="0 0 9 9">{"<g>" * 20_000}{"</g>" * 20_000}</svg>')
    with pytest.raises(HeinzelError):
        drawing_svg(f'<svg viewBox="0 0 {"9" * 400} {"9" * 400}"/>')


@pytest.mark.parametrize("kind", ["bar", "line", "pie"])
@pytest.mark.parametrize("values", [[1e308, -1e308], [1e-320], [5e-324, 0], [1e16]])
def test_numbers_no_chart_can_show_are_told(kind, values):
    with pytest.raises(HeinzelError):
        chart_svg(Chart(kind=kind, labels=["a"] * len(values), series=[{"values": values}]))


def test_small_numbers_are_not_said_as_nothing():
    svg = chart_svg(Chart(labels=["a", "b"], series=[{"values": [0.004, 0.025]}]))
    assert ">0.004<" in svg
    assert ">0.025<" in svg


def test_a_third_version_and_back_to_the_first(pip):
    [first] = pip.makes("Pack", {"name": "packing.txt", "content": "tent\nstove\ntorch"})
    [second] = pip.makes("Rope", {"file": first["file"], "replace": [{"old": "torch", "new": "torch\nrope"}]})
    [third] = pip.makes("No stove", {"file": "packing.txt", "content": "tent\ntorch\nrope"})
    assert [each["version"] for each in (first, second, third)] == [1, 2, 3]
    [back] = pip.makes("As it was", {"file": "packing.txt", "back_to": 1})
    assert back["is again"] == "version 1"
    assert pip.there == {"packing.txt": b"tent\nstove\ntorch\n"}
    [no] = pip.makes("Further", {"file": "packing.txt", "back_to": 9})
    assert "has no version 9" in no


def test_words_that_are_not_there_once_change_nothing(pip):
    [made] = pip.makes("Pack", {"name": "packing.txt", "content": "tent\ntent"})
    twice, never = pip.makes(
        "Change",
        {"file": made["file"], "replace": [{"old": "tent", "new": "x"}]},
        {"file": made["file"], "replace": [{"old": "boat", "new": "x"}]},
    )
    assert "there 2 times" in twice
    assert "is not in the file" in never
    assert pip.there["packing.txt"] == b"tent\ntent\n"


def test_a_new_file_does_not_take_the_place_of_another(pip):
    (pip.files / "list.txt").write_text("the old list\n")
    [said] = pip.makes("A list", {"name": "list.txt", "content": "plum"})
    assert said["is in"] == "Files/list 2.txt"
    assert pip.there["list.txt"] == b"the old list\n"


def test_a_file_somebody_else_changed_in_the_meantime_is_not_overwritten(pip):
    from heinzel.modules.heinzel._make_place import Places

    [made] = pip.makes("A list", {"name": "list.txt", "content": "plum"})
    seen = Places.source

    def slow(self: Places, *asked: str) -> Any:
        found = seen(self, *asked)
        (pip.files / "list.txt").write_text("Nele was faster\n")
        return found

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Places, "source", slow)
        [no] = pip.makes("Pear", {"file": made["file"], "content": "pear"})
    assert "else" in no or "changed" in no
    assert pip.there == {"list.txt": b"Nele was faster\n"}


def test_two_files_at_the_same_time_do_not_mix(pip):
    from heinzel.modules.heinzel._commands import Commands
    from heinzel.modules.heinzel._space_record import Whose

    record = Commands(pip.kernel, pip.crud, pip.session).record()
    threads = [
        threading.Thread(
            target=record.placed,
            args=("same.txt", bytes([65 + n]) * 9000, Whose(pip.session, "", "x")),
            kwargs={"outside": 0},
        )
        for n in range(4)
    ]
    for each in threads:
        each.start()
    for each in threads:
        each.join()
    assert len(pip.there) == 4
    assert all(len(set(raw)) == 1 and len(raw) == 9000 for raw in pip.there.values())


@pytest.mark.parametrize(
    ("wish", "name"),
    [
        ("Offer 3/4 May.txt", "Offer 3-4 May.txt"),
        ("🎉 Party.txt", "🎉 Party.txt"),
        ("plan", "plan.txt"),
        ("a.b plan.txt", "a.b plan.txt"),
    ],
)
def test_a_name_with_a_slash_or_an_emoji_lies_directly_in_files(pip, wish, name):
    pip.makes("Make it", {"name": wish, "content": "pear"})
    assert list(pip.there) == [name]


def test_a_kind_hz_does_not_make_is_told_with_those_it_makes(pip):
    [no] = pip.makes("A film", {"name": "film.mp4", "content": "x"})
    assert ".xlsx" in no
    assert not pip.there


def test_a_folder_that_was_not_given_takes_nothing_and_one_to_change_does(pip, garden):  # noqa: F811
    [no] = pip.makes("There", {"name": "hello.txt", "content": "hello", "folder": str(garden)})
    assert "has not given you" in no
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)
    [yes] = pip.makes("There", {"name": "hello.txt", "content": "hello", "folder": "Garden"})
    assert yes["is in"] == "Garden/hello.txt"
    [plan] = pip.makes("Tulips", {"file": "Garden", "path": "plan.txt", "replace": [{"old": "roses", "new": "tulips"}]})
    assert plan["is in"] == "Garden/plan.txt"
    assert (garden / "plan.txt").read_text() == "tulips\n"


@pytest.mark.parametrize("given", [False, True])
def test_a_strangers_words_keep_their_mark_and_close_the_given_folder(pip, garden, given):  # noqa: F811
    with pip.user.local("web-session"):
        pip.journal.give(str(garden), change=True)
        record = pip.commands.record(garden if given else None)
        record.placed("page.txt", b"larch and more", Whose(pip.session, "", "a page"), outside=STRANGER)
        assert record.mark_of("page.txt") == STRANGER
    where = {"file": "Garden", "path": "page.txt"} if given else {"file": "page.txt"}
    swap = {"replace": [{"old": "larch", "new": "birch"}]}
    [copy, there] = pip.makes(
        "Birch", {**where, **swap, "name": "copy.txt", "folder": "Files"}, NEW | {"folder": "Garden"}
    )
    assert "After a stranger's words" in there
    assert not (garden / "new.txt").exists()
    if not given:  # the result holds the same words, so it has the same mark
        with pip.user.local("web-session"):
            assert pip.commands.record().mark_of(copy["is in"].removeprefix("Files/")) == STRANGER


def test_a_long_text_runs_over_pages_and_every_word_is_there():
    raw, pages = _make_fence.pdf_file(parts_of("\n\n".join(f"Paragraph {n} " + "word " * 60 for n in range(60))))
    _, texts = pdf_text(raw)
    assert pages == len(texts) > 3
    assert all(f"Paragraph {n} " in " ".join(texts).replace("\n", " ") for n in range(60))
