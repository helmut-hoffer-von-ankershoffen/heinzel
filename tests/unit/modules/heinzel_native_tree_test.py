"""A tree of parts is finished or refused in one line, whatever somebody puts into it (ADR 0249)."""

import json
import random

import pytest

from heinzel.modules.heinzel._native_models import FACES
from heinzel.modules.heinzel._native_tree import KINDS, MAX_DEPTH, MAX_NODES, TreeError, finished, icons, walk

pytestmark = pytest.mark.unit
TEXT = {"is": "text", "words": "Hello"}
PLUS = {"is": "icon", "name": "plus"}
ODD = (
    None, True, -1, 0, 3.5, 1e300, float("nan"), float("inf"), "", "x" * 5000, "\u202eabc", "{$a.b}", "red",
    "#12345", "chat",
    "javascript:alert(1)", "https://user:pw@example.com", "https://example.com", "2027-02-31T10:00:00Z", [], {}, [[]],
    {"$": "a"}, {"when": {}}, {"light": "#000000"}, {"light": "#000000", "dark": "#ffffff"},
    [["Mon", None], ["Tue", 3]],
)  # fmt: skip


def small(root: object) -> dict:
    return finished("small", {"root": root})


@pytest.mark.parametrize(
    ("root", "why"),
    [
        ({"is": "script", "words": "x"}, "script"),
        ({"is": "text", "words": "x", "onclick": "x"}, "onclick"),
        ({"is": "text", "words": {"parts": []}}, "words"),
        ({"is": "icon", "name": "no.such.icon"}, "icon"),
        ({"is": "text", "words": "x", "color": "url(x)"}, "color"),
        ({"is": "link", "to": "https://example.com", "parts": [TEXT]}, "link"),
        ({"is": "button", "key": "a", "say": "x", "parts": [{"is": "space"}]}, "words"),
        ({"is": "button", "key": "a", "parts": [PLUS, {"is": "button", "key": "b", "parts": [PLUS]}]}, "button"),
        (
            {"is": "button", "key": "a", "parts": [PLUS, {"is": "row", "parts": [{"is": "days", "values": [1]}]}]},
            "days",
        ),
        ({"is": "list", "rows": [{"is": "row", "parts": [{"is": "grid", "columns": 2, "parts": [TEXT]}]}]}, "grid"),
        ({"is": "column", "parts": [TEXT] * MAX_NODES}, str(MAX_NODES)),
        ({"is": "clock", "shows": "until"}, "at"),
    ],
)
def test_what_does_not_belong_in_a_face_is_refused_in_one_line(root, why):
    with pytest.raises(TreeError) as refused:
        small(root)
    assert why in str(refused.value)
    assert "\n" not in str(refused.value)


def test_a_tree_is_only_so_deep():
    root = TEXT
    for _ in range(MAX_DEPTH - 1):
        root = {"is": "column", "parts": [root]}
    assert small(root)
    root = {"is": "column", "parts": [root]}
    with pytest.raises(TreeError, match="deep"):
        small(root)


@pytest.mark.parametrize("face", ["circular", "rectangular", "inline"])
def test_the_lock_screen_has_no_button_and_no_link(face):
    for root in ({"is": "button", "key": "a", "parts": [PLUS]}, {"is": "link", "to": "chat", "parts": [TEXT]}):
        with pytest.raises(TreeError):
            finished(face, {"root": root})


@pytest.mark.parametrize(
    "to",
    [
        "http://example.com",
        "https://user@example.com",
        "https://user:pw@example.com",
        "https://example.com:8443",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://localhost/",
        "https://2130706433/",
        "https://exam ple.com",
        "https://example.com\u202e",
        "https:example.com",
        "javascript:alert(1)",
        "heinzel://app/workspace",
    ],
)
def test_only_a_plain_https_address_may_be_opened(to):
    with pytest.raises(TreeError):
        finished("medium", {"root": {"is": "link", "to": to, "parts": [TEXT]}})
    with pytest.raises(TreeError):
        finished("small", {"root": TEXT, "opens": to})


def test_what_a_model_writes_for_a_role_counts():
    made = small({"is": "text", "words": "x", "color": "red", "role": "headline"})["root"]
    assert (made["color"], made["role"]) == ("bad", "title")


def test_signs_nobody_sees_are_taken_out_of_words():
    assert small({"is": "text", "words": "a\u202eb\u200bc"})["root"]["words"] == "abc"


def test_two_thousand_broken_trees_are_finished_or_refused():
    chance = random.Random(249)  # noqa: S311 - the same trees each time

    def tree(depth: int) -> object:
        if depth > 5 or chance.random() < 0.08:
            return chance.choice(ODD)
        node: dict[str, object] = {"is": chance.choice([*KINDS, "unknown"])}
        for name in chance.sample(
            ["words", "value", "color", "role", "to", "key", "at", "series", "values", "rows", "columns", "low", "high",
             "form", "name", "id", "gap", "pad", "wide", "private", "say", "ground", "from", "until", "level", "shows"],
            chance.randint(0, 6),
        ):  # fmt: skip
            node[name] = chance.choice(ODD)
        if chance.random() < 0.7:
            node["parts"] = [tree(depth + 1) for _ in range(chance.randint(0, 4))]
        return node

    good, told = 0, list[str]()
    for _ in range(2000):
        try:
            made = finished(chance.choice(FACES), {"root": tree(0), "opens": chance.choice(ODD)})
        except TreeError as refused:
            told.append(str(refused))
            continue
        good += 1
        said = json.dumps(made, allow_nan=False)
        assert "javascript" not in said.replace('"words": "javascript:alert(1)"', "").replace(
            '"say": "javascript:alert(1)"', ""
        )
        assert len(list(walk(made["root"]))) <= MAX_NODES
    assert good
    assert all("\n" not in each and len(each) < 500 for each in told)


def test_the_icons_are_names_of_symbols():
    assert {"plus", "drop.fill", "airplane"} <= icons()
