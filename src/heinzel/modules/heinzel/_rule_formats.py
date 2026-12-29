"""Makes plain data of a text file, for a rule: Markdown, CSV, YAML and JSON (ADR 0264).

A file that is half written or broken gives nothing, never a part: a table with a torn last row, an open quote or a
row with more cells than its heading is refused as a whole. No message repeats what stands in the file.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import csv
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any, Final, cast

import yaml

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_values import Table, comma_in

MARKDOWN: Final = ("md", "markdown", "txt")
KINDS: Final = {
    **dict.fromkeys(MARKDOWN, "Markdown"),
    "csv": "CSV",
    "tsv": "CSV",
    "yaml": "YAML",
    "yml": "YAML",
    "json": "JSON",
    "jsonl": "JSON",
    "ndjson": "JSON",
}
"""What hz reads by the ending of a file's name."""
_HEADING: Final = re.compile(r" {0,3}(#{1,6})[ \t]+(.*)")
_FENCE: Final = re.compile(r" {0,3}(```|~~~)")
_BOX: Final = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+\[([ xX])\](?:[ \t]|$)")
_BULLET: Final = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+(?:\[[ xX]\][ \t]+)?|[ \t]*>[ \t]?")
_RULER: Final = re.compile(r":?-+:?")
_CELLS: Final = re.compile(r"(?<!\\)\|")
_LONGEST_CELL: Final = 1_000_000


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    code: bool = False
    """Whether it stands in a block of code: there is no heading, no box and no table."""


@dataclass(slots=True)
class Markdown:
    """A text with headings, tick boxes and tables."""

    lines: list[_Line]
    front: dict[str, Any] = field(default_factory=dict[str, Any])

    def under(self, heading: str) -> "Markdown | None":
        """What stands under a heading, with all that is below it; None if there is no such heading."""
        inside, deep = list[_Line](), 0
        for line in self.lines:
            found = _heading(line)
            if deep and found is not None and found[0] <= deep:
                break
            if deep:
                inside.append(line)
            elif found is not None and _alike(found[1]) == _alike(heading):
                deep = found[0]
        return Markdown(inside, self.front) if deep else None

    def boxes(self, *, done: bool) -> int:
        """How many tick boxes are open, or done."""
        found = [box[1] for line in self.lines if not line.code and (box := _BOX.match(line.text)) is not None]
        return sum((mark != " ") is done for mark in found)

    def has(self, words: str) -> bool:
        """Whether these very words stand there, capitals and line breaks aside."""
        return _alike(words) in _alike(" ".join(line.text for line in self.lines))

    def written(self) -> list[str]:
        """Its lines with something in them, without headings, bullets and the lines that only draw."""
        lines = [line.text if line.code else _BULLET.sub("", line.text, count=1) for line in self._body()]
        return [line.strip() for line in lines if any(each.isalnum() for each in line)]

    def _body(self) -> list[_Line]:
        return [line for line in self.lines if _heading(line) is None and not _FENCE.match(line.text)]

    def table(self) -> Table | None:
        """Its first table."""
        for at, line in enumerate(self.lines[:-1]):
            if line.code or "|" not in line.text or self.lines[at + 1].code:
                continue
            columns, ruler = _cells(line.text), _cells(self.lines[at + 1].text)
            if len(columns) != len(ruler) or not all(_RULER.fullmatch(each) for each in ruler):
                continue
            rows = list[list[str]]()
            for below in self.lines[at + 2 :]:
                if below.code or "|" not in below.text:
                    break
                rows.append(_cells(below.text))
            return _table(columns, rows)
        return None


def _heading(line: _Line) -> tuple[int, str] | None:
    if line.code or (found := _HEADING.match(line.text)) is None:
        return None
    return len(found[1]), found[2].strip().rstrip("#").strip()


def _alike(words: str) -> str:
    return " ".join(words.split()).casefold()


def _cells(line: str) -> list[str]:
    text = line.strip().removeprefix("|")
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [each.replace("\\|", "|").strip() for each in _CELLS.split(text)]


def _table(columns: list[str], rows: list[list[str]], *, comma: bool = False) -> Table:
    """The rows by the names of their columns; a name that comes twice gets a number.

    Raises:
        HeinzelError: If a row has more cells than there are columns: then nobody knows which is which.
    """
    names = list[str]()
    for each in columns:
        name, number = each.strip(), 2
        while name in names:
            name, number = f"{each.strip()} ({number})", number + 1
        names.append(name)
    for at, row in enumerate(rows, 1):
        if any(each.strip() for each in row[len(names) :]):
            msg = f"row {at} has more cells than the heading"
            raise HeinzelError(msg)
    made: list[dict[str, object]] = [
        {name: row[at].strip() if at < len(row) else "" for at, name in enumerate(names)} for row in rows
    ]
    return Table(names, made, comma_in((each for row in rows for each in row), likely=comma))


