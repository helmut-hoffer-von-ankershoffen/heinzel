"""The folder with the skills, `~/Heinzel/Skills`, and what hz does in it: look, read, write and move (ADR 0237).

Each skill is a folder of its name with a SKILL.md in it. hz opens each folder and file from the one above it and
follows no link on the way, for whoever can write there could have made one. What it does not take, a picture, a very
long file, one that looks like a key, it leaves where it is and names.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_text",
    "heinzel.modules.heinzel._space_record",
]

import contextlib
import errno
import io
import os
import secrets
import shutil
import stat
import zipfile
from collections.abc import Generator, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._skill_text import cleaned
from heinzel.modules.heinzel._space_record import from_outside
from heinzel.spec._skill_declarations import (
    IGNORED,
    MAX_DEPTH,
    MAX_FILE,
    MAX_FILES,
    MAX_SKILL_FILE,
    MAX_TOTAL,
    SECRETS,
    SKILL_FILE,
)

TRASH: Final = ".trash"
_FINDERS: Final = ".DS_Store"
"""What the Finder puts into every folder it shows; nobody has to hear of it."""
MOST: Final = 500
"""How many skills are looked at."""
_OPEN: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_PACKED: Final = 8 * 1024 * 1024
"""The largest file with a whole skill in it, as Claude hands one out."""


@dataclass(slots=True)
class Contents:
    """What is in the folder of a skill."""

    texts: dict[str, str] = field(default_factory=dict[str, str])
    """Every file hz takes, by its path, SKILL.md too."""
    left_out: list[str] = field(default_factory=list[str])
    """Every other one, and why."""
    outside: bool = False
    """Whether one of them came from the web, or from a command that had read a stranger's words."""
    _size: int = 0

    def take(self, path: str, raw: bytes) -> None:
        """Take one file, or say why not."""
        whole = path == SKILL_FILE
        if len(raw) > (MAX_SKILL_FILE if whole else MAX_FILE):
            self.leave(path, "too long")
        elif not whole and (len(self.texts) > MAX_FILES or self._size + len(raw) > MAX_TOTAL):
            self.leave(path, "too many files")
        elif (text := _text(raw)) is None:
            self.leave(path, "no text")
        elif SECRETS.search(text):
            self.leave(path, "looks like it holds a key or password")
        else:
            self.texts[path] = cleaned(text)
            self._size += len(raw)

    def leave(self, path: str, why: str) -> None:
        """Name a file that is not taken."""
        if len(self.left_out) < MAX_FILES:
            self.left_out.append(f"{cleaned(path)}: {why}")


def _text(raw: bytes) -> str | None:
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        return None
    return None if "\x00" in text else text


def _reason(exc: OSError) -> str:
    return exc.strerror or type(exc).__name__


