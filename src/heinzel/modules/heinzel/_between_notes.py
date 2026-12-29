"""The notes of one workspace as files, and the copies another workspace keeps of them (ADR 0219).

Each workspace writes its own folder; the folder of the copies is written here and nowhere else. A note is compared by
the hash of what stands in it. A path that comes from another workspace becomes a file only when each part of it is one
plain name: nothing hidden, no way up, no character nobody sees. Every folder on the way is opened from the one above it
and links are refused, so nothing leads out of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import errno
import hashlib
import os
import secrets
import stat
from collections.abc import Generator, Iterable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import MOST_NOTE, MOST_NOTES, NoteName
from heinzel.modules.heinzel._note_folder import RESERVED
from heinzel.modules.heinzel._this_workspace import same_name
from heinzel.spec._text import clean_text

TRASH: Final = ".trash"
"""Beside the folders of the workspaces, with a folder for each: the same trash the notes of this workspace go to."""
_SUFFIX: Final = ".md"
_MOST_NAME: Final = 200
_DEEPEST: Final = 8
_FORBIDDEN: Final = frozenset('/\\:*?"<>|\n\t')
_FOLDER: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def plain(name: str) -> bool:
    """Whether a file or a folder may be called so here, whoever says it."""
    return (
        bool(name)
        and name == name.strip(" .")
        and len(name.encode("utf-8", "replace")) <= _MOST_NAME
        and name == clean_text(name)
        and not _FORBIDDEN.intersection(name)
    )


def plain_path(path: str) -> bool:
    """Whether this is the path of a note inside its folder: `Nele.md`, or `Travel/Paris.md`."""
    parts = path.split("/")
    return (
        len(parts) <= _DEEPEST and path.endswith(_SUFFIX) and all(map(plain, [*parts, parts[-1].removesuffix(_SUFFIX)]))
    )


def usable(notes: Iterable[NoteName]) -> dict[str, NoteName]:
    """The notes that can stand beside each other in one folder, by name."""
    seen, kept = set[str](), dict[str, NoteName]()
    for note in notes:
        if plain_path(note.path) and same_name(note.path) not in seen:
            seen.add(same_name(note.path))
            kept[note.path] = note
    return kept


def digest(notes: Iterable[NoteName]) -> str:
    """All of them in one hash: another one means that something changed."""
    told = "\n".join(sorted(f"{each.sha256} {each.path}" for each in notes))
    return hashlib.sha256(told.encode()).hexdigest()


class _UnreadError(Exception):
    """One note is there and can't be read now."""

    def __init__(self, path: str, why: OSError) -> None:
        super().__init__(why.strerror or type(why).__name__)
        self.path = path


class NoteFiles:
    """The Markdown files below one folder."""

    def __init__(self, folder: Path) -> None:
        """`folder` may not exist yet."""
        self.folder = folder
        self._hashes = dict[str, tuple[tuple[int, int, int], str]]()

    @contextlib.contextmanager
    def _inside(self, folders: Sequence[str] = (), *, make: bool = False) -> Generator[int]:
        """The folder, or one below it, each opened from the one above.

        Yields:
            The open folder.
        """
        inside = os.open(self.folder, _FOLDER)
        try:
            for each in folders:
                if make:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(each, 0o700, dir_fd=inside)
                deeper = os.open(each, _FOLDER, dir_fd=inside)
                os.close(inside)
                inside = deeper
            yield inside
        finally:
            os.close(inside)

    def names(self) -> dict[str, NoteName]:
        """Every note with its hash. One that is no text, too large or oddly named is not there.

        Raises:
            HeinzelError: If the folder is not there, or it or a note can't be read now: that is not the same as gone.
        """
        try:
            found = list(self._below(()))
        except _UnreadError as exc:
            msg = f"The note {exc.path} can't be read: {exc}. Until then no change of a note goes anywhere"
            raise HeinzelError(msg) from exc
        except OSError as exc:
            msg = f"The folder of the notes can't be read: {exc.strerror or type(exc).__name__}"
            raise HeinzelError(msg) from exc
        if len(found) > MOST_NOTES:
            msg = f"More than {MOST_NOTES:,} notes can't go to another workspace"
            raise HeinzelError(msg)
        return usable(found)

    def _below(self, folders: tuple[str, ...]) -> Iterator[NoteName]:
        deeper = list[str]()
        with self._inside(folders) as inside:
            for name in sorted(os.listdir(inside)):  # noqa: PTH208 - of the folder that is open
                if not plain(name) or name in RESERVED:  # each workspace makes its own lists
                    continue
                info = os.stat(name, dir_fd=inside, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    deeper.append(name)
                elif stat.S_ISREG(info.st_mode) and (note := self._name("/".join([*folders, name]), inside, info)):
                    yield note
        for name in deeper if len(folders) < _DEEPEST - 1 else []:
            yield from self._below((*folders, name))

    def _name(self, path: str, inside: int, info: os.stat_result) -> NoteName | None:
        if not plain_path(path) or info.st_size > MOST_NOTE:
            return None
        known = (info.st_ino, info.st_size, info.st_mtime_ns)
        if (kept := self._hashes.get(path)) is not None and kept[0] == known:
            return NoteName(path=path, sha256=kept[1], size=info.st_size)
        try:
            raw = _read(path.rsplit("/", 1)[-1], inside)
            if raw is None:
                return None
            raw.decode()
        except UnicodeDecodeError:
            return None
        except OSError as exc:
            raise _UnreadError(path, exc) from exc
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) == info.st_size:
            self._hashes[path] = (known, digest)
        return NoteName(path=path, sha256=digest, size=len(raw))

    def gone(self, path: str) -> bool:
        """Whether there is no note of this name any more; one that can't be looked for is not gone."""
        *folders, name = path.split("/")
        try:
            with self._inside(folders) as inside:
                os.stat(name, dir_fd=inside, follow_symlinks=False)
        except (FileNotFoundError, NotADirectoryError):
            return True
        except OSError:
            return False
        return False

    def text(self, note: NoteName) -> str | None:
        """What stands in a note; None when it is another by now."""
        *folders, name = note.path.split("/")
        try:
            with self._inside(folders) as inside:
                raw = _read(name, inside)
        except OSError:
            return None
        if raw is None or hashlib.sha256(raw).hexdigest() != note.sha256:
            return None
        return raw.decode()