def as_markdown(text: str) -> Markdown:
    """A text with its front matter apart.

    Raises:
        HeinzelError: If that can't be read.
    """
    lines, front = text.splitlines(), dict[str, Any]()
    if lines and lines[0].rstrip() == "---":
        end = next((at for at, line in enumerate(lines[1:], 1) if line.rstrip() in {"---", "..."}), None)
        if end is not None:
            read = as_yaml("\n".join(lines[1:end]))
            front = cast("dict[str, Any]", read) if isinstance(read, dict) else {}
            lines = lines[end + 1 :]
    said, fence = list[_Line](), ""
    for line in lines:
        mark = found[1] if (found := _FENCE.match(line)) is not None else ""
        said.append(_Line(line, code=bool(fence or mark)))
        fence = ("" if mark == fence else fence) if fence else mark
    return Markdown(said, front)


def as_table(text: str, *, tabs: bool = False) -> Table:
    """A CSV; the sign between the cells is the one that stands most often in its heading.

    Raises:
        HeinzelError: If it is broken or half written.
    """
    head = next((line for line in text.splitlines() if line.strip()), "")
    if not head:
        msg = "it is empty now"
        raise HeinzelError(msg)
    sign = "\t" if tabs else max((",", ";", "\t"), key=head.count)
    csv.field_size_limit(_LONGEST_CELL)
    try:
        rows = [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=sign, strict=True) if any(row)]
    except csv.Error:
        msg = "it can't be read as CSV now: a quote is open, or it is half written"
        raise HeinzelError(msg) from None
    if len(rows) > 1 and len(rows[-1]) < len(rows[0]) and not text.endswith(("\n", "\r")):
        msg = "its last row is half written"
        raise HeinzelError(msg)
    return _table(rows[0], rows[1:], comma=sign == ";")


def as_yaml(text: str) -> object:
    """A YAML of plain values: no aliases, for they can grow without end, and one document.

    Raises:
        HeinzelError: If it is no such one.
    """
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        if any(isinstance(event, yaml.events.AliasEvent) for event in yaml.parse(text, Loader=loader)):
            msg = "it uses aliases (*name), which hz doesn't follow"
            raise HeinzelError(msg)
        return yaml.load(text, Loader=loader)  # noqa: S506 - one of the two safe ones
    except (yaml.YAMLError, ValueError, RecursionError, OverflowError):
        msg = "it can't be read as YAML now"
        raise HeinzelError(msg) from None


def as_json(text: str, *, by_line: bool = False) -> object:
    """A JSON, or one in each line.

    Raises:
        HeinzelError: If it is broken or half written.
    """

    def no_number(_: str) -> object:
        raise ValueError

    try:
        if by_line:
            return [json.loads(line, parse_constant=no_number) for line in text.splitlines() if line.strip()]
        return json.loads(text, parse_constant=no_number)
    except (ValueError, RecursionError):
        msg = "it can't be read as JSON now"
        raise HeinzelError(msg) from None


def as_text(raw: bytes, kind: str) -> str:
    """The text of a file.

    Raises:
        HeinzelError: If it is none.
    """
    try:
        text = raw.decode("utf-16" if raw[:2] in {b"\xff\xfe", b"\xfe\xff"} else "utf-8-sig")
    except UnicodeDecodeError:
        if kind != "CSV":
            msg = "it is no plain text"
            raise HeinzelError(msg) from None
        text = raw.decode("cp1252", errors="replace")  # as Excel saves it
    if "\0" in text:
        msg = "it is no plain text"
        raise HeinzelError(msg)
    return text


def as_data(text: str, ending: str) -> object:
    """The data of a file by the ending of its name.

    Raises:
        HeinzelError: If it can't be read.
    """
    match KINDS[ending]:
        case "Markdown":
            return as_markdown(text)
        case "CSV":
            return as_table(text, tabs=ending == "tsv")
        case "YAML":
            return as_yaml(text)
        case _:
            return as_json(text, by_line=ending in {"jsonl", "ndjson"})


__all__ = ["KINDS", "MARKDOWN", "Markdown", "as_data", "as_text"]
