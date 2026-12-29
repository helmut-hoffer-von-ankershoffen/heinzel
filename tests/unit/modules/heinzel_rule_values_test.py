"""One value out of a Markdown, CSV, YAML or JSON file, and out of an answer, for a rule (ADR 0264)."""

import json
from datetime import date

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_formats import Markdown, as_data, as_text
from heinzel.modules.heinzel._rule_values import (
    NothingThereError,
    number_of,
    refuse_unlike,
    texts_of,
    value_of,
    wanted,
)

pytestmark = pytest.mark.unit

TODAY = date(2027, 1, 20)
SPENT = (
    "date,category,amount,shop\n"
    "2026-12-30,eating out,99,Tasca\n"
    '2027-01-03,eating out,"1,250.50",Tasca\n'
    "2027-01-20,books,20,\n"
    "2027-01-20,Eating Out,9.5,Café\n"
)
GERMAN = "Datum;Kategorie;Betrag\n30.12.2026;Essen;99,00\n03.01.2027;Essen;1.250,50 €\n20.01.2027;Bücher;1.250\n"
TODO = """---
status: blocked
due: 2027-02-01
owner: {name: Greta}
---
# Todo

- [ ] one
- [x] two
* [ ] three

```
- [ ] in code
# Not a heading
```

## Out #
1. [X] four
 - [ ] five

| what | cost |
|------|-----:|
| tent | 120  |
| a \\| b | 30 |

## Next
Nothing here yet.
"""
BUILDS = {"builds": [{"state": "failed", "n": 3}, {"state": "ok", "n": 4, "by": None}], "ok": True, "of": {"a": 1}}


def value(text: str | object, ending: str = "csv", **spec):
    data = as_data(text, ending) if isinstance(text, str) else text
    return value_of(data, wanted(spec)[0], TODAY)


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        ({"way": "amount", "take": "sum"}, 1379),
        ({"way": "amount", "take": "sum", "where": {"date": "$month"}}, 1280),
        ({"way": "amount", "take": "sum", "where": {"date": "$today"}}, 29.5),
        ({"way": "amount", "take": "sum", "where": {"date": "$year", "category": "eating out"}}, 1260),
        ({"way": "Amount", "take": "max"}, 1250.5),
        ({"way": "amount", "take": "min"}, 9.5),
        ({"way": "amount", "take": "average", "where": {"date": "$today"}}, 14.75),
        ({"way": "amount", "take": "first"}, "99"),
        ({"way": "shop", "take": "last"}, "Café"),
        ({"way": "shop", "take": "count"}, 3),
        ({"take": "count"}, 4),
        ({"take": "count", "where": {"category": "travel"}}, 0),
        ({"way": "amount", "take": "sum", "where": {"category": "travel"}}, 0),
        ({"way": [-1, "category"]}, "Eating Out"),
        ({"way": "amount", "where": {"category": "books"}}, "20"),
        ({"way": "category", "where": {"amount": 20}}, "books"),
    ],
)
def test_a_csv_gives_one_value_of_the_rows_that_fit(spec, said):
    assert value(SPENT, **spec) == said


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        ({"way": "Betrag", "take": "sum"}, 2599.5),
        ({"way": "Betrag", "take": "sum", "where": {"Datum": "$month"}}, 2500.5),
        ({"way": "Betrag", "take": "last"}, 1250),
        ({"take": "count", "where": {"Betrag": 1250.5}}, 1),
    ],
)
def test_behind_a_semicolon_the_comma_is_the_decimal_sign(spec, said):
    assert value(GERMAN, **spec) == said


@pytest.mark.parametrize(
    ("cell", "comma", "number"),
    [
        ("12", False, 12),
        ("-3.5", False, -3.5),
        ("1,234", False, 1234),
        ("1,234.56", False, 1234.56),
        ("1.234,56", False, 1234.56),
        ("3,5", False, 3.5),
        ("1.234", True, 1234),
        ("1.5", True, 1.5),
        ("€ 12.30", False, 12.3),
        ("12 EUR", False, 12),
        ("40 %", False, 40),
        ("", False, None),
        ("twelve", False, None),
        ("1e999", False, None),
        ("nan", False, None),
        ("9" * 500, False, None),
        (True, False, None),
        (float("inf"), False, None),
    ],
)
def test_a_number_is_read_as_a_person_writes_it_and_nothing_else_is_one(cell, comma, number):
    assert number_of(cell, comma=comma) == number


