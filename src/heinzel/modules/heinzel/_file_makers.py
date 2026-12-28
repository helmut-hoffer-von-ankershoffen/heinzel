"""Who made a file of the person's what it is now, by all that hz knows of the folders around it (ADR 0214, point 10).

hz keeps a list of what changes in the folder `Files` that all Heinzels share, and one for each folder a Heinzel was
given. The same file may stand in several of them. The notes and the skills are written by hz's own tools for a Heinzel,
and by the person; no such list says who it was.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_maker",
]

from pathlib import Path
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._shared_space import NOTES, SKILLS, lies_in, shared_folder
from heinzel.modules.heinzel._space_maker import Maker

if TYPE_CHECKING:
    from heinzel import Settings
    from heinzel.modules.heinzel._commands import Commands


class FileMakers:
    """Asks for one file at a time, and writes nothing."""

    def __init__(self, hands: "Commands", settings: "Settings") -> None:
        self._hands, self._settings = hands, settings

    def of(self, file: Path) -> Maker:
        """Who made this file what it is now; a Heinzel that one list knows of counts more than what others say."""
        found = [record.maker(path) for record, path in self._hands.records_around(file)]
        known = next((each for each in found if each.change is not None), None)
        return known or Maker(unsure=any(each.unsure for each in found) or self._is_hzs_own(file))

    def watches(self, file: Path) -> bool:
        """Whether hz notes who changes what in a folder around this file, for a Heinzel worked there."""
        return any(record.looked() for record, _ in self._hands.records_around(file))

    def _is_hzs_own(self, file: Path) -> bool:
        shared = shared_folder(self._settings)
        return any(lies_in(file, shared / name) is not None for name in (NOTES, SKILLS))


__all__ = ["FileMakers"]
