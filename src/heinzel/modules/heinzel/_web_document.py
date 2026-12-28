"""Makes something to read of what an address brought: a page, a PDF, a table, a feed, a text or a picture (ADR 0241).

What it is, its first bytes say, and what the site calls it only where they don't. A stranger made all of it, so a page
is read in a process of its own (`_page_text`), and a PDF and a picture behind the fence for files (`_thing_fence`).
Long ones come in parts, cut at the end of a line, a page or a row.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_sums",
    "heinzel.modules.heinzel._thing_models",
]

import base64
import contextlib
import json
import re
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, cast
from urllib.parse import unquote, urlsplit

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel import _page_text
from heinzel.modules.heinzel import _thing_text as reading
from heinzel.modules.heinzel._own_sums import whose_sums
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._thing_journal import Opened, open_file, told_by_its_bytes
from heinzel.modules.heinzel._thing_models import LARGE
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.spec._unseen import without_unseen

PART: Final = 20_000
"""The most characters of one part."""
_PICTURES: Final = 4
"""How many pages without words, such as scans, one part shows as pictures."""
_WORDLESS: Final = 20
"""A page of a PDF with fewer characters than this is a picture of a page."""
_FEW: Final = 300
"""With fewer characters than this a page with programs has not shown what it is about."""
_SECONDS: Final = 20.0
_MOST_SAID: Final = 48 * 1024 * 1024
_NO_JAVASCRIPT: Final = "it shows its words only with JavaScript, which hz does not run"
_PAGE: Final = re.compile(
    rb"^\s*(?:<\?xml[^>]*>\s*)?(?:<!--(?:(?!-->).)*+-->\s*+)*+<(?:!doctype\s+html|html|head|body)\b",
    re.IGNORECASE | re.DOTALL,
)
_FEED: Final = re.compile(rb"^\s*(?:<\?xml[^>]*>\s*)?(?:<[!?][^>]*>\s*)*<(?:rss|feed|rdf:RDF)\b", re.IGNORECASE)
_LOOKED_AT: Final = 8_000
"""So much of a page tells whether it shows more than a few words."""
_KINDS: Final = {"image": "a picture of a kind hz can't open", "video": "a film", "audio": "a sound", "font": "a font"}


@dataclass(frozen=True, slots=True)
class Part:
    """One part of it: its words, and the pages of it that are pictures."""

    text: str
    pages: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Document:
    """What stands at an address, ready to be told."""

    kind: str
    """What it is, with its article: `a page`."""
    parts: tuple[Part, ...]
    title: str = ""
    day: str = ""
    says: str = ""
    """What hz has to say of it, such as how much of it can be read."""
    links: frozenset[str] = frozenset()
    opened: Opened | None = field(default=None, repr=False)

    def pictures(self, part: int) -> list[tuple[str, bytes]]:
        """The pictures of one part, each with the words in front of it."""
        if self.opened is None:
            return []
        name = "The picture" if self.opened.kind == "picture" else "Page {}"
        return [(name.format(page), self.opened.picture(page, LARGE)) for page in self.parts[part - 1].pages]


def document(brought: Brought) -> Document:
    """What `brought` is, read.

    Raises:
        HeinzelError: If there is nothing to read in it; the text ends a sentence about it.
    """
    raw, media = brought.body, brought.media
    if not raw.strip():
        msg = "it is empty"
        raise HeinzelError(msg)
    if raw.startswith((b"%PDF-", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or (
        raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    ):
        return _file(raw, name_of(brought.address))
    if media.endswith("html") or media == "application/xhtml+xml" or (_unsure(media) and _PAGE.match(raw[:4096])):
        return _page(brought, "text/html", "a page")
    if _FEED.match(raw[:4096]):
        return _page(brought, "application/xml", "a feed")
    if media.partition("/")[0] in _KINDS and media != "image/svg+xml":
        raise HeinzelError(_KINDS[media.partition("/")[0]].join(["it is ", ""]))
    if media.endswith("json") or name_of(brought.address).endswith(".json"):
        return _json(raw)
    name = name_of(brought.address)
    if media in {"text/csv", "text/tab-separated-values"} and not name.endswith((".csv", ".tsv")):
        name = f"{name}.csv"
    try:
        told_by_its_bytes(raw, name)
    except HeinzelError:
        msg = "it is a file without words hz can read"
        raise HeinzelError(msg) from None
    return _file(raw, name)


def _unsure(media: str) -> bool:
    """Whether the site leaves open what it is, as servers do for a file they don't know."""
    return media in {"", "text/plain", "application/octet-stream", "application/xml", "text/xml"}


def name_of(address: str) -> str:
    """The last piece of an address, as the name of a file: small letters, without what stands behind a `?`."""
    return unquote(urlsplit(address).path.rsplit("/", 1)[-1]).casefold() or "page"


