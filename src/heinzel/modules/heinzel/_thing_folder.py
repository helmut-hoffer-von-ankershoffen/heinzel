"""Folders of this Mac that a person can add to a chat, and what can be done in one: list and read (ADR 0214).

hz looks itself, and by strict rules: every part of a path is opened from the folder
above it with the word to refuse a link, so nothing leads out of the folder, also not a link somebody makes meanwhile.
Only plain files are read, no device and no pipe. What begins with a dot stays out, and so does the person's Library:
there are keys, sign-ins and programs' own data. Nothing here writes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._thing_models",
]

import contextlib
import os
import stat
import threading
import time
import unicodedata
from collections.abc import Callable, Generator, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from socket import gethostname
from typing import Final, NamedTuple

from heinzel import HeinzelError
from heinzel.modules.heinzel._thing_models import MOST_BYTES

STARTS: Final = ("Desktop", "Documents", "Downloads")
LEFT_OUT: Final = frozenset({"library", "node_modules", "__pycache__"})
"""As `_folded` writes them: the disk of a Mac opens the Library also as `library`."""
MOST_COUNTED: Final = 5_000
MOST_SEARCHED: Final = 100_000
"""The most files of a folder that one search looks at."""
_NOT_HERE: Final = 0x40000000
"""What macOS says of a file (`SF_DATALESS`) whose content is in iCloud only: whoever opens it, fetches it."""
_COUNTING: Final = 1.5
_ASKING: Final = 4.0
"""So long hz waits for a folder; the first time macOS asks the person, on the Mac's screen, and holds hz until then."""
DEEPEST: Final = 12
_CLOSED: Final = (
    "Your Mac keeps this folder closed to hz. Allow it in System Settings, under Privacy & Security, Files and Folders."
)
_MOVED: Final = "It is no longer there: it was moved or renamed. Take it back and give it again."
_ASKS: Final = "Your Mac is asking on its screen whether hz may open this folder. Allow it there, then try again."


@dataclass(frozen=True, slots=True)
class Seen:
    """A folder as its person sees it: which folders are in it, and how many files hz could read there."""

    name: str
    path: str
    parent: str | None
    folders: list[tuple[str, str]]
    files: int
    closed: str = ""


class File(NamedTuple):
    """A plain file in a folder."""

    path: str
    """From the folder on."""
    size: int
    changed: float
    here: bool
    """Whether its content is on this Mac; else opening it would fetch it from iCloud."""


def machine() -> str:
    """What this computer is called."""
    return gethostname().strip().removesuffix(".local").removesuffix(".lan")[:80] or "this computer"


def _home() -> Path:
    return Path.home().resolve()


def _folded(name: str) -> str:
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def _hidden(name: str) -> bool:
    return name.startswith(".") or _folded(name) in LEFT_OUT


def same_name(one: str, other: str) -> bool:
    """Whether a Mac takes both for the same name: capitals and the way an accent is written don't count."""
    return _folded(one) == _folded(other)


def is_hidden(name: str) -> bool:
    """Whether this name stays out of every list: it begins with a dot, or programs keep their own data there."""
    return _hidden(name)


def opened_below(top: Path, parts: tuple[str, ...]) -> contextlib.AbstractContextManager[int]:
    """The folder `parts` below `top`, opened part by part and never through a link."""
    return _opened(top, parts)


def way_to(path: str) -> tuple[Path, tuple[str, ...]]:
    """Where a folder that can be given begins, and the way down to it.

    Raises:
        HeinzelError: If it is not below the home folder, or one of them stays closed.
    """
    return _home(), _parts(path)


def beginning() -> Seen:
    """Where a person begins: their home folder, and in it the three they know, then the rest."""
    home = _home()
    with _opened(home, ()) as here:
        names = _folders(here)
    known = [name for name in STARTS if name in names]
    rest = [name for name in names if name not in STARTS and name not in {"Applications", "Public"}]
    return Seen(home.name, str(home), None, [(name, str(home / name)) for name in [*known, *rest]], 0)


