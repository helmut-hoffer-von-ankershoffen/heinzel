"""Where the files are that a note links, and how each of them is now (ADR 0266).

A note names a file and never holds one, so what is shown is always the file as it is at that moment. It is looked up by
its name only: none is opened here, and nothing of what is in it is told. A file is one of `Files` beside the notes, by
the rules of every other look in there: no link is followed, nothing hidden is found.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._note_file_links",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_changes",
    "heinzel.modules.heinzel._thing_folder",
]

import contextlib
import hashlib
import os
import stat
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal
from unicodedata import normalize

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._note_file_links import PICTURES, FileLink, NoteFile, file_links, with_file_ways
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, NOTES
from heinzel.modules.heinzel._space_changes import Page
from heinzel.modules.heinzel._thing_folder import SharedFolder, is_here

if TYPE_CHECKING:
    from collections.abc import Collection

    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.heinzel._note_file_links import How
    from heinzel.modules.heinzel._space_changes import Change
    from heinzel.modules.heinzel._space_record import SpaceRecord

_LOOKING: Final = 3.0
"""Seconds a look for a name in all folders takes at most."""
_MOVES: Final = 5
"""So many new names of a file are followed, one after the other."""
_AT_ONCE: Final = 200
"""So many files of the same size that came in one look are compared with one that went."""
_NAMED: Final = 6
_MOST: Final = 200
"""So many files of one note are looked up; a link beyond them is its words. A long text could keep hz busy else."""


def _folded(name: str) -> str:
    """What two names have in common that a Mac takes for the same."""
    return normalize("NFD", normalize("NFD", name).casefold())


@dataclass(frozen=True, slots=True)
class Found:
    """What a name leads to."""

    how: Literal["here", "cloud", "several", "missing"]
    path: str
    size: int = 0
    changed: datetime | None = None
    others: tuple[str, ...] = ()


class SharedFiles:
    """The shared files beside the notes, for links to them."""

    def __init__(self, notes: Path) -> None:
        """`notes`: the folder of the notes; those of somebody who is only signed in here have no files beside them."""
        self._folder = SharedFolder(notes.parent / FILES) if notes.name == NOTES else None

    @cached_property
    def _every(self) -> dict[str, list[str]]:
        """The ways of all files by their names; none when nothing was ever put there."""
        by_name = defaultdict[str, list[str]](list)
        if self._folder is not None:
            with contextlib.suppress(HeinzelError):
                for each in self._folder.every(_LOOKING):
                    by_name[_folded(each.path.rpartition("/")[2])].append(each.path)
        return by_name

    def linked(self, link: FileLink) -> Found:
        """The file a link means. A way to a file means that place alone, never another file with the same name."""
        return self.find(link.path) if link.typed else self.at(link.path)

    def at(self, path: str) -> Found:
        """The file at this very place."""
        return self._at(path) or Found("missing", path)

    def find(self, path: str) -> Found:
        """The file that double brackets mean: at this place; else, for a mere name, the only one called so anywhere."""
        if self._folder is None:
            return Found("missing", path)
        if (there := self._at(path)) is not None:
            return there
        if "/" in path:
            return Found("missing", path)
        named = self._every.get(_folded(path), [])
        if len(named) == 1:
            return self._at(named[0]) or Found("missing", path)
        return Found("several", path, others=tuple(sorted(named)[:_NAMED])) if named else Found("missing", path)

    def _at(self, path: str) -> Found | None:
        """The file at this place, by its name as the disk writes it; None when there is no plain file."""
        if self._folder is None:
            return None
        try:
            path = self._folder.written(path)
            *above, name = path.split("/")
            with self._folder.below(tuple(above)) as here:
                info = os.stat(name, dir_fd=here, follow_symlinks=False)
        except (HeinzelError, OSError, ValueError):
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return Found(
            "here" if is_here(info) else "cloud", path, info.st_size, datetime.fromtimestamp(info.st_mtime, UTC)
        )

    def opened(self, path: str) -> tuple[bytes, str]:
        """What is in a file, and its name; only for the person who looks at it.

        Raises:
            HeinzelError: If there is none, it is too large, or its content is not on this Mac.
        """
        there = self._at(path)
        if self._folder is None or there is None:
            msg = "This file is no longer in `Files`"
            raise HeinzelError(msg)
        if there.how == "cloud":
            msg = "The content of this file is only in iCloud. Open it once in the Finder, then it is on this Mac"
            raise HeinzelError(msg)
        return self._folder.read(there.path), there.path.rpartition("/")[2]


def with_ways_to_files(text: str, here: str, notes: Path) -> str:
    """The text of a note in the folder `here` with each `[[file]]` that is there as a link every editor follows."""
    files = SharedFiles(notes)

    def lead(path: str) -> str:
        there = files.find(path)
        return there.path if there.how in {"here", "cloud"} else ""

    return with_file_ways(text, here, lead)


# For its person -------------------------------------------------------------------------------------------------------


def files_of(kernel: "Kernel", notes: Path, text: str, here: str, *, mine: bool) -> list[NoteFile]:
    """Each file that a note links, once, as it is now.

    `mine`: whether the note is written here. The files of one from another Mac are there. A file here that only has the
    same name is another one, so nothing is looked up.
    """
    links = {link.named: link for link in file_links(text, here)[:_MOST]}
    if not mine:
        return [NoteFile(named=named, path=link.path, how="elsewhere") for named, link in links.items()]
    files, past = SharedFiles(notes), _Past(kernel)
    found = [_as_it_is(files, past, link) for link in links.values()]
    past.begin({each.path for each in found if each.how == "here"})
    return found


def _as_it_is(files: SharedFiles, past: "_Past", link: FileLink) -> NoteFile:
    there, path, went = files.linked(link), link.path, None
    for _ in range(_MOVES):
        if there.how != "missing" or (went := past.of(path)) is None or not went.to:
            break
        path = went.to
        there = files.at(path)
    if there.how == "missing" and went is not None:
        now: How = "deleted" if went.back is not None else "gone"
        return NoteFile(named=link.named, path=went.path, how=now, back=went.back)
    return NoteFile(
        named=link.named,
        path=there.path,
        how=there.how,
        picture=there.path.rpartition(".")[2].lower() in PICTURES,
        size=there.size,
        changed=there.changed,
        renamed=went is not None,
        others=list(there.others),
    )


@dataclass(frozen=True, slots=True)
class _Went:
    """What became of a file that is not where it was."""

    path: str
    to: str = ""
    """Its new name; empty if it has none."""
    back: int | None = None
    """The change that brings it back."""


class _Past:
    """What hz noted of the files that notes link: it begins with a link to one, and is asked when one is gone."""

    def __init__(self, kernel: "Kernel") -> None:
        self._kernel = kernel
        self._came = dict[int, bytes | None]()
        """The digests of the files that came, by their changes: many links may ask for the same ones."""

    def _list(self) -> "SpaceRecord | None":
        """The list of changes; None for somebody who is only signed in here."""
        crud = self._kernel.resolve(SessionCrud)
        return Commands(self._kernel, crud, "").record() if Commands.its_owners(self._kernel, crud) else None

    @cached_property
    def _record(self) -> "SpaceRecord | None":
        """The list of changes, with what is different by now; None where hz keeps none."""
        record = self._list()
        try:
            if record is not None:
                record.look()
        except HeinzelError:
            return None  # the list can't be used now, and a note is shown all the same
        return record

    def begin(self, there: "Collection[str]") -> None:
        """Look once if a file that is there is not in the list yet, so that it is found again under another name."""
        if there and (record := self._list()) is not None:
            with contextlib.suppress(HeinzelError):  # as above
                if len(record.marks_of([*there])) < len(there):
                    record.look()

    def of(self, path: str) -> _Went | None:
        if (record := self._record) is None:
            return None
        try:
            newest = next(iter(record.page(Page(1, path=path))), None)
            if newest is None or newest.what != "removed":
                return None
            if to := self._new_name(record, newest):
                return _Went(path, to)
        except HeinzelError:
            return None
        return _Went(path, back=newest.number if newest.before else None)

    def _new_name(self, record: "SpaceRecord", gone: "Change") -> str:
        """The file with the same content that came in the very look that missed this one.

        One that kept its name is meant before any copy of it; of two that could be meant, neither is.
        """
        if not (raw := record.states(gone.number)[1].raw):
            return ""
        name = gone.path.rpartition("/")[2]
        made = record.made_with(gone, len(raw))
        made.sort(key=lambda each: (each.path.rpartition("/")[2] != name, each.path))  # first what kept its name
        digest = hashlib.sha256(raw).digest()
        same = [each.path for each in made[:_AT_ONCE] if self._digest(record, each.number) == digest]
        meant = [path for path in same if path.rpartition("/")[2] == name] or same
        return meant[0] if len(meant) == 1 else ""

    def _digest(self, record: "SpaceRecord", number: int) -> bytes | None:
        """Of what a file was after this change; None when hz has no copy. Each copy is read once."""
        if number not in self._came:
            raw = record.states(number)[2].raw
            self._came[number] = None if raw is None else hashlib.sha256(raw).digest()
        return self._came[number]


# For a Heinzel --------------------------------------------------------------------------------------------------------

_SAYS: Final = {
    "here": "",
    "cloud": " (its content is only in iCloud)",
    "several": " (several files have this name; write it with its folder)",
    "missing": " (no such file in `Files`)",
    "elsewhere": " (on the computer of the workspace this note is from)",
}


def told_of_files(notes: Path, text: str, here: str, *, mine: bool) -> "dict[str, JsonValue]":
    """What a Heinzel hears of the files a note links: their names, as they stand in its text, and never more."""
    files, said = SharedFiles(notes), dict[str, None]()
    for link in file_links(text, here)[:_MOST]:
        said[f"{link.path}{_SAYS[files.linked(link).how if mine else 'elsewhere']}"] = None
    if not said:
        return {}
    how = "Only their names. If you need what is in one and have file_read: `file` is “files”, with this `path`."
    return {"links_files": [*said], "of_these_files": how}


def not_found(kernel: "Kernel", notes: Path, text: str, here: str) -> "dict[str, JsonValue]":
    """What the writer of a note has to put right in its links to files; nothing when each leads to one."""
    files = SharedFiles(notes)
    found = [(link.path, files.linked(link)) for link in file_links(text, here)[:_MOST]]
    _Past(kernel).begin({there.path for _, there in found if there.how == "here"})
    wrong = dict.fromkeys(f"{path}{_SAYS[there.how]}" for path, there in found if there.how in {"several", "missing"})
    if not wrong:
        return {}
    how = "Put it right now: file_find in `files` finds the name, and a file of the chat first goes into `Files`."
    return {"files_not_found": [*wrong], "about_these_files": how}


__all__ = ["Found", "SharedFiles", "files_of", "not_found", "told_of_files", "with_ways_to_files"]
