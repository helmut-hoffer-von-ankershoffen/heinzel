"""How a picture from the web stands in the words of an answer, and what stands there where none is seen (ADR 0257).

The model writes `![Audi A6](picture:f-abc234/1280x720)`; hz adds where it is from, as the title of the picture. So the
answer says by itself what to write in its place, in a terminal, in Slack or for whoever has it read to them. No
address of a site can stand there: only a picture hz keeps has such a name.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping
from typing import Final, NamedTuple

from heinzel.spec._outside_files import LETTERS

_ONE: Final = rf"""!?\[(?P<alt>[^\]\n]*)\]\(\s*<?picture:(?P<id>f-[{LETTERS}]{{6}})(?:/(?P<size>\d+x\d+))?>?"""
_REF: Final = re.compile(rf"""{_ONE}(?:\s+"(?P<source>[^"\n]*)")?\s*\)""")
_LINKED: Final = re.compile(rf"""\[({_ONE}(?:\s+"[^"\n]*")?\s*\))\]\([^)\n]*\)""")
"""A picture inside a link: hz shows the way to its source itself."""
_BROKEN: Final = re.compile(r"!\[[^\]\n]*\]\((?:pict[^)\n]*)?\Z")
"""One that was cut off before it was whole."""


class Placed(NamedTuple):
    """A picture as an answer names it."""

    width: int
    height: int
    source: str


def reference(alt: str, file: str, placed: Placed, *, whole: bool = False) -> str:
    """The picture as an answer names it; `whole`: with where it is from."""
    source = f' "{placed.source}"' if whole and placed.source else ""
    return f"![{_alt(alt)}](picture:{file}/{placed.width}x{placed.height}{source})"


def _alt(words: str) -> str:
    return " ".join(re.sub(r"[\[\]\\`|<>*]", " ", words).split())[:200]


def named_in_text(text: str) -> list[str]:
    """The pictures an answer names, each once, in their order."""
    return list(dict.fromkeys(each["id"] for each in _REF.finditer(text)))


def with_sources(text: str, known: Mapping[str, Placed]) -> str:
    """The answer with the size and the source of each of its pictures; one hz doesn't have is only its words."""

    def whole(alt: str, file: str) -> str:
        return reference(alt, file, known[file], whole=True) if file in known else alt

    text = _BROKEN.sub("", _LINKED.sub(r"\1", text))
    return _REF.sub(lambda each: whole(each["alt"], each["id"]), text)


def in_words(text: str) -> str:
    """The answer where no picture can be seen: what it shows, and the link to where it is from."""
    if "picture:f-" not in text:
        return text
    return _REF.sub(lambda each: " ".join(filter(None, [each["alt"], _way(each["source"])])), text)


def _way(source: str | None) -> str:
    return f"({source})" if source else ""


__all__ = ["Placed", "in_words", "named_in_text", "reference", "with_sources"]
