"""Where the links and the paths of a bundle lead, by the one rule the Open Knowledge Format has for both (ADR 0218).

A value with a scheme is an address, one that begins with `/` counts from the root of the bundle, every other one from
the folder of the file it stands in. What leads out of the bundle is somebody else's place: it is told and never opened.
Pure functions; nobody looks at a disk here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from posixpath import relpath
from typing import Final, Literal
from urllib.parse import quote, unquote

_SCHEME: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_FENCED: Final = re.compile(r" {0,3}(?P<fence>`{3,}|~{3,})(?P<says>.*)")
_CODE: Final = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)
_COMMENT: Final = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_WORDS: Final = r"\[(?P<words>(?:[^\[\]\\]|\\.|\[[^\[\]]*\])*)\]"
_INLINE: Final = re.compile(
    rf"(?P<image>!?){_WORDS}\(\s{{0,20}}(?:<(?P<angled>[^<>\n]*)>|(?P<way>(?:[^\s()\\]|\\.|\([^\s()]*\))*))"
    r"(?:\s{1,20}(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?\s{0,20}\)"
)
_TO_LABEL: Final = re.compile(rf"(?P<image>!?){_WORDS}\[(?P<label>[^\[\]]*)\]")
_LABEL: Final = re.compile(
    r"^ {0,3}\[(?!\^)(?P<label>[^\[\]]+)\]:[ \t]*\n?[ \t]*(?:<(?P<angled>[^<>\n]*)>|(?P<way>\S+))", re.MULTILINE
)
_NOTE: Final = re.compile(r"\[\^(?P<label>[^\s\[\]]+)\](?P<text>:?)")
_ESCAPED: Final = re.compile(r"\\([!-/:-@\[-`{-~])")
_HEADING: Final = re.compile(r" {0,3}(?P<signs>#{1,6})(?:[ \t]+(?P<text>.*?))?(?:[ \t]+#+)?[ \t]*")
_KEPT_AS_IT_IS: Final = "/!$&'*+,;=@~"

type Kind = Literal["address", "inside", "outside", "nowhere"]


@dataclass(frozen=True, slots=True)
class Link:
    """A link as it stands in a text."""

    words: str
    target: str
    image: bool = False
    line: int = 0
    """Which line of the text it stands in, from 0."""


@dataclass(frozen=True, slots=True)
class Way:
    """Where a value leads."""

    kind: Kind
    path: str = ""
    """Inside: the file or folder, from the root of the bundle; an address as it is."""


def leads(value: str, folder: str = "") -> Way:
    """Where a link or a path field leads that stands in a file of `folder`, which counts from the root."""
    value = value.strip()
    if _SCHEME.match(value):
        return Way("address", value)
    way = unquote(value.partition("#")[0].partition("?")[0])
    if not way:
        return Way("nowhere")
    if value.startswith("//") or "\0" in way or "\\" in way:  # `//` names another computer
        return Way("outside", value)
    parts = list[str]() if way.startswith("/") else [part for part in folder.split("/") if part]
    for part in way.split("/"):
        if part == "..":
            if not parts:
                return Way("outside", value)
            parts.pop()
        elif part not in {"", "."}:
            parts.append(part)
    if any(part.startswith(".") for part in parts):  # hidden names are no part of a bundle
        return Way("outside", value)
    return Way("inside", "/".join(parts))


def way_to(path: str, folder: str = "") -> str:
    """How a link in a file of `folder` names `path`; both count from the root of the bundle."""
    way = quote(relpath(f"/{path}", f"/{folder}"), safe=_KEPT_AS_IT_IS) + "/" * path.endswith("/")
    return f"./{way}" if ":" in way.partition("/")[0] else way


def without_code(text: str) -> str:
    """The text with blanks in place of code and comments, so that every line stays where it is."""
    lines, fence = list[str](), ""
    for line in text.split("\n"):
        found = _FENCED.match(line)
        if fence:
            ends = found is not None and found["fence"].startswith(fence) and not found["says"].strip()
            fence = "" if ends else fence
            lines.append("")
        elif found is not None and not (found["fence"][0] == "`" and "`" in found["says"]):
            fence = found["fence"]
            lines.append("")
        else:
            lines.append(line)
    blank = "\n".join(lines)
    for each in (_COMMENT, _CODE):
        blank = each.sub(lambda found: re.sub(r"[^\n]", " ", found[0]), blank)
    return blank


def links_in(text: str) -> list[Link]:
    """The links and pictures of a text in their order; what stands in code is none, and `[[words]]` neither."""
    said = without_code(text)
    labels = dict[str, str]()
    for found in _LABEL.finditer(said):
        labels.setdefault(_label(found["label"]), found["angled"] if found["way"] is None else found["way"])
    links = [(at, link) for at, link in _inline(said)]
    for found in _TO_LABEL.finditer(said):
        target = labels.get(_label(found["label"] or found["words"]))
        if target is not None:
            links.append((found.start(), Link(found["words"], _bare(target), bool(found["image"]), _line(said, found))))
    return [link for _, link in sorted(links, key=lambda each: each[0])]


def _inline(said: str) -> Iterator[tuple[int, Link]]:
    for found in _INLINE.finditer(said):
        target = found["angled"] if found["way"] is None else found["way"]
        yield found.start(), Link(found["words"], _bare(target), bool(found["image"]), _line(said, found))
        if "](" in found["words"]:  # a picture that is a link
            yield from ((found.start() + at, link) for at, link in _inline(found["words"]))


def _line(text: str, found: re.Match[str]) -> int:
    return text.count("\n", 0, found.start())


def _bare(target: str) -> str:
    return _ESCAPED.sub(r"\1", target.strip())


def _label(said: str) -> str:
    return " ".join(said.split()).casefold()


def footnotes(text: str) -> tuple[list[str], set[str]]:
    """The labels of the footnotes a text points to, each once, and those it says something under."""
    said, used, told = without_code(text), dict[str, None](), set[str]()
    for found in _NOTE.finditer(said):
        begins = said[said.rfind("\n", 0, found.start()) + 1 : found.start()]
        if found["text"] and not begins.strip():
            told.add(found["label"])
        else:
            used[found["label"]] = None
    return list(used), told


def heading(line: str) -> tuple[int, str] | None:
    """How deep a heading is and what it says; None for any other line."""
    found = _HEADING.fullmatch(line.removesuffix("\r"))
    return (len(found["signs"]), (found["text"] or "").strip()) if found is not None else None


def computation_in(text: str) -> str | None:
    """The first block of code below the heading “Computation”; None if there is none."""
    lines, deep = text.split("\n"), 0
    bare = without_code(text).split("\n")
    for number, line in enumerate(lines):
        found = heading(bare[number])
        if found is not None:
            if found[1].casefold() == "computation" and not deep:
                deep = found[0]
            elif deep and found[0] <= deep:
                return None
        elif deep and (begins := _FENCED.match(line)) is not None:
            block = list[str]()
            for each in lines[number + 1 :]:
                ends = _FENCED.match(each)
                if ends is not None and ends["fence"].startswith(begins["fence"]) and not ends["says"].strip():
                    break
                block.append(each)
            return "\n".join(block)
    return None


__all__ = [
    "Link",
    "Way",
    "computation_in",
    "footnotes",
    "heading",
    "leads",
    "links_in",
    "way_to",
    "without_code",
]
