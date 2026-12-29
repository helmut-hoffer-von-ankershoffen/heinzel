"""Who made a file of the person's what it is now, by all that hz knows of the folders around it (ADR 0214, point 10).

hz keeps a list of what changes in the folder `Files` that all Heinzels share, and one for each folder a Heinzel was
given. The same file may stand in several of them. The notes and the skills are written by hz's own tools for a Heinzel,
and by the person; no such list says who it was.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._shared_lists",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_maker",
    "heinzel.modules.heinzel._thing_folder",
]

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._shared_lists import lies_in
from heinzel.modules.heinzel._shared_space import NOTES, SKILLS, shared_folder
from heinzel.modules.heinzel._space_maker import Maker
from heinzel.modules.heinzel._thing_folder import SharedFolder

if TYPE_CHECKING:
    from heinzel import Settings
    from heinzel.modules.heinzel._commands import Commands
    from heinzel.modules.heinzel._space_record import SpaceRecord


class FileMakers:
    """Asks for one file at a time, and writes nothing."""

    def __init__(self, hands: "Commands", settings: "Settings") -> None:
        self._hands, self._settings = hands, settings

    def of(self, file: Path) -> Maker:
        """Who made this file what it is now; a Heinzel that one list knows of counts more than what others say.

        Where the person brought back what a file was before the first change in one list, that list does not say whose
        that text is. If another one ever noted a Heinzel at this file, it may be theirs, and hz can't tell.
        """
        around = self._around(file)
        found = [record.maker(path) for record, path in around]
        if (known := next((each for each in found if each.change is not None), None)) is not None:
            return known
        unsure = any(each.unsure for each in found) or self._is_hzs_own(file)
        return Maker(unsure=unsure or any(each.restored and self._others(around, at) for at, each in enumerate(found)))

    @staticmethod
    def _others(around: "list[tuple[SpaceRecord, str]]", but: int) -> bool:
        """Whether any other list than this one ever noted a Heinzel at the file."""
        mine = around[but][0]
        return any(record.names_somebody(path) for record, path in around if record is not mine)

    def watches(self, file: Path) -> bool:
        """Whether hz notes who changes what in a folder around this file, for a Heinzel worked there."""
        return any(record.looked() for record, _ in self._hands.records_around(file))

    def _around(self, file: Path) -> "list[tuple[SpaceRecord, str]]":
        """The lists of the folders around it, each with its place there, as it was named and as the disk writes it.

        The person may have changed the capitals of a folder on the way: until the next look a list has the old ones.
        """
        return [
            (record, spelled)
            for record, path in self._hands.records_around(file)
            for spelled in dict.fromkeys((_as_written(record.folder, path), path))
        ]

    def _is_hzs_own(self, file: Path) -> bool:
        shared = shared_folder(self._settings)
        return any(lies_in(file, shared / name) is not None for name in (NOTES, SKILLS))


def _as_written(folder: Path, path: str) -> str:
    with contextlib.suppress(HeinzelError):  # it is gone, or has a name that no list has
        return SharedFolder(folder).written(path)
    return path


__all__ = ["FileMakers"]
