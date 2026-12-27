"""What a Heinzel writes in Markdown, taken apart into headings, paragraphs, lists and tables (ADR 0236).

A Word file and a PDF are both made from these parts, so they say the same.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from markdown_it import MarkdownIt
from markdown_it.token import Token

type Kind = Literal["heading", "text", "item", "quote", "code", "rule", "table"]
_LINK: Final = re.compile(r"(?i)^(https?://|mailto:)[^\s\"<>]+$")
_NO_LETTER: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
"""What no XML and no page can hold."""


@dataclass(frozen=True, slots=True)
class Run:
    """Words that look the same."""

    text: str
    bold: bool = False
    italic: bool = False
    fixed: bool = False
    link: str = ""


@dataclass(slots=True)
class Part:
    """One part of a text."""

    kind: Kind
    runs: list[Run] = field(default_factory=list[Run])
    level: int = 0
    """Of a heading 1 to 3; of an item how deep it lies."""
    mark: str = ""
    """What stands before an item: a dot, or its number."""
    rows: list[list[list[Run]]] = field(default_factory=list[list[list[Run]]])
    right: list[bool] = field(default_factory=list[bool])
    """Of a table: which columns stand to the right."""


def clean(text: str) -> str:
    """Text without what no file can hold."""
    return _NO_LETTER.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def parts_of(text: str) -> list[Part]:
    """The parts of a Markdown text, in order. A line break in it stays one, as in an address."""
    read = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    return list(_parts(read.parse(clean(text))))


def _parts(tokens: Sequence[Token]) -> Iterator[Part]:  # noqa: C901, PLR0912 - one case for each kind of part
    lists, quoted, fresh = list[int | None](), 0, ""
    table: Part | None = None
    kind, level = "text", 0
    for token in tokens:
        match token.type:
            case "bullet_list_open":
                lists.append(None)
            case "ordered_list_open":
                lists.append(int(token.attrs.get("start", 1)))
            case "bullet_list_close" | "ordered_list_close":
                lists.pop()
            case "list_item_open":
                number = lists[-1]
                fresh = "•" if number is None else f"{number}."
                lists[-1] = None if number is None else number + 1
            case "blockquote_open" | "blockquote_close":
                quoted += token.nesting
            case "heading_open":
                kind, level = "heading", min(3, int(token.tag[1:]))
            case "heading_close":
                kind, level = "text", 0
            case "table_open":
                table = Part("table")
            case "tr_open" if table is not None:
                table.rows.append([])
            case "th_open" if table is not None:
                table.right.append("right" in str(token.attrs.get("style", "")))
            case "table_close" if table is not None:
                yield table
                table = None
            case "hr":
                yield Part("rule")
            case "fence" | "code_block":
                yield Part("code", [Run(token.content.rstrip("\n"), fixed=True)])
            case "inline" if table is not None:
                table.rows[-1].append(_runs(token.children or []))
            case "inline":
                runs = _runs(token.children or [])
                if kind == "heading":
                    yield Part("heading", runs, level)
                elif lists:
                    yield Part("item", runs, len(lists) - 1, fresh)
                    fresh = ""
                else:
                    yield Part("quote" if quoted else "text", runs)
            case _:
                pass


def _runs(tokens: Sequence[Token]) -> list[Run]:
    found, bold, italic, link = list[Run](), 0, 0, ""
    for token in tokens:
        match token.type:
            case "strong_open" | "strong_close":
                bold += token.nesting
            case "em_open" | "em_close":
                italic += token.nesting
            case "link_open":
                said = str(token.attrs.get("href", ""))
                link = said if _LINK.match(said) else ""
            case "link_close":
                link = ""
            case "softbreak" | "hardbreak":
                found.append(Run("\n"))
            case _:
                if token.content:
                    found.append(Run(token.content, bool(bold), bool(italic), token.type == "code_inline", link))
    return found


def plain(runs: Sequence[Run]) -> str:
    """The words alone."""
    return "".join(run.text for run in runs)


__all__ = ["Part", "Run", "clean", "parts_of", "plain"]