@pytest.mark.parametrize(
    ("text", "spec", "why"),
    [
        (SPENT, {"way": "price", "take": "sum"}, "date, category, amount, shop"),
        (SPENT, {"way": "amount"}, "Say in take"),
        (SPENT, {"take": "sum"}, "name a column"),
        (SPENT, {"way": [0]}, "whole row"),
        (SPENT, {}, "table with 4 rows"),
        (SPENT, {"way": "amount", "take": "count", "where": {"place": "x"}}, "There are"),
    ],
)
def test_a_way_that_leads_to_nothing_names_what_is_there(text, spec, why):
    with pytest.raises(NothingThereError, match=why):
        value(text, **spec)


@pytest.mark.parametrize(
    ("text", "spec", "why"),
    [
        ("a,b\n1,2\n3", {"way": "a", "take": "sum"}, "last row is half written"),
        ('a,b\n1,"2\n', {"way": "a", "take": "sum"}, "a quote is open"),
        ("a,b\n1,2,3\n", {"way": "a", "take": "sum"}, "more cells"),
        ("a,b\n1,x\n2,3\n", {"way": "b", "take": "sum"}, "entry 1 is no number"),
        ("a,b\n", {"way": "b", "take": "max"}, "nothing in it fits"),
        ("", {"take": "count"}, "empty"),
        ("d,b\n2027-01-01,1\nsoon,2\n", {"take": "count", "where": {"d": "$month"}}, "row 2 is no day"),
        ("d,b\n01/02/2027,1\n", {"take": "count", "where": {"d": "$month"}}, "in two ways"),
    ],
)
def test_what_is_not_surely_a_value_is_none_and_never_a_little_less(text, spec, why):
    with pytest.raises(HeinzelError, match=why) as refused:
        value(text, **spec)
    assert not isinstance(refused.value, NothingThereError)


def test_days_are_read_as_one_file_writes_them():
    rows = "d,b\n01/20/2027,1\n01/02/2027,2\n12/31/2026,4\n,8\n"
    assert value(rows, way="b", take="sum", where={"d": "$month"}) == 3
    moments = "d,b\n2027-01-20T10:00:00,1\n2027-01,2\n2026-12-31,4\n"
    assert value(moments, way="b", take="sum", where={"d": "$month"}) == 3


def test_a_text_in_the_code_of_windows_and_one_that_is_none():
    assert value(as_text("a;b\nMüll;1\n".encode("cp1252"), "CSV"), way="a", take="first") == "Müll"
    assert as_text("\ufeffa".encode(), "JSON") == "a"
    assert as_text("a".encode("utf-16"), "JSON") == "a"
    for raw, kind in ((b"\xff\x00\x01", "Markdown"), (b"a\0b", "CSV")):
        with pytest.raises(HeinzelError, match="no plain text"):
            as_text(raw, kind)


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        ({"way": "builds.0.state"}, "failed"),
        ({"way": "builds[1].n"}, 4),
        ({"way": ["builds", -1, "by"]}, ""),
        ({"way": "ok"}, True),
        ({"way": "builds", "take": "count"}, 2),
        ({"way": "builds.n", "take": "sum"}, 7),
        ({"way": "builds", "take": "count", "where": {"state": "failed"}}, 1),
        ({"way": "builds.state", "where": {"n": 4}}, "ok"),
        ({"way": "of", "take": "count"}, 1),
    ],
)
def test_names_and_positions_lead_through_yaml_json_and_answers(spec, said):
    assert value(BUILDS, **spec) == said
    assert value(json.dumps(BUILDS), "json", **spec) == said
    assert value(json.dumps(BUILDS), "yaml", **spec) == said