def look(path: str) -> Seen:
    """One folder below the home folder.

    Raises:
        HeinzelError: If there is no such folder, or it is none a Heinzel may have.
    """
    home, parts = _home(), _parts(path)
    if not parts:
        return beginning()
    there = home.joinpath(*parts)
    found = list[Seen]()

    def see() -> None:
        try:
            with _opened(home, parts) as here:
                names = _folders(here)
            count = sum(1 for _ in _files(home, parts, time.monotonic() + _COUNTING))
            found.append(Seen(there.name, str(there), str(there.parent), [(n, str(there / n)) for n in names], count))
        except PermissionError:
            found.append(Seen(there.name, str(there), str(there.parent), [], 0, _CLOSED))
        except OSError:
            return

    looking = threading.Thread(target=see, daemon=True)
    looking.start()
    looking.join(_ASKING)
    if looking.is_alive():
        return Seen(there.name, str(there), str(there.parent), [], 0, _ASKS)
    if not found:
        msg = "There is no such folder"
        raise HeinzelError(msg)
    return found[0]


def to_give(path: str) -> Seen:
    """The folder at `path`, if a person can give it to a Heinzel, by its name as the disk writes it.

    A Mac opens `shop` as `SHOP` too, and hz keeps by the path what it knows of a folder.

    Raises:
        HeinzelError: If it is the whole home folder, or can't be read.
    """
    if not _parts(path):
        msg = "Choose a folder inside it: your whole home folder is too much to give away"
        raise HeinzelError(msg)
    seen = look(path)
    if seen.closed:
        raise HeinzelError(seen.closed)
    home = _home()
    there = home / GivenFolder(str(home)).written("/".join(_parts(path)))
    return replace(seen, name=there.name, path=str(there), parent=str(there.parent))


def why_closed(path: str) -> str:
    """Why nothing can be done in a folder that was given, in a sentence; empty if it is open.

    Looked at anew each time: a part of the way may have been moved, or be a link by now.
    """
    try:
        home, parts = _home(), _parts(path)
    except HeinzelError as exc:
        return f"{exc}."
    found = list[str]()

    def see() -> None:
        try:
            with _opened(home, parts):
                found.append("")
        except PermissionError:
            found.append(_CLOSED)
        except OSError:
            found.append(_MOVED)

    looking = threading.Thread(target=see, daemon=True)
    looking.start()
    looking.join(_ASKING)
    return found[0] if found else _ASKS


def _parts(path: str) -> tuple[str, ...]:
    """The folders from the home folder down to `path`.

    Raises:
        HeinzelError: If it is not below the home folder, or one of them stays closed.
    """
    try:
        parts = Path(path).expanduser().relative_to(_home()).parts
    except ValueError:
        msg = "hz opens folders of your home folder only"
        raise HeinzelError(msg) from None
    if any(_hidden(part) or part == ".." for part in parts):
        msg = "This folder stays closed: programs and sign-ins keep their own data there"
        raise HeinzelError(msg)
    return parts


# Inside one ----------------------------------------------------------------------------------------------------------


@contextlib.contextmanager
def _opened(top: Path, parts: tuple[str, ...]) -> Generator[int]:
    """A folder, opened part by part and never through a link.

    Yields:
        Its descriptor.
    """
    how = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    here = os.open(top, how)
    try:
        for part in parts:
            below = os.open(part, how, dir_fd=here)
            os.close(here)
            here = below
        yield here
    finally:
        os.close(here)


def _folders(here: int) -> list[str]:
    with os.scandir(here) as entries:
        names = [each.name for each in entries if not _hidden(each.name) and each.is_dir(follow_symlinks=False)]
    return sorted((name for name in names if name.isprintable()), key=str.casefold)


def _is_here(info: os.stat_result) -> bool:
    return not getattr(info, "st_flags", 0) & _NOT_HERE


def is_here(info: os.stat_result) -> bool:
    """Whether the content of a file is on this Mac; one that is only in iCloud is fetched by whoever opens it."""
    return _is_here(info)


