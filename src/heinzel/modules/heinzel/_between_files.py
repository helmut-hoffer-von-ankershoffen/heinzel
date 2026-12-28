"""What two Macs of one person say to each other about their shared files, and what of it is believed (ADR 0246).

The other Mac is the person's own, and still nothing it says is used unread: a path becomes a file here, and the name
of that Mac becomes a part of a file name. What doesn't fit is refused for this one file, and the others go on.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._this_workspace",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel.modules.heinzel._between_models import Hash, Wire
from heinzel.modules.heinzel._file_versions import Entry
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER
from heinzel.modules.heinzel._thing_folder import DEEPEST, is_hidden
from heinzel.modules.heinzel._this_workspace import as_folder
from heinzel.spec._text import clean_text

MOST_FILES: Final = 1_000
"""In one answer; more come with the next."""
MOST_WRITERS: Final = 64
"""How many lists one version may count: each Mac has one, and a new one after a backup."""
MOST_TAGS: Final = 160_000
"""Letters of the tags in one answer: 20,000 numbers."""
MOST_KNOWN: Final = 56_000
"""Letters of the tags in one question, which has 64 KB."""
_MOST_PATH: Final = 900
"""Bytes; macOS opens no way of 1,024, and the folder itself is a part of it."""
_MOST_NAME: Final = 240
"""Bytes of one name; 255 fit, and a second file gets a longer one."""
_AHEAD: Final = 600.0
"""Seconds that a clock may be ahead; two Macs further apart don't talk at all."""
_SOME_MAC: Final = "another Mac"

Writer = Annotated[str, Field(pattern=r"^=?[0-9a-f]{32}$")]


class FileState(Wire):
    """One file as the other Mac has it, or that it is gone."""

    path: Annotated[str, Field(min_length=1, max_length=_MOST_PATH)]
    version: Annotated[
        dict[Writer, Annotated[int, Field(ge=1, le=2**40)]], Field(min_length=1, max_length=MOST_WRITERS)
    ]
    sha256: Hash | None
    size: Annotated[int, Field(ge=0, le=2**50)]
    at: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    mac: Writer
    by: Annotated[str, Field(max_length=200)]
    mark: int = STRANGER


class FileStates(Wire):
    """What changed there since a number."""

    list_name: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    files: Annotated[list[FileState], Field(max_length=MOST_FILES)]
    begins: Annotated[int, Field(ge=0)]
    tags: Annotated[str, Field(pattern=r"^([0-9a-f]{8})*$", max_length=MOST_TAGS)]
    """The random tag of each number from `begins` on; whoever asks keeps them all."""
    more: bool
    restored: bool = False
    """That list came back from a backup: tell it which tags are known here (`Known`)."""


class WantStates(Wire):
    """What somebody asks: everything after this number of that list, and what the tag of that number was."""

    list_name: Annotated[str, Field(pattern=r"^([0-9a-f]{32})?$")]
    number: Annotated[int, Field(ge=0)]
    tag: Annotated[str, Field(pattern=r"^([0-9a-f]{8})?$")] = ""


class Known(Wire):
    """The tags somebody remembers of a list, so that it finds out what was changed there since they were the same."""

    list_name: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    begins: Annotated[int, Field(ge=0)]
    tags: Annotated[str, Field(pattern=r"^([0-9a-f]{8})+$", max_length=MOST_KNOWN)]


def may_go(path: str) -> bool:
    """Whether a file with this path may go from one Mac to another: plain names, nothing hidden and no way up."""
    parts = path.split("/")
    return (
        len(path.encode("utf-8", "replace")) <= _MOST_PATH
        and len(parts) <= DEEPEST + 1
        and all(
            part.strip() not in {"", ".", ".."}
            and not is_hidden(part)
            and part.isprintable()
            and part == clean_text(part)
            and "\\" not in part
            and len(part.encode("utf-8", "replace")) <= _MOST_NAME
            for part in parts
        )
    )


def told(entry: Entry) -> FileState:
    """What the other Mac hears of a file."""
    return FileState(
        path=entry.path,
        version=dict(entry.version),
        sha256=entry.sha256,
        size=entry.size,
        at=entry.at,
        mac=entry.mac,
        by=entry.by,
        mark=entry.mark,
    )


def believed(state: FileState, now: float) -> Entry | None:
    """The same as an entry that can be used here; None when nothing of it may be."""
    if not may_go(state.path) or state.at > now + _AHEAD or (state.sha256 is None and state.size):
        return None
    mark = state.mark if state.mark in {0, GIVEN, STRANGER} else STRANGER
    by = as_folder(state.by) or _SOME_MAC
    return Entry(state.path, dict(state.version), state.sha256, state.size, state.at, state.mac, by, mark)


__all__ = ["MOST_FILES", "FileState", "FileStates", "Known", "WantStates", "believed", "may_go", "told"]