def _page(brought: Brought, media: str, kind: str) -> Document:
    """The words of a page or a feed, taken out in a process of its own.

    Raises:
        HeinzelError: If it has none for somebody who runs none of its programs.
    """
    given = {
        "address": brought.address,
        "media": media,
        "charset": brought.charset,
        "page": base64.b64encode(brought.body).decode("ascii"),
        "whole": True,
    }
    done = run_bounded_process(
        [sys.executable, "-I", "-S", "-B", str(Path(_page_text.__file__))],
        input=json.dumps(given),
        cwd=Path("/"),
        env={"PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"},
        timeout=_SECONDS,
        limit=_MOST_SAID,
    )
    if done.returncode != 0 or done.truncated:
        msg = "its text can't be made out"
        raise HeinzelError(msg)
    said = cast("dict[str, object]", json.loads(done.stdout))
    text = "\n".join(filter(None, map(_plain, str(said["text"]).splitlines())))
    words = re.sub(r"<https?://[^<>\s]*>", "", text[:_LOOKED_AT])
    if said["scripts"] and len(words) < _FEW and (not words.strip() or "javascript" in words.casefold()):
        raise HeinzelError(_NO_JAVASCRIPT)
    if not text:
        msg = "it shows no words"
        raise HeinzelError(msg)
    links = frozenset(map(str, cast("list[str]", said["links"])))
    return Document(kind, _in_parts(text), _plain(str(said["title"])), str(said["day"]), links=links)


def _json(raw: bytes) -> Document:
    text = reading.as_text(raw)
    with contextlib.suppress(ValueError, RecursionError):  # else as it came: a line for each entry, or with a mistake
        text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
    return Document("JSON", _in_parts(clean_text(text)))


def _file(raw: bytes, name: str) -> Document:
    """A PDF, a picture, a table or a plain text.

    Raises:
        HeinzelError: If it can't be opened.
    """
    opened = open_file(raw, name)
    if opened.kind == "picture":
        return Document("a picture", (Part("You see it beside these words.", (1,)),), opened=opened)
    if opened.kind == "table":
        table = opened.table()
        added_up = opened.sums(table)
        whose = f" {whose_sums(table.rows)}" if added_up else ""
        says = f"{len(table.rows):,} rows, {len(table.head)} columns. {added_up}{whose}".strip()
        cut = f" Only the first {len(table.rows):,} rows can be read." if table.cut else ""
        return Document("a table", tuple(_rows(table)), says=f"{says}{cut}", opened=opened)
    if opened.kind == "text":
        return Document("a text", _in_parts("".join(opened.pages())), opened=opened)
    pages = opened.pages()
    dark = sum(len(each.strip()) < _WORDLESS for each in pages)
    says = f"{len(pages)} page{'' if len(pages) == 1 else 's'}"
    says += f", {dark} of them without words, so you see those as pictures." if dark else "."
    return Document("a PDF", tuple(_sheets(pages)), says=says, opened=opened)


def _rows(table: reading.Table) -> Iterator[Part]:
    rows, at = list(enumerate(table.rows, 1)), 0
    while True:
        lines, had = reading.as_lines(table, rows[at:], PART)
        at += max(had, 1)
        yield Part("\n".join(lines))
        if at >= len(rows):
            return


def _sheets(pages: Sequence[str]) -> Iterator[Part]:
    """The pages of a PDF, as many in one part as have room.

    Yields:
        One part after the other.
    """
    text, dark = "", list[int]()
    for number, words in enumerate(pages, 1):
        wordless = len(words.strip()) < _WORDLESS
        said = f"Page {number}: a picture" if wordless else f"Page {number}:\n{clean_text(words).strip()}"
        for piece in _in_parts(said):  # one page may be longer than a part
            if text and (len(text) + len(piece.text) > PART or (wordless and len(dark) >= _PICTURES)):
                yield Part(text, tuple(dark))
                text, dark = "", []
            text = f"{text}\n\n{piece.text}" if text else piece.text
        if wordless:
            dark.append(number)
    yield Part(text, tuple(dark))


def _in_parts(text: str) -> tuple[Part, ...]:
    """The text cut at the ends of its lines."""
    parts, now, room = list[Part](), list[str](), PART
    for line in text.splitlines():
        for piece in [line[at : at + PART] for at in range(0, len(line), PART)] or [""]:
            if len(piece) + 1 > room and now:
                parts.append(Part("\n".join(now)))
                now, room = [], PART
            now.append(piece)
            room -= len(piece) + 1
    return (*parts, Part("\n".join(now)))


def _plain(text: str) -> str:
    """The text without what an eye does not see."""
    return " ".join(str(without_unseen(clean_text(text))).split())


__all__ = ["PART", "Document", "Part", "document", "name_of"]