@pytest.mark.parametrize(
    "spec", [{"way": "builds.7.state"}, {"way": "builds.where"}, {"way": "ok.more"}, {"way": "of"}]
)
def test_a_way_into_nothing_is_no_value(spec):
    with pytest.raises(HeinzelError):
        value(BUILDS, **spec)


@pytest.mark.parametrize(
    ("text", "ending", "why"),
    [
        ('{"a": 1', "json", "as JSON"),
        ('{"a": NaN}', "json", "as JSON"),
        ("[" * 200_000, "json", "as JSON"),
        ("a: [1", "yaml", "as YAML"),
        ("a: 1\n---\nb: 2\n", "yaml", "as YAML"),
        ("a: !!python/object/apply:os.system ['true']", "yaml", "as YAML"),
        ("a: &a [x]\nb: &b [*a, *a]\nc: [*b, *b]\n", "yaml", "aliases"),
    ],
)
def test_a_broken_file_and_one_that_would_grow_or_run_are_refused(text, ending, why):
    with pytest.raises(HeinzelError, match=why):
        as_data(text, ending)


def test_lines_of_json_are_rows():
    assert value('{"n": 1}\n\n{"n": 2}\n', "jsonl", way="n", take="sum") == 3
    assert value("a\tb\n1\t2\n", "tsv", way="b", take="sum") == 2


def test_a_text_has_boxes_headings_words_lines_and_tables():
    text = as_data(TODO, "md")
    assert isinstance(text, Markdown)
    assert (text.boxes(done=False), text.boxes(done=True)) == (3, 2)
    out = text.under("out")
    assert out is not None
    assert (out.boxes(done=False), out.boxes(done=True)) == (1, 1)
    assert text.under("Not a heading") is None
    assert text.under("Todo").boxes(done=False) == 3  # with all that is below it
    assert text.has("nothing  HERE")
    assert not text.has("somewhere")
    assert out.written()[:2] == ["four", "five"]
    assert text.under("Next").written() == ["Nothing here yet."]
    assert text.under("Next").table() is None
    assert value(out.table(), way="cost", take="sum") == 150
    assert value(out.table(), way="cost", where={"what": "a | b"}) == "30"
    assert (text.front["status"], value(text.front, way="due")) == ("blocked", "2027-02-01")
    assert value(text.front, way="owner.name") == "Greta"


def test_each_row_is_told_as_a_text():
    rows = as_data(SPENT, "csv")
    assert texts_of(rows, wanted({"where": {"category": "books"}})[0], TODAY) == [
        "date: 2027-01-20; category: books; amount: 20"
    ]
    assert texts_of(rows, wanted({"way": "shop"})[0], TODAY) == ["Tasca", "Tasca", "Café"]
    assert texts_of(BUILDS, wanted({"way": "ok"})[0], TODAY) == ["True"]


@pytest.mark.parametrize(
    "spec",
    [
        {"way": ["a"] * 13},
        {"way": [1.5]},
        {"way": [True]},
        {"where": ["a"]},
        {"where": {"a": ["b"]}},
        {"where": {str(n): 1 for n in range(7)}},
        {"where": {"a": "$yesterday"}},
        {"take": "median"},
    ],
)
def test_what_is_not_written_as_it_should_be_is_refused(spec):
    with pytest.raises(HeinzelError):
        wanted(spec)


def test_a_value_is_compared_with_its_own_kind():
    for value_, compared in (
        (1, 5),
        ("12", 5),
        ("blocked", ("blocked", "late")),
        (True, True),
        ("true", True),
        ("", 5),
    ):
        refuse_unlike(value_, compared)
    for value_, compared in (("blocked", 5), ("blocked", True), (True, "blocked"), (True, 1), (4, True), (4, "four")):
        with pytest.raises(HeinzelError):
            refuse_unlike(value_, compared)


def test_a_long_text_is_cut():
    assert len(str(value({"a": "x" * 500}, way="a"))) == 200