def _files(
    top: Path, parts: tuple[str, ...], until: float, most: int = MOST_COUNTED, deepest: int = DEEPEST
) -> Iterator[File]:
    """The plain files below a folder, and in the folders of it down to `deepest`.

    Yields:
        Each by its path from there.

    Raises:
        OSError: If the folder itself can't be opened; one below it that can't is left out.
    """
    count, open_ones = 0, list[tuple[tuple[str, ...], int]]([((), 0)])
    while open_ones and count < most and time.monotonic() < until:
        below, deep = open_ones.pop(0)
        try:
            with _opened(top, (*parts, *below)) as here, os.scandir(here) as entries:
                found = sorted(entries, key=lambda each: each.name.casefold())
                for each in found:
                    if _hidden(each.name) or not each.name.isprintable():
                        continue
                    if each.is_dir(follow_symlinks=False) and deep < deepest:
                        open_ones.append(((*below, each.name), deep + 1))
                    elif each.is_file(follow_symlinks=False):
                        info = each.stat(follow_symlinks=False)
                        count += 1
                        yield File("/".join((*below, each.name)), info.st_size, info.st_mtime, _is_here(info))
        except OSError:
            if not below:
                raise
            continue


def _content(name: str, here: int) -> bytes | None:
    try:
        file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=here)
        try:
            about = os.fstat(file)
            if not stat.S_ISREG(about.st_mode) or about.st_size > MOST_BYTES:
                return None
            parts = list[bytes]()
            while part := os.read(file, max(about.st_size + 1, 1 << 16)):
                parts.append(part)
            return b"".join(parts)
        finally:
            os.close(file)
    except OSError:
        return None


_NONE: Final = "There is no such file in this folder"


def _in_it(path: str) -> tuple[str, ...]:
    """The parts of a way inside a folder.

    Raises:
        HeinzelError: If it leads out of it, or to what stays closed.
    """
    parts = tuple(part for part in path.split("/") if part)
    if not parts or any(_hidden(part) or part == ".." for part in parts):
        raise HeinzelError(_NONE)
    return parts


def _name_on_disk(here: int, part: str) -> str:
    """What stands in the folder `here` and opens by the name `part`, as the folder's list writes it.

    The number of the file finds it. A folder that is a disk of its own has another number in that list, so it is found
    by the names that read alike, and else stays as it was given.

    Raises:
        OSError: If there is nothing by this name.
    """
    info = os.stat(part, dir_fd=here, follow_symlinks=False)
    numbered = info.st_dev == os.fstat(here).st_dev
    with os.scandir(here) as entries:
        listed = [(each.name, numbered and each.inode() == info.st_ino) for each in entries]
    same = [name for name, found in listed if found] or [name for name, _ in listed if same_name(name, part)]
    if part in same or not same:
        return part
    return min(same, key=lambda name: not same_name(name, part))  # two names of one file: the one that reads alike


