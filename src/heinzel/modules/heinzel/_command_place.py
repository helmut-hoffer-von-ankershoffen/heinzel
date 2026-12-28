"""Where a command begins, and the programs it finds there (ADR 0224).

It begins in the shared files, in the notes, in a Heinzel's own copy of a code folder, or in a folder its person gave.
What it may use from there `_commands` decides.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_fence",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._instruction_place",
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._shared_space",
]

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_fence import Openings, toolchains
from heinzel.modules.heinzel._given_folders import GivenTo
from heinzel.modules.heinzel._instruction_place import Place
from heinzel.modules.heinzel._repository_copy import copies_of, copy_at
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder

if TYPE_CHECKING:
    from heinzel import Settings
    from heinzel.modules.heinzel._session_crud import SessionCrud


@dataclass(frozen=True, slots=True)
class Places:
    """The folders of one Heinzel."""

    settings: "Settings"
    crud: "SessionCrud"
    session: str
    files: Path
    """The shared files, by their real place."""
    given: Callable[[], Iterable[GivenTo]]
    """What its person gave it; asked only when a command begins in none of the others."""

    def leads(self, folder: str) -> tuple[Path, GivenTo | None, str]:
        """Where a command begins, the folder of its person that is in, and what to call it.

        Raises:
            HeinzelError: If it may not begin there.
        """
        files = self.files
        if not folder or folder == FILES:
            return files, None, FILES
        named = Path(folder.removeprefix(f"{FILES}/"))
        at = Path(os.path.realpath(named if named.is_absolute() else files / named))
        if at.is_relative_to(files) and at.is_dir():
            return at, None, f"{FILES}/{at.relative_to(files)}".removesuffix("/.")
        notes = (shared_folder(self.settings) / NOTES).resolve()
        if at.is_relative_to(notes) and at.is_dir():
            return at, None, NOTES
        if at.is_dir() and (copy := copy_at(self.settings, self.crud, self.session, at)) is not None:
            return at, copy, copy.name
        given = [each for each in self.given() if not each.why and at.is_relative_to(each.path)]
        if not at.is_dir() or not given:
            msg = (
                f"There is no folder “{folder}” you may use. A command begins in `Files`, in a folder in it that is "
                "there, or in a folder your person gave you with the + in this chat"
            )
            raise HeinzelError(msg)
        innermost = max(given, key=lambda each: len(each.path.parts))
        if any(part.startswith(".") for part in at.parts):
            msg = "hz opens no hidden folder to a command: keys and passwords are often there"
            raise HeinzelError(msg)
        return at, innermost, innermost.name

    def begins_at(self, folder: str) -> Place | None:
        """The place in a folder of its person where such a command begins; None if it begins elsewhere.

        Raises:
            HeinzelError: If it may not begin there.
        """
        at, given, _ = self.leads(folder)
        if given is None:
            return None
        return self._of_the_person(at, given.path) if given.code else Place(at)

    def _of_the_person(self, at: Path, copy: Path) -> Place | None:
        """The same place in the folder a copy of code was made from."""
        made = next((each for each in copies_of(self.settings, self.crud, self.session) if each.place == copy), None)
        return Place(Path(made.folder, at.relative_to(copy)), at) if made is not None else None


def with_programs(openings: Openings, home: Path, programs: Mapping[str, Path]) -> Openings:
    """The same with the private folder of the command, and with programs that lie outside of every open folder."""
    tools, apart = [*toolchains(), *map(Path, ("/usr/bin", "/bin"))], list[Path]()
    for name, place in programs.items():
        real = place.resolve()
        if name == "rg" and not any(real.is_relative_to(each) for each in tools):
            (home / "bin" / name).symlink_to(real)
            apart.append(real)
    return replace(openings, home=home, programs=tuple(apart))


__all__ = ["Places", "with_programs"]
