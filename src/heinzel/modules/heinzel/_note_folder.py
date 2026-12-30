"""The folder with the notes, and what hz does in it: look, read, write a file whole, and move one (ADR 0218).

Each workspace writes in the folder of its own name and nowhere else; the others beside it are copies. What begins with
a dot is no note: there are the trash and the settings of an editor. A link to another place is never followed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._okf_head",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import os
import re
import secrets
import shutil
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_head import taken_off
from heinzel.modules.heinzel._okf_head import RESERVED
from heinzel.modules.heinzel._this_workspace import same_name

TRASH: Final = ".trash"
"""The same name an editor for linked Markdown uses for its own trash in such a folder."""
ENDING: Final = ".md"
MOST: Final = 50_000
"""How many files are looked at."""
MOST_BYTES: Final = 1024 * 1024
"""A larger file is no note."""
_DEEPEST: Final = 8
_PUT_ASIDE: Final = re.compile(
    r"(?:^| )(\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]) (?:[01]\d|2[0-3])(?:[0-5]\d){2}) [0-9a-f]{4}(?:\.md)?$"
)
"""How a copy, or a whole folder of them, is called in the trash (`_between_notes.Copies`)."""


@dataclass(frozen=True, slots=True)
class Seen:
    """A file as the folder shows it, before it is opened."""

    path: str
    """From the folder of the notes on, with `/`."""
    changed: int
    size: int


class NoteFolder:
    """The notes of one person on this computer."""

    def __init__(self, root: Path, own: str) -> None:
        """`own`: the name of the folder this workspace writes in."""
        self.root, self.own = root, own
        self.changes = 0
        """How often a note was written, renamed or removed through this; what is in the trash is none any more."""

    def workspace_of(self, path: str) -> str:
        """The workspace whose file this is; one that lies beside the folders was put there here."""
        first, slash, _ = path.partition("/")
        return first if slash else self.own

    def is_there(self) -> bool:
        """Whether the folder this workspace writes in can be found."""
        return (self.root / self.own).is_dir()

    def begin(self) -> None:
        """Make the folder this workspace writes in: whoever copies it must be able to tell an empty one from none.

        Raises:
            HeinzelError: If it can't be made.
        """
        try:
            (self.root / self.own).mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            msg = f"The folder of the notes can't be made: {exc.strerror or type(exc).__name__}"
            raise HeinzelError(msg) from None

    def take_over(self, before: str) -> None:
        """This workspace was called `before`: its notes and its trash go on under the name it has now.

        Whatever has that name already stays as it is, and nothing is lost when it can't be moved now.
        """
        for inside in (self.root, self.root / TRASH):
            old, new = inside / before, inside / self.own
            with contextlib.suppress(OSError):
                if not os.path.lexists(new) or new.samefile(old):  # the same in other letters, where the disk says so
                    old.rename(new)
                elif inside != self.root:
                    for each in old.iterdir():
                        if not os.path.lexists(new / each.name):
                            each.rename(new / each.name)
                    old.rmdir()

    def files(self) -> Iterator[Seen]:
        """Every file that can be a note (`every`): none that is called as a list."""
        return (each for each in self.every() if not is_a_list(each.path))

    def every(self) -> Iterator[Seen]:
        """Every Markdown file below the folder, also those that are called as a list (`is_a_list`).

        Yields:
            Each with its size and when it was changed.

        Raises:
            OSError: If a folder can't be read; that is not the same as an empty one.
        """
        waiting, count = [(self.root, "", 0)], 0
        while waiting:
            folder, before, deep = waiting.pop()
            with os.scandir(folder) as entries:
                for each in entries:
                    if each.name.startswith("."):
                        continue
                    if each.name.lower().endswith(ENDING):
                        if each.is_file(follow_symlinks=False) and count < MOST:
                            info = each.stat(follow_symlinks=False)
                            count += 1
                            yield Seen(f"{before}{each.name}", info.st_mtime_ns, info.st_size)
                    elif deep < _DEEPEST and each.is_dir(follow_symlinks=False):
                        waiting.append((folder / each.name, f"{before}{each.name}/", deep + 1))

    def read(self, path: str) -> str:
        """The text of a file.

        Raises:
            HeinzelError: If it is gone, no plain file, too large, or no text.
        """
        try:
            descriptor = os.open(self.root / path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, "rb") as handle:
                info = os.fstat(handle.fileno())
                raw = handle.read(MOST_BYTES + 1) if stat.S_ISREG(info.st_mode) else b"\xff"
        except OSError:
            msg = "The file of this note is gone or can't be opened"
            raise HeinzelError(msg) from None
        try:
            if len(raw) <= MOST_BYTES:
                return raw.decode()
        except UnicodeDecodeError:
            pass
        msg = "This file is no text, or too long for a note"
        raise HeinzelError(msg)

    def write(self, path: str, text: str) -> Seen:
        """Write a file whole: whoever reads it meanwhile gets the one before.

        Raises:
            HeinzelError: If it can't be written.
        """
        target = self.root / path
        beside = target.with_name(f".{secrets.token_hex(6)}.tmp")
        try:
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                beside.replace(target)
            finally:
                beside.unlink(missing_ok=True)
            info = target.stat()
            self._changed(path)
        except OSError as exc:
            msg = f"The note could not be written: {exc.strerror or 'the folder can not be used'}"
            raise HeinzelError(msg) from None
        return Seen(path, info.st_mtime_ns, info.st_size)

    def write_list(self, path: str, text: str) -> None:
        """Write a list hz can make anew at any time: whole, without waiting for the disk. It is no change of a note.

        Raises:
            HeinzelError: If it can't be written.
        """
        target = self.root / path
        beside = target.with_name(f".{secrets.token_hex(6)}.tmp")
        try:
            descriptor = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                beside.replace(target)
            finally:
                beside.unlink(missing_ok=True)
        except OSError as exc:
            msg = f"The list of the notes could not be written: {exc.strerror or 'the folder can not be used'}"
            raise HeinzelError(msg) from None

    def free_for_a_list(self, path: str) -> bool:
        """Whether a list may stand there: never where a note is called so, in whatever letters."""
        above, _, name = path.rpartition("/")
        with contextlib.suppress(FileNotFoundError):
            alike = [each for each in os.listdir(self.root / above) if each.casefold() == name]  # noqa: PTH208 - names only
            if alike and name not in alike:
                return False
            if alike and (self.root / path).is_symlink():
                return False
            return not alike or not taken_off(self.read(path))[0].note
        return True

    def with_a_number(self, path: str) -> str:
        """The next free name with a number behind it."""
        number, stem = 2, path.removesuffix(ENDING)
        while self.there(to := f"{stem} {number}{ENDING}"):
            number += 1
        return to

    def workspaces(self) -> list[str]:
        """The folders of the workspaces, by name."""
        with os.scandir(self.root) as entries:
            return sorted(
                each.name for each in entries if not each.name.startswith(".") and each.is_dir(follow_symlinks=False)
            )

    def thrown_away(self) -> list[datetime]:
        """When each note of this workspace went into the trash, by the names there; none of them is opened."""
        found = list[datetime]()
        for path in self.in_trash():
            if named := _PUT_ASIDE.search(path.rpartition("/")[2]):
                with contextlib.suppress(ValueError):  # a day there is not
                    found.append(datetime.strptime(f"{named[1]}+0000", "%Y-%m-%d %H%M%S%z"))
        return found

    def there(self, path: str) -> bool:
        """Whether something has this name already, also in other letters where the disk makes no difference."""
        return os.path.lexists(self.root / path)

    def same_file(self, one: str, other: str) -> bool:
        """Whether two names lead to one file: “nele.md” and “Nele.md” do on most Macs."""
        try:
            return (self.root / one).samefile(self.root / other)
        except OSError:
            return False

    def rename(self, path: str, to: str) -> None:
        """Give a file its name in other letters, where the disk takes both for one."""
        with contextlib.suppress(OSError):
            (self.root / path).rename(self.root / to)
            self._changed(to)

    def take_away(self, path: str) -> None:
        """Remove a file that has its text elsewhere now; one that is gone is fine."""
        with contextlib.suppress(FileNotFoundError):
            (self.root / path).unlink()
            self._changed(path)

    def _changed(self, path: str) -> None:
        self.changes += not path.startswith(f"{TRASH}/")

    def in_trash(self) -> list[str]:
        """The files in the trash of this workspace."""
        folder = self.root / TRASH / self.own
        try:
            with os.scandir(folder) as entries:
                names = [each.name for each in entries if each.is_file(follow_symlinks=False)]
        except OSError:
            return []
        return sorted(f"{TRASH}/{self.own}/{name}" for name in names if name.lower().endswith(ENDING))

    def tidy_copies(self, until: datetime) -> int:
        """Delete for good the copies from other workspaces that went to the trash before `until`; how many went.

        hz gave each of them a name with that moment in it. Whatever is called otherwise is somebody else's: an editor
        for such a folder puts its own trash there, too.
        """
        gone, aside, own = 0, list[Path](), same_name(self.own)
        with contextlib.suppress(OSError):
            for each in os.scandir(self.root / TRASH):
                with contextlib.suppress(OSError):  # one that can't be read now does not keep the others
                    if same_name(each.name) != own and each.is_dir(follow_symlinks=False):
                        aside += [Path(one) for one in os.scandir(each)]
        for path in aside:
            named = _PUT_ASIDE.search(path.name)
            if named is None:
                continue
            with contextlib.suppress(OSError, ValueError):  # a day there is not, such as 31 February
                if datetime.strptime(f"{named[1]}+0000", "%Y-%m-%d %H%M%S%z") >= until:
                    continue
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
                gone += 1
        return gone


def is_a_list(path: str) -> bool:
    """Whether a file is called as a list, so that it is never a note, in whatever folder it is."""
    return path.rpartition("/")[2] in RESERVED


def is_kept_name(title: str) -> bool:
    """Whether a note can't be called so, for its file would have the name of a list."""
    return f"{title}{ENDING}".casefold() in RESERVED


def free_name(title: str) -> str:
    """The title, unless a file of this name is a list and never a note.

    Raises:
        HeinzelError: If it is one of the two names that are kept.
    """
    if is_kept_name(title):
        msg = f"“{title}” is the name of a list in the folder of the notes. Take a title that says what it is about"
        raise HeinzelError(msg)
    return title


__all__ = ["ENDING", "MOST_BYTES", "RESERVED", "TRASH", "NoteFolder", "Seen", "free_name", "is_a_list", "is_kept_name"]
