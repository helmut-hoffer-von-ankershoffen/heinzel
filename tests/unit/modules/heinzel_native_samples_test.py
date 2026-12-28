"""The cards the app is tested against are what hz sends: made here from the examples of the built-in skill (ADR 0249).

`uv run python tests/unit/modules/heinzel_native_samples_test.py` writes them anew after a change.
"""

import copy
import json
import os
import re
import struct
import time
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import heinzel.modules.system.skill
from heinzel.modules.heinzel._artifact_models import Artifact, Countdown, Dates, GivenList, Page, PageValue, Waiting
from heinzel.modules.heinzel._native_card import Made, check_design, composed
from heinzel.modules.heinzel._native_faces import TICKED
from heinzel.modules.heinzel._native_fill import Source
from heinzel.modules.heinzel._native_memory import CardMemory, Cell
from heinzel.modules.heinzel._native_models import Memory, Native
from heinzel.modules.heinzel._native_sources import Values

pytestmark = pytest.mark.unit

FOLDER = Path(__file__).parents[3] / "apple" / "tests" / "fixtures" / "heinzel-cards"
SKILL = Path(heinzel.modules.system.skill.__file__).parent / "skills" / "make-a-native-widget" / "SKILL.md"
NOW = datetime(2027, 1, 20, 9, 30, tzinfo=UTC)
WORKSPACE = "0" * 64
CHAT = "hz-" + "0" * 25 + "1"
EVENING = ((58, 92, 74), (38, 64, 58), (236, 170, 120))
NAMES = ("merged-prs", "water", "dates", "countdown", "habit-days", "picture")


def examples() -> list[dict]:
    """The six designs of the skill, as a Heinzel reads them."""
    return [json.loads(each) for each in re.findall(r"```json\n(.*?)```", SKILL.read_text(), re.DOTALL)]


def merged(*numbers: int) -> Source:
    first = NOW.date() - timedelta(days=len(numbers) - 1)
    return Source(
        [{"day": (first + timedelta(days=at)).isoformat(), "count": number} for at, number in enumerate(numbers)],
        private=False,
    )


def dates() -> Values:
    names = ("Breakfast with Ada", "Plan the garden", "Choir", "Train to the sea")
    starts = (NOW + timedelta(hours=1), NOW + timedelta(hours=4), NOW + timedelta(hours=9), NOW + timedelta(days=1))
    rows = [
        {
            "text": name,
            "when": f"{at:%a} {at.day}, {at:%H:%M}",
            "day": str(at.day),
            "start": at.isoformat(),
            "end": (at + timedelta(hours=1)).isoformat(),
        }
        for name, at in zip(names, starts, strict=True)
    ]
    ends = [at + timedelta(hours=1) for at in starts]
    return Values({"dates": Source(rows, private=True)}, as_of=NOW, ends=ends, many={"dates": 3})


def values(**sources: Source) -> Values:
    return Values(sources, as_of=NOW - timedelta(minutes=4), fresh_until=NOW + timedelta(hours=2))


def page(*names: str) -> Page:
    return Page(html="<hz-value></hz-value>", data=[PageValue(name=name, rows=[]) for name in names])