class GivenFolder:
    """The folder a person has given to a chat."""

    def __init__(self, path: str) -> None:
        self._top, self._given = _home(), _parts(path)
        self.name = self._given[-1] if self._given else ""

    def files(self, seconds: float = 5.0) -> list[tuple[str, int, float]]:
        """Its plain files, each by its path in the folder.

        Raises:
            HeinzelError: If the folder can't be read any more.
        """
        try:
            return [each[:3] for each in _files(self._top, self._given, time.monotonic() + seconds)]
        except OSError:
            msg = "This folder can't be read any more: it was moved or closed"
            raise HeinzelError(msg) from None

    def top(self, most: int = 1_000, seconds: float = 0.5) -> list[File]:
        """Its plain files at the top and in the folders right below it: a first look that costs next to nothing.

        Raises:
            HeinzelError: If the folder can't be read any more.
        """
        try:
            return list(_files(self._top, self._given, time.monotonic() + seconds, most, 1))
        except OSError:
            msg = "This folder can't be read any more: it was moved or closed"
            raise HeinzelError(msg) from None

    @property
    def place(self) -> Path:
        """Where it is; whoever goes there by this name may be led elsewhere by a link made since."""
        return self._top.joinpath(*self._given)

    def below(self, parts: tuple[str, ...]) -> contextlib.AbstractContextManager[int]:
        """The folder `parts` in it, opened part by part and never through a link."""
        return _opened(self._top, (*self._given, *parts))

    def every(self, seconds: float = 5.0) -> list[File]:
        """Its plain files, for a search: many more than `files` names.

        Raises:
            HeinzelError: If the folder can't be read any more.
        """
        try:
            return list(_files(self._top, self._given, time.monotonic() + seconds, MOST_SEARCHED))
        except OSError:
            msg = "This folder can't be read any more: it was moved or closed"
            raise HeinzelError(msg) from None

    def contents(self, files: Sequence[File]) -> Iterator[tuple[File, bytes | None]]:
        """What is in each of these files, folder by folder, by the same rules as `read`.

        Yields:
            Each file, with None for one that is gone, too large or no plain file by now.
        """
        by_folder = dict[tuple[str, ...], list[tuple[str, File]]]()
        for each in files:
            *above, name = each.path.split("/")
            by_folder.setdefault(tuple(above), []).append((name, each))
        for parts, inside in by_folder.items():
            try:
                with _opened(self._top, (*self._given, *parts)) as here:
                    for name, each in inside:
                        yield each, _content(name, here)
            except OSError:
                yield from ((each, None) for _, each in inside)

    def read(self, path: str, about: Callable[[int], None] | None = None) -> bytes:
        """One of its files; `about` gets it while it is open, to see what it says of itself.

        Raises:
            HeinzelError: If there is no such plain file, or it is too large.
        """
        parts = _in_it(path)
        try:
            with _opened(self._top, (*self._given, *parts[:-1])) as here:
                file = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=here)
                with os.fdopen(file, "rb") as handle:
                    plain = stat.S_ISREG(os.fstat(handle.fileno()).st_mode)
                    raw = handle.read(MOST_BYTES + 1) if plain else b""
                    if plain and about is not None:
                        about(handle.fileno())
        except OSError:
            plain, raw = False, b""
        if not plain:
            raise HeinzelError(_NONE)
        if len(raw) > MOST_BYTES:
            msg = f"This file is larger than {MOST_BYTES // 1024**2} MB"
            raise HeinzelError(msg)
        return raw

    def ask(self, paths: Sequence[str], about: Callable[[int], None]) -> set[str]:
        """Have `about` look at each of these files while it is open; nothing of what is in them is read.

        Returns:
            Those that were not opened: they can't be, or are only in iCloud, and opening one might fetch it.
        """
        shut = set[str]()
        for path in paths:
            try:
                parts = _in_it(path)
                with _opened(self._top, (*self._given, *parts[:-1])) as here:
                    if not _is_here(os.stat(parts[-1], dir_fd=here, follow_symlinks=False)):
                        shut.add(path)
                        continue
                    file = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=here)
                    try:
                        about(file)
                    finally:
                        os.close(file)
            except (OSError, HeinzelError):
                shut.add(path)
        return shut

    def written(self, path: str) -> str:
        """The way to one of its files as it is written there: a Mac opens it by other capitals and accents as well.

        Raises:
            HeinzelError: If there is no such file.
        """
        real = list[str]()
        try:
            for part in _in_it(path):
                with _opened(self._top, (*self._given, *real)) as here:
                    real.append(_name_on_disk(here, part))
        except OSError:
            raise HeinzelError(_NONE) from None
        return "/".join(real)


class SharedFolder(GivenFolder):
    """The files of the shared space: every Heinzel may look into them (ADR 0232)."""

    def __init__(self, folder: Path) -> None:
        """`folder`: the shared folder itself, which hz chose; below it no link is followed."""
        self._top, self._given, self.name = folder.resolve(), (), folder.name


__all__ = [
    "DEEPEST",
    "LEFT_OUT",
    "File",
    "GivenFolder",
    "Seen",
    "SharedFolder",
    "beginning",
    "is_here",
    "is_hidden",
    "look",
    "machine",
    "opened_below",
    "same_name",
    "to_give",
    "way_to",
    "why_closed",
]
