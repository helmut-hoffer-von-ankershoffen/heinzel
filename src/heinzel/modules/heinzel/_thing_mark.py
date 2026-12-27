"""A file of a given folder with the mark of whose words are in it, for every tool that reads one (ADR 0236).

A file may carry its mark itself, as one that was loaded from the web does, or hz has noted it when a Heinzel put it
there. The higher of both counts, and hz's note is found also when the name is written with other capitals or accents.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._space_record",
]

from typing import TYPE_CHECKING, NamedTuple

from heinzel.modules.heinzel._space_record import STRANGER, mark_on

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heinzel.modules.heinzel._space_record import SpaceRecord
    from heinzel.modules.heinzel._thing_folder import GivenFolder, SharedFolder


class Marked(NamedTuple):
    """What a file holds, how it is called in its folder, and whose words are in it."""

    raw: bytes
    path: str
    mark: int


def read_marked(
    folder: "GivenFolder | SharedFolder", path: str, record: "Callable[[], SpaceRecord | None]", *, noted: bool = True
) -> Marked:
    """Read one file; `record`: what hz knows of this folder, `noted`: whether to look there now.

    Raises:
        HeinzelError: If there is no such plain file, or it is too large.
    """
    marks = [0]
    path = folder.written(path)
    raw = folder.read(path, lambda file: marks.append(mark_on(file)))
    known = record() if noted else None
    return Marked(raw, path, max(*marks, known.mark_of(path) if known is not None else 0))


def mark_of_names(
    folder: "GivenFolder | SharedFolder", paths: "Sequence[str]", record: "Callable[[], SpaceRecord | None]"
) -> int:
    """The highest mark of files whose names are told: whoever wrote a file may have named it too.

    One that can't be opened, or is only in iCloud, counts as hz noted it, and as a stranger's without a note.
    """
    if not paths:
        return 0
    marks = [0]
    shut, known = folder.ask(paths, lambda file: marks.append(mark_on(file))), record()
    noted = known.marks_of(paths) if known is not None else {}
    return max(*marks, *(noted.get(path, STRANGER if path in shut else 0) for path in paths))


__all__ = ["Marked", "mark_of_names", "read_marked"]