class SkillFolder:
    """The skills of one person on this computer, as files."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @contextlib.contextmanager
    def _at(self, name: str, *more: str, make: bool = False) -> Generator[int]:
        """A folder below the root, opened step by step without a link on the way.

        Yields:
            The open folder.
        """
        if make:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        here = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            for part in (name, *more) if name else more:
                if make:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(part, 0o700, dir_fd=here)
                inner = os.open(part, _OPEN, dir_fd=here)
                os.close(here)
                here = inner
            yield here
        finally:
            os.close(here)

    def names(self) -> list[str]:
        """The folders that could be a skill; none when there is no folder yet."""
        try:
            with os.scandir(self.root) as entries:
                found = [
                    each.name
                    for each in entries
                    if not each.name.startswith(".") and each.name not in IGNORED and each.is_dir(follow_symlinks=False)
                ]
        except FileNotFoundError:
            return []
        return sorted(found)[:MOST]

    def print(self, name: str) -> list[tuple[str, int, int]]:
        """What a look at a folder tells without opening a file: each path with its size and when it was changed.

        Raises:
            OSError: If it can't be read.
        """
        return sorted((path, info.st_mtime_ns, info.st_size) for path, info in self._files(name))

    def _files(self, name: str, deep: tuple[str, ...] = ()) -> Iterator[tuple[str, os.stat_result]]:
        with self._at(name, *deep) as here, os.scandir(here) as entries:
            found = sorted((each.name, each.stat(follow_symlinks=False)) for each in entries if each.name != _FINDERS)
        for each, info in found:
            path = "/".join((*deep, each))
            if _hidden(each):
                yield path, info
            elif stat.S_ISDIR(info.st_mode) and len(deep) + 1 < MAX_DEPTH:
                yield from self._files(name, (*deep, each))
            else:
                yield path, info

    def read(self, name: str) -> Contents:
        """Everything in the folder of a skill.

        Raises:
            HeinzelError: If the folder can't be read, or has no SKILL.md.
        """
        found = Contents()
        try:
            for path, info in self._files(name):
                if _hidden(path.rpartition("/")[2]):
                    found.leave(path, "hidden")
                elif stat.S_ISLNK(info.st_mode):
                    found.leave(path, "leads somewhere else")
                elif stat.S_ISDIR(info.st_mode):
                    found.leave(path, "too deep")
                elif not stat.S_ISREG(info.st_mode):
                    found.leave(path, "no file")
                else:  # one that is too long too, for it may be from the web
                    raw, outside = self._bytes(name, path)
                    found.outside = found.outside or outside
                    found.take(path, raw)
        except OSError as exc:
            msg = f"The folder “{name}” can't be read: {_reason(exc)}"
            raise HeinzelError(msg) from None
        if SKILL_FILE not in found.texts:
            why = next((each for each in found.left_out if each.startswith(f"{SKILL_FILE}:")), "")
            msg = f"The folder “{name}” has no {SKILL_FILE}" + (f" hz can use ({why})" if why else "")
            raise HeinzelError(msg)
        return found

    def _bytes(self, name: str, path: str) -> tuple[bytes, bool]:
        *folders, last = path.split("/")
        with self._at(name, *folders) as here:
            file = os.open(last, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=here)
        with os.fdopen(file, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise OSError(errno.EINVAL, "no plain file")
            return handle.read(max(MAX_FILE, MAX_SKILL_FILE) + 1), from_outside(handle.fileno())

    def write(self, name: str, texts: Mapping[str, str | None]) -> None:
        """Write files of a skill, each whole; None takes one away. SKILL.md comes last, for it names the others.

        Raises:
            HeinzelError: If one can't be written.
        """
        try:
            for path in sorted(texts, key=lambda each: (each == SKILL_FILE, each)):
                *folders, last = path.split("/")
                text = texts[path]
                with self._at(name, *folders, make=True) as here:
                    if text is None:
                        with contextlib.suppress(FileNotFoundError):
                            os.unlink(last, dir_fd=here)
                    else:
                        self._put(here, last, text)
        except OSError as exc:
            msg = f"The skill could not be written: {_reason(exc)}"
            raise HeinzelError(msg) from None

    @staticmethod
    def _put(here: int, last: str, text: str) -> None:
        beside = f".{secrets.token_hex(6)}.tmp"
        file = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=here)
        try:
            with os.fdopen(file, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.rename(beside, last, src_dir_fd=here, dst_dir_fd=here)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(beside, dir_fd=here)

    def there(self, name: str) -> bool:
        """Whether something has this name already."""
        return os.path.lexists(self.root / name)

    def in_trash(self, skill: str) -> bool:
        """Whether the folder of this skill lies in the trash."""
        return os.path.lexists(self.root / TRASH / skill)

    def rename(self, name: str, to: str) -> None:
        """Give the folder of a skill another name.

        Raises:
            HeinzelError: If that name is taken, or it can't be done.
        """
        if self.there(to):
            msg = f"A folder “{to}” is there already; take another name"
            raise HeinzelError(msg)
        self._move(self.root / name, self.root / to)

    def throw_away(self, name: str, skill: str) -> None:
        """Put the folder of a skill into the trash, with all that is in it. One that is gone is fine."""
        if self.there(name):
            trash = self.root / TRASH
            trash.mkdir(mode=0o700, exist_ok=True)
            shutil.rmtree(trash / skill, ignore_errors=True)
            self._move(self.root / name, trash / skill)

    def bring_back(self, skill: str, name: str) -> bool:
        """Take a folder out of the trash; False when it is not there any more."""
        place = self.root / TRASH / skill
        if place.is_symlink() or not place.is_dir():
            return False
        self._move(place, self.root / name)
        return True

    def drop(self, skill: str) -> None:
        """Delete a folder in the trash for good."""
        shutil.rmtree(self.root / TRASH / skill, ignore_errors=True)

    @staticmethod
    def _move(one: Path, to: Path) -> None:
        try:
            one.rename(to)
        except OSError as exc:
            msg = f"The folder of the skill could not be moved: {_reason(exc)}"
            raise HeinzelError(msg) from None


def from_place(place: Path) -> tuple[str, Contents]:
    """A skill somebody wants to bring in, and its name there: its folder, its SKILL.md, or it packed in a file.

    Raises:
        HeinzelError: If there is no skill.
    """
    place = place.expanduser()
    if place.name == SKILL_FILE:
        place = place.parent
    if place.is_dir():
        real = place.resolve()
        return real.name, SkillFolder(real.parent).read(real.name)
    if place.is_file() and place.stat().st_size <= _PACKED:
        return place.stem, unpacked(place.read_bytes())
    msg = f"There is no skill at {place}: name its folder, its {SKILL_FILE}, or a .skill or .zip file with it"
    raise HeinzelError(msg)


def unpacked(raw: bytes) -> Contents:
    """The files of a skill packed as .zip or .skill.

    Raises:
        HeinzelError: If it is no such file, or no skill is in it.
    """
    found = Contents(outside=True)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as packed:
            files = [each for each in packed.infolist() if not each.is_dir()]
            tops = [
                each.filename
                for each in files
                if _seen(each.filename) and PurePosixPath(each.filename).name == SKILL_FILE
            ]
            top = min(tops, key=len, default="").removesuffix(SKILL_FILE)
            for each in files[: 4 * MAX_FILES]:
                path = each.filename.removeprefix(top)
                if not each.filename.startswith(top):
                    continue
                if not _seen(each.filename):
                    found.leave(path, "hidden")
                elif stat.S_ISLNK(each.external_attr >> 16):
                    found.leave(path, "leads somewhere else")
                elif each.file_size > MAX_FILE:
                    found.leave(path, "too long")
                else:
                    with packed.open(each) as handle:
                        found.take(path, handle.read(MAX_FILE + 1))
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, ValueError):
        msg = "This file can't be opened as a packed skill"
        raise HeinzelError(msg) from None
    if SKILL_FILE not in found.texts:
        msg = f"There is no {SKILL_FILE} in this file"
        raise HeinzelError(msg)
    return found


def given(files: Mapping[str, str]) -> Contents:
    """The files of a skill as an app sends them, by their path.

    Raises:
        HeinzelError: If no skill is among them.
    """
    found = Contents(outside=True)
    tops = [path for path in files if _seen(path) and PurePosixPath(path).name == SKILL_FILE]
    top = min(tops, key=len, default="").removesuffix(SKILL_FILE)
    for path, text in sorted(files.items(), key=lambda each: (each[0] != f"{top}{SKILL_FILE}", each[0])):
        if not path.startswith(top):
            continue
        if _seen(path):
            found.take(path.removeprefix(top), text.encode(errors="replace"))
        else:
            found.leave(path.removeprefix(top), "hidden")
    if SKILL_FILE not in found.texts:
        msg = f"There is no {SKILL_FILE} among these files" + (f": {found.left_out[0]}" if found.left_out else "")
        raise HeinzelError(msg)
    return found


def _hidden(name: str) -> bool:
    return name.startswith(".") or name in IGNORED


def _seen(path: str) -> bool:
    """Whether it is a path below the skill that nobody hid."""
    parts = path.split("/")
    return 0 < len(parts) <= MAX_DEPTH + 2 and not any(
        not part or part.startswith(".") or part in IGNORED or "\\" in part or "\x00" in part for part in parts
    )


def away(place: Path) -> None:
    """Remove a file, a link or a folder with all in it."""
    if place.is_symlink() or place.is_file():
        place.unlink()
    else:
        shutil.rmtree(place, ignore_errors=True)


__all__ = ["TRASH", "Contents", "SkillFolder", "away", "from_place", "given", "unpacked"]
