"""The links from a note to a file: how they are written, and which they are; records and pure functions (ADR 0266).

`![[Photo.jpg]]` shows a picture and `[[Offer.pdf]]` links a file, as editors for linked notes write it. hz keeps both
as Markdown links with the way from the note to the file, `![Photo.jpg](../../Files/Photo.jpg)`, as it does with links
to notes. What stands between the brackets is a file when it ends like one or begins with `Files/`, and else a note, so
nobody has to guess when a note and a file have the same name.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from posixpath import join, normpath
from typing import Final, Literal
from urllib.parse import quote, unquote

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel

TOP: Final = "Files/"
"""How a link says that it means a file, whatever its name ends with."""
_UP: Final = f"../{TOP}"
PICTURES: Final = frozenset({"jpg", "jpeg", "png", "webp"})
"""The pictures hz can show."""
_ENDINGS: Final = PICTURES | frozenset(
    """
    heic heif gif tif tiff bmp svg avif pdf doc docx xls xlsx ppt pptx odt ods odp pages numbers key rtf txt csv tsv
    zip epub ics vcf eml mp3 m4a wav aac flac ogg mp4 mov m4v webm
    """.split()  # noqa: SIM905 - a list of its own words is easier to read so
)
"""What only a file ends with. “Node.js” or “example.com” may as well be what a note is about."""
_ANY_ENDING: Final = re.compile(r"\.(?!md$)[a-z0-9]{2,5}$", re.IGNORECASE)
_LINK: Final = re.compile(
    r"(?P<code>```.*?(?:```|\Z)|`[^`\n]*`)"
    r"|(?P<embed>!?)\[\[(?P<name>[^\[\]\n|]+)(?:\|(?P<words>[^\[\]\n]*))?\]\]"
    r"|(?P<shows>!?)\[(?P<said>[^\[\]\n]{0,300})\]"
    r"\((?:<(?P<blanks>[^<>\n]{1,3000})>|(?P<way>[^()<>\s]{1,3000}))(?:[ \t]+\"[^\"\n]*\")?\)",
    re.DOTALL,
)
_IN_SIGNS: Final = re.compile(r"[\s()<>%\\#?\[\]|^]")
_WIDTH: Final = re.compile(r"\d+(?:x\d+)?")
"""Behind a picture other programs take a number for its width."""


How = Literal["here", "cloud", "several", "deleted", "gone", "missing", "elsewhere"]


class NoteFile(BaseModel):
    """A file that a note links, as it is now; nothing of what is in it."""

    named: str = Field(description="What names it in the text, letter for letter.")
    path: str = Field(description="Where it is, from `Files` on; as the note has it when it is not there.")
    how: How = Field(
        description="`here`; `cloud`: its content is only in iCloud; `several` have this name; `deleted`: it can be "
        "brought back; `gone`: no longer there, and hz can't bring it back; `missing`: hz knows of no such file; "
        "`elsewhere`: on the Mac the note is from."
    )
    picture: bool = Field(default=False, description="Whether hz can show it as a picture.")
    size: int = Field(default=0, ge=0, description="How many bytes it has.")
    changed: AwareDatetime | None = Field(default=None, description="When it was changed last.")
    renamed: bool = Field(
        default=False, description="Whether it had the name in the note before; `path` is the new one."
    )
    others: list[str] = Field(default_factory=list[str], description="With `several`: some of them.")
    back: int | None = Field(default=None, description="With `deleted`: what `space-restore` takes.")


@dataclass(frozen=True, slots=True)
class FileLink:
    """One link to a file in a text."""

    named: str
    """What names the file, letter for letter as it stands there."""
    path: str
    """The file, from `Files` on; or only its name."""
    words: str
    shows: bool
    """Whether the file shall be shown there, and not only linked."""
    typed: bool
    """Whether it is written in double brackets, and not as a way to the file."""


def _bare(name: str) -> str:
    """The file that double brackets name; empty when they name a note."""
    name = name.strip().replace("\\", "/").removeprefix("/")
    below = re.split(r"[#^]", name.removeprefix(TOP), maxsplit=1)[0].strip()
    if name.startswith(TOP):
        return below
    return below if below.rpartition(".")[2].lower() in _ENDINGS and "." in below else ""


def _led_to(way: str, here: str) -> str:
    """The file that a way from the folder `here` of the notes leads to; empty when it is none of the shared files."""
    if way.startswith("/") or ":" in way.partition("/")[0]:
        return ""
    to = normpath(join(here, unquote(way.partition("#")[0])))
    return to.removeprefix(_UP) if to.startswith(_UP) else ""


def _read(match: re.Match[str], here: str) -> FileLink | None:
    if match["code"] is not None:
        return None
    if (name := match["name"]) is not None:
        path = _bare(name) or (name.strip() if match["embed"] and _ANY_ENDING.search(name.strip()) else "")
        words = (match["words"] or "").strip()
        words = "" if _WIDTH.fullmatch(words) else words
        return (
            FileLink(name, path, words or path.rpartition("/")[2], bool(match["embed"]), typed=True) if path else None
        )
    way = match["way"] or match["blanks"]
    path = _led_to(way, here)
    words = match["said"].strip() or path.rpartition("/")[2]
    return FileLink(way, path, words, bool(match["shows"]), typed=False) if path else None


def _found(text: str, here: str) -> Iterator[tuple[re.Match[str], FileLink]]:
    for match in _LINK.finditer(text):
        if (link := _read(match, here)) is not None:
            yield match, link


def file_links(text: str, here: str) -> list[FileLink]:
    """The links to files in the text of a note in the folder `here`, in their order; those in code are none."""
    return [link for _, link in _found(text, here)]


def is_typed_file(name: str) -> bool:
    """Whether `[[name]]` means a file and no note."""
    return bool(_bare(name))


def is_way_to_file(way: str, here: str) -> bool:
    """Whether a way from a note in the folder `here` leads to a shared file."""
    return bool(_led_to(way, here))


def way_to_file(path: str, here: str) -> str:
    """The way from a note in the folder `here` to a file, as a link has it."""
    up = "../" * (1 + sum(part != "" for part in here.split("/")))
    return f"{up}{TOP}{_IN_SIGNS.sub(lambda sign: quote(sign[0], safe=''), path)}"


def as_link(path: str, here: str, *, shows: bool, words: str = "") -> str:
    """The link to a file as hz keeps it."""
    said = (words or path.rpartition("/")[2]).replace("[", "(").replace("]", ")")
    return f"{'!' * shows}[{said}]({way_to_file(path, here)})"


def as_typed(path: str, here: str, *, shows: bool) -> str:
    """The link to a file as a person writes it, which is short; one with odd signs in its name as hz keeps it."""
    if re.search(r"[\[\]|#^\\]", path) or path != path.strip():
        return as_link(path, here, shows=shows)
    return f"{'!' * shows}[[{path if _bare(path) == path else f'{TOP}{path}'}]]"


def _with(text: str, here: str, one: Callable[[re.Match[str], FileLink], str]) -> str:
    parts, at = list[str](), 0
    for match, link in _found(text, here):
        parts += [text[at : match.start()], one(match, link)]
        at = match.end()
    return "".join([*parts, text[at:]])


def with_file_ways(text: str, here: str, find: Callable[[str], str]) -> str:
    """The text with each link in double brackets as one that every editor follows; `find` gives the path of the file.

    Where it finds none or several, the link stays as it was written.
    """

    def one(match: re.Match[str], link: FileLink) -> str:
        path = find(link.path) if link.typed else ""
        words = "" if link.words == link.path.rpartition("/")[2] else link.words
        return as_link(path, here, shows=link.shows, words=words) if path else match[0]

    return _with(text, here, one)


def without_files(text: str, here: str) -> str:
    """The text with only the words of each link to a file: where it goes, the file does not come along."""
    return _with(text, here, lambda _, link: link.words)


__all__ = [
    "PICTURES",
    "TOP",
    "FileLink",
    "NoteFile",
    "as_link",
    "as_typed",
    "file_links",
    "is_typed_file",
    "is_way_to_file",
    "way_to_file",
    "with_file_ways",
    "without_files",
]