def kept() -> dict[str, tuple[Artifact, Values, CardMemory]]:
    """Each sample: what a Heinzel made, the values of that moment, and what its buttons count."""
    faces = dict(zip(NAMES, examples(), strict=True))
    weeks = merged(*[(at * 7 + at // 5) % 3 % 2 for at in range(84)])
    glasses = {"glasses": Memory(goal=8, anew="day", label="Glasses")}
    drunk = CardMemory(cells={"glasses": Cell(value=5, day=NOW.date(), at=NOW)})
    made = {
        "merged-prs": ("Merged today", page("merged"), values(merged=merged(3, 5, 2, 7, 4, 6, 1))),
        "water": ("Water", Page.model_construct(kind="page", html="", script="", data=[], rules=[]), values()),
        "dates": ("Next dates", Dates(many=3), dates()),
        "countdown": ("Lisbon", Countdown(until=datetime(2027, 3, 1, 8, tzinfo=UTC)), values()),
        "habit-days": ("Runs", page("runs"), values(runs=weeks)),
        "picture": ("Good morning", page(), values()),
    }
    found = {}
    for at, (name, (title, shows, known)) in enumerate(made.items(), 1):
        native = Native(faces=faces[name], memory=glasses if name == "water" else {})
        found[name] = (
            Artifact(
                artifact_id=f"art-{at:08x}", title=title, shows=shows, places=["device"], made_at=NOW, native=native
            ),
            known,
            drunk if name == "water" else CardMemory(),
        )
    waiting = Source([{"count": 3, "first": "Berry"}], private=False, hidden=frozenset({"first"}))
    one = Artifact(artifact_id="art-0000000a", title="Waits for you", shows=Waiting(), places=["device"], made_at=NOW)
    return found | {"waiting": (one, values(waiting=waiting), CardMemory())} | by_hz(waiting)


def by_hz(waiting: Source) -> dict[str, tuple[Artifact, Values, CardMemory]]:
    """What a Heinzel only names and hz draws itself: a number with two lists, a list to tick off, a ring."""
    posts = [
        {"title": f"{day} letter", "at": f"2027-01-20T{hour}:00:00+01:00"}
        for day, hour in (("First", "08"), ("Noon", "12"))
    ]
    coming = [{"title": "Evening letter", "at": "2027-01-20T18:00:00+01:00"}]
    news = values(waiting=waiting, sent_today=Source(posts, private=False), goes_out_next=Source(coming, private=False))
    lines = values(lines=Source([{"text": each} for each in ("Milk", "Bread", "Apples")], private=False))
    said = {
        "news": ("Letters", page("waiting", "sent_today", "goes_out_next"), news, Native()),
        "shopping": (
            "Shopping",
            GivenList(lines=["Milk", "Bread", "Apples"]),
            lines,
            Native(ticks=True, memory={TICKED: Memory()}),
        ),
        "ring": ("Merged today", page("merged"), values(merged=merged(7)), Native(goals={"merged": 10})),
    }
    return {
        name: (
            Artifact(
                artifact_id=f"art-000000{at:02x}",
                title=title,
                shows=shows,
                places=["device"],
                made_at=NOW,
                native=native,
            ),
            known,
            CardMemory(),
        )
        for at, (name, (title, shows, known, native)) in enumerate(said.items(), 0x20)
    }


def body(made: Made) -> dict:
    card = made.card.model_dump(mode="json")
    if made.opens_waiting:
        card["waiting"] = CHAT
    return {"version": 1, "generated_at": NOW.isoformat(), **card, "workspace_id": WORKSPACE}


def samples() -> dict[str, dict]:
    """Everything the app reads, by the name of its file."""
    cards = {
        name: body(composed(one, known, memory, NOW, repeats=False, hidden=False, maker="Berry", chat=CHAT))
        for name, (one, known, memory) in kept().items()
    }
    line = ("id", "title", "maker", "revision", "private")
    listed = [
        {**{key: card[key] for key in line}, "faces": list(card["faces"]), "chosen": place < 4}
        for place, card in enumerate(cards.values())
    ]
    later = copy.deepcopy(cards["dates"])
    # What no hz of today sends: a part that comes with a later one, with its words for an app that doesn't know it.
    unknown = copy.deepcopy(cards["merged-prs"]) | {"version": 2, "id": "art-0000000b", "title": "From tomorrow"}
    for face in unknown["faces"].values():
        face["root"] = {
            "is": "column",
            "parts": [{"is": "hologram", "else": "Seven merged", "spin": 3}, {"is": "globe"}, face["root"]],
        }
    head = {"version": 1, "generated_at": NOW.isoformat(), "cards": listed, "workspace_id": WORKSPACE}
    return {**cards, "later": later | {"id": "art-0000000c"}, "unknown": unknown, "cards": head}


def in_berlin() -> None:
    os.environ["TZ"] = "Europe/Berlin"
    time.tzset()


@pytest.fixture
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def pictures() -> dict[str, bytes]:
    """The picture the sample names, drawn here: a hill in the evening."""

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    wide, tall = 240, 240
    rows = b"".join(
        b"\0" + b"".join(bytes(EVENING[across + down > 300] if down > 90 else EVENING[2]) for across in range(wide))
        for down in range(tall)
    )
    head = struct.pack(">IIBBBBB", wide, tall, 8, 2, 0, 0, 0)
    drawn = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")
    shown = re.findall(r"pic-[0-9a-f]+", json.dumps(samples()["picture"]))
    return dict.fromkeys(shown, drawn)


def written(sample: dict) -> str:
    return json.dumps(sample, indent=1, ensure_ascii=False) + "\n"


@pytest.mark.usefixtures("berlin")
def test_the_samples_of_the_app_are_what_hz_sends():
    for name, sample in samples().items():
        assert (FOLDER / f"{name}.json").read_text() == written(sample), f"write {name} anew, see the top of this file"
    there = {each.stem: each.read_bytes() for each in (FOLDER / "pictures").glob("*.png")}
    assert there.keys() == pictures().keys()


@pytest.mark.usefixtures("berlin")
@pytest.mark.parametrize("name", NAMES)
def test_every_example_of_the_skill_holds_with_its_values(name):
    one, known, _ = kept()[name]
    check_design(one, known, repeats=False)


if __name__ == "__main__":
    in_berlin()
    FOLDER.mkdir(parents=True, exist_ok=True)
    for file, content in samples().items():
        (FOLDER / f"{file}.json").write_text(written(content))
    (FOLDER / "pictures").mkdir(exist_ok=True)
    for name, picture in pictures().items():
        (FOLDER / "pictures" / f"{name}.png").write_bytes(picture)
