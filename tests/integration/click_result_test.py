"""What a click operation answered reaches the module's own words as the type it declares (ADR 0186)."""

from datetime import UTC, datetime
from io import StringIO

import pytest
from pydantic import BaseModel, ConfigDict, PrivateAttr, computed_field, field_serializer
from rich.console import Console
from rich.text import Text

from heinzel import Module
from heinzel.heads._exposure import exposed
from heinzel.heads.cli._command import command
from heinzel.heads.cli._progress import ConsoleProgress
from heinzel.testing.heads import operate, typed

pytestmark = pytest.mark.integration

CLICK = {"read_only": False, "private": True, "agents": "never", "reversible": True, "consent": "click"}
AT = datetime(2026, 1, 1, tzinfo=UTC)


class Kept(BaseModel):
    note: str
    at: datetime
    _later: object = PrivateAttr(default=None)


class Counted(BaseModel):
    """Its own data has a field more than it takes: `words` is computed."""

    model_config = ConfigDict(extra="forbid")
    note: str

    @computed_field
    @property
    def words(self) -> int:
        return len(self.note.split())


class Told(BaseModel):
    """Its own data is no valid input for it: a date is told in words."""

    at: datetime

    @field_serializer("at")
    def told(self, _at: datetime) -> str:
        return "on New Year's Day"


@pytest.fixture
def desk():
    """A module of click operations, the notes they saved, and what its own words were given."""
    module, saved, given = Module("desk", "Notes."), [], []

    def words(result) -> Text:
        given.append(result)
        return Text(f"Kept in {result.at.year}.")

    @module.operation(**CLICK, render=words, exit_code=lambda result: 3 if result.at.year == 2026 else 0)
    def keep(note: str) -> Kept:
        """Keep a note."""
        saved.append(kept := Kept(note=note, at=AT))
        kept._later = lambda: pytest.fail("something of the result ran after the click")
        return kept

    @module.operation(**CLICK, render=lambda result: Text(f"{result.words} words kept."))
    def count(note: str) -> Counted:
        """Keep a note and count it."""
        saved.append(note)
        return Counted(note=note)

    @module.operation(**CLICK, render=words, exit_code=lambda result: result.at.year)
    def tell(note: str) -> Told:
        """Keep a note and tell when."""
        saved.append(note)
        return Told(at=AT)

    @module.operation(**CLICK, render=lambda result: Text(result.nowhere))
    def stumble(note: str) -> Kept:
        """Keep a note; its words are broken."""
        saved.append(note)
        return Kept(note=note, at=AT)

    @module.operation(**CLICK, render=lambda result: Text(", ".join(one.note for one in result)))
    def sort(note: str) -> list[Kept]:
        """Keep a note and say all."""
        return [Kept(note=note, at=AT), Kept(note="old", at=AT)]

    @module.operation(**CLICK)
    def stow(note: str) -> Kept:
        """Keep a note, with no words of its own."""
        return Kept(note=note, at=AT)

    return module, saved, given


def hz(kernel, *args):
    return typed(kernel, ["desk", *args])


def test_the_words_of_a_click_get_the_declared_type_built_from_its_plain_data(make_kernel, desk):
    module, saved, given = desk
    done = hz(make_kernel(desk=module), "keep", "two words")
    assert (done.detail, done.status) == ("Kept in 2026.\n", 3)
    assert given == [Kept(note="two words", at=AT)]
    assert given[0] is not saved[0]
    assert given[0]._later is None  # nothing of the original came along
    assert hz(make_kernel(desk=module), "sort", "new").detail == "new, old\n"


def test_a_field_the_type_only_gives_out_does_not_cost_the_words(make_kernel, desk):
    assert hz(make_kernel(desk=desk[0]), "count", "two words").detail == "2 words kept.\n"


@pytest.mark.parametrize(
    ("operation", "data"),
    [
        ("tell", '{\n  "at": "on New Year\'s Day"\n}\n'),
        ("stumble", '{\n  "note": "hi",\n  "at": "2026-01-01T00:00:00Z"\n}\n'),
    ],
)
def test_a_saved_click_whose_words_fail_still_says_that_it_is_saved(make_kernel, desk, operation, data):
    module, saved, _ = desk
    done = hz(make_kernel(desk=module), operation, "hi")
    assert (done.detail, done.status) == (f"Saved. This is the answer:\n{data}", 0)
    assert saved == ["hi"]


def test_json_is_the_plain_data_byte_for_byte(make_kernel, desk):
    kernel = make_kernel(desk=desk[0])
    kept = '{\n  "note": "hi",\n  "at": "2026-01-01T00:00:00Z"\n}\n'
    for operation, data in (
        ("keep", kept),
        ("stow", kept),
        ("stumble", kept),
        ("count", '{\n  "note": "hi",\n  "words": 1\n}\n'),
        ("tell", '{\n  "at": "on New Year\'s Day"\n}\n'),
    ):
        done = hz(kernel, operation, "hi", "--json")
        assert (operation, done.detail) == (operation, data)
    assert desk[2] == []  # nobody asked for words


def test_the_exit_code_of_a_click_reads_the_declared_type_on_every_head(make_kernel, desk):
    kernel = make_kernel(desk=desk[0])
    assert hz(kernel, "keep", "hi", "--json").status == 3
    assert hz(kernel, "tell", "hi", "--json").status == 0
    kept = operate("web", kernel, "desk.keep", note="hi")
    assert (kept.status, kept.payload) == (503, {"note": "hi", "at": "2026-01-01T00:00:00Z"})


def test_the_line_before_the_words_gets_the_declared_type_too(make_kernel, desk):
    kernel, out, seen = make_kernel(desk=desk[0]), Console(file=StringIO()), []
    stow = next(one.operation for one in exposed(kernel, "cli") if one.operation.name == "stow")
    run = command(kernel, stow, out, out, ConsoleProgress(out), module="desk", prologue=seen.append)
    run(note="hi", output_format=None, json_output=False)
    assert seen == [Kept(note="hi", at=AT)]