def _read(name: str, inside: int) -> bytes | None:
    """A plain file of an open folder; None when it is anything else, too large, or gone.

    Raises:
        OSError: If it is there and can't be read now.
    """
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=inside)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno == errno.ELOOP:  # a link lies in its place
            return None
        raise
    with os.fdopen(descriptor, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return None
        raw = handle.read(MOST_NOTE + 1)
    return raw if len(raw) <= MOST_NOTE else None


class Copies(NoteFiles):
    """The copies of another workspace's notes: written here only, in a folder of that workspace's name."""

    def __init__(self, root: Path, workspace: str) -> None:
        """`root`: the folder of all notes; `workspace`: the folder in it, which is not this workspace's own."""
        super().__init__(root / workspace)
        self._trash = root / TRASH / workspace

    def put(self, note: NoteName, text: str) -> None:
        """Write a copy, whole or not at all.

        Raises:
            HeinzelError: If this is not what the note's hash says, or it can't be written.
        """
        raw = text.encode()
        if not plain_path(note.path) or hashlib.sha256(raw).hexdigest() != note.sha256:
            msg = "A note came differently than it was announced"
            raise HeinzelError(msg)
        *folders, name = note.path.split("/")
        partial = f".{secrets.token_hex(8)}.partial"
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with self._inside(folders, make=True) as inside:
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                try:
                    with os.fdopen(os.open(partial, flags, 0o600, dir_fd=inside), "wb") as handle:
                        handle.write(raw)
                    os.rename(partial, name, src_dir_fd=inside, dst_dir_fd=inside)
                finally:
                    with contextlib.suppress(OSError):
                        os.unlink(partial, dir_fd=inside)
        except OSError as exc:
            msg = f"A note from another workspace can't be saved: {exc.strerror or type(exc).__name__}"
            raise HeinzelError(msg) from exc

    def begin(self) -> None:
        """Start with an empty folder: whatever lies there is of an earlier connection, or of nobody known.

        It goes into the trash as a whole, also what no list of notes would name.

        Raises:
            HeinzelError: If it can't be moved.
        """
        aside = self._trash / f"{datetime.now(UTC):%Y-%m-%d %H%M%S} {secrets.token_hex(2)}"
        try:
            self.folder.lstat()
            self._trash.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.folder.rename(aside)
        except FileNotFoundError:
            return
        except OSError as exc:
            msg = f"What lies in the folder for another workspace's notes can't be moved: {exc.strerror}"
            raise HeinzelError(msg) from exc

    def drop(self, path: str) -> None:
        """Put a copy into the trash; nothing to do when it is gone already.

        Raises:
            HeinzelError: If it can't be moved.
        """
        if not plain_path(path):
            return
        *folders, name = path.split("/")
        aside = f"{name.removesuffix(_SUFFIX)} {datetime.now(UTC):%Y-%m-%d %H%M%S} {secrets.token_hex(2)}{_SUFFIX}"
        try:
            self._trash.mkdir(mode=0o700, parents=True, exist_ok=True)
            trash = os.open(self._trash, _FOLDER)
            try:
                with self._inside(folders) as inside:
                    os.rename(name, aside, src_dir_fd=inside, dst_dir_fd=trash)
            finally:
                os.close(trash)
        except FileNotFoundError:
            return
        except OSError as exc:
            msg = f"A copied note can't be put into the trash: {exc.strerror or type(exc).__name__}"
            raise HeinzelError(msg) from exc
