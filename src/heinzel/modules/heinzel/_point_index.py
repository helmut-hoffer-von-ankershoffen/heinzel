"""The names of the files below a folder, kept in memory so that a list can filter while somebody types (ADR 0232).

A folder's time on the disk is another one as soon as a name in it comes or goes. So a second look opens each folder and
lists only those whose time is new. No file is ever opened. Every folder is opened from the one above it and never
through a link; what `_thing_folder` leaves out stays out here too.

A look runs beside the question. Whoever asks waits a moment for it and then takes what is there.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._thing_folder",
]

import contextvars
import heapq
import os
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from itertools import chain, islice
from pathlib import Path
from typing import Final, NamedTuple

from heinzel.modules.heinzel._note_folder import RESERVED
from heinzel.modules.heinzel._thing_folder import is_hidden, opened_below

MOST_NAMES: Final = 50_000
_DEEPEST: Final = 12
_LONGEST: Final = 20.0
"""Seconds one look takes at most."""
_FRESH: Final = 1.0
"""Seconds a look counts as the newest state: nobody types faster than names have to be right."""
_SHOWN_EARLY: Final = 2_000
"""After so many new names the first look shows what it has."""
_KEPT: Final = 32
"""How many lists stay in memory."""
_FEW: Final = 5
"""With fewer finds than this, letters may also stand apart in a name."""
_APART: Final = 3
NO_FIT: Final = 9


class Entry(NamedTuple):
    """One name in a list."""

    path: str
    """From the top of its folder, `/` between the names."""
    name: str
    flat: str
    """The name as it is compared: no capitals, no accents."""
    flat_path: str
    folder: bool
    changed: float


class _Folder(NamedTuple):
    stamp: int
    entries: list[Entry]
    folders: list[str]


def flat(text: str) -> str:
    """A text as it is compared."""
    if text.isascii():
        return text.lower()
    return "".join(each for each in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(each))


def entry(name: str, path: str = "", *, folder: bool = False, changed: float = 0.0) -> Entry:
    """A name for a list."""
    path = path or name
    return Entry(path, name, flat(name), flat(path), folder, changed)


class Kept:
    """A list that is made anew beside the question when it is no longer fresh."""

    def __init__(self, make: Callable[[], Sequence[Entry]] | None = None) -> None:
        """`make`: makes the whole list; it runs in a thread, with the context of whoever asked."""
        self._make = make
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._looking = False
        self._at = -_LONGEST
        self.entries: Sequence[Entry] = ()

    def begin(self) -> None:
        """Begin another look, unless one runs or the last one is fresh."""
        with self._lock:
            if self._looking or time.monotonic() - self._at < _FRESH:
                return
            self._looking = True
            self._ready.clear()
        threading.Thread(target=contextvars.copy_context().run, args=(self._run,), daemon=True).start()

    def _run(self) -> None:
        try:
            self.entries = self.look()
        except Exception:  # noqa: BLE001 - what can't be read is not in the list; its own page says why
            self.entries = ()
        finally:
            with self._lock:
                self._looking, self._at = False, time.monotonic()
            self._ready.set()

    def look(self) -> Sequence[Entry]:
        """Make the list."""
        return self._make() if self._make is not None else ()

    def wait(self, until: float) -> bool:
        """Wait for the look that runs; whether it still does at `until`."""
        with self._lock:
            if not self._looking:
                return False
        return not self._ready.wait(max(0.0, until - time.monotonic()))


class Names(Kept):
    """The files and folders below one folder."""

    def __init__(self, top: Path, parts: tuple[str, ...] = (), ending: str = "") -> None:
        """`top`: opened as it is; `parts`: the way down from it. `ending`: only files that end so, and no folders."""
        super().__init__()
        self._top, self._parts, self._ending = top, parts, ending
        self._known = dict[str, _Folder]()

    def look(self) -> Sequence[Entry]:
        """Go through the folders, and list those that are different."""
        before, now = self._known, dict[str, _Folder]()
        self._until, self._count, self._told = time.monotonic() + _LONGEST, 0, 0
        try:
            with opened_below(self._top, self._parts) as here:
                self._into(here, "", 0, before, now)
        except OSError:
            now = {}  # it was moved, closed, or a link stands there now
        self._known = now
        return _all(now)

    def _into(self, here: int, path: str, deep: int, before: dict[str, _Folder], now: dict[str, _Folder]) -> None:
        stamp = os.fstat(here).st_mtime_ns
        known = before.get(path)
        if known is None or known.stamp != stamp:
            known = self._listed(here, path, stamp)
        now[path] = known
        self._count += len(known.entries)
        if not before and self._count - self._told > _SHOWN_EARLY:
            self._told = self._count
            self.entries = _all(now)
        if deep >= _DEEPEST:
            return
        for name in known.folders:
            if self._count >= MOST_NAMES or time.monotonic() > self._until:
                return
            try:
                below = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=here)
            except OSError:
                continue
            try:
                self._into(below, f"{path}/{name}" if path else name, deep + 1, before, now)
            except OSError:
                continue
            finally:
                os.close(below)

    def _listed(self, here: int, path: str, stamp: int) -> _Folder:
        entries, folders, above = list[Entry](), list[str](), f"{path}/" if path else ""
        flat_above = flat(above)
        with os.scandir(here) as found:
            for each in found:
                name = each.name
                if is_hidden(name) or not name.isprintable():
                    continue
                folder = each.is_dir(follow_symlinks=False)
                if folder:
                    folders.append(name)
                    if self._ending:
                        continue
                elif not each.is_file(follow_symlinks=False) or (
                    self._ending and (not name.lower().endswith(self._ending) or name in RESERVED)
                ):
                    continue
                try:
                    changed = each.stat(follow_symlinks=False).st_mtime
                except OSError:
                    continue
                low = flat(name)
                entries.append(Entry(above + name, name, low, flat_above + low, folder, changed))
        return _Folder(stamp, entries, sorted(folders))


def _all(folders: dict[str, _Folder]) -> list[Entry]:
    return list(islice(chain.from_iterable(folder.entries for folder in folders.values()), MOST_NAMES))


# Finding --------------------------------------------------------------------------------------------------------------


def fit(each: Entry, words: str, parts: Sequence[str]) -> int:
    """How well a name fits, 0 the best; `NO_FIT` when it doesn't. `words` and `parts` are flat."""
    name = each.flat
    at = name.find(words)
    if at == 0:
        return 0 if name == words or name.rpartition(".")[0] == words else 1
    if at > 0:
        return 2 if not name[at - 1].isalnum() else 3
    if len(parts) == 1 and parts[0] == words:
        return 5 if words in each.flat_path else NO_FIT
    if all(part in name for part in parts):
        return 4
    return 5 if all(part in each.flat_path for part in parts) else NO_FIT


def best(entries: Iterable[Entry], words: str, most: int) -> list[tuple[int, Entry]]:
    """The names that fit, each with how well it does; without words the newest files."""
    words = " ".join(flat(words).split())
    if not words:
        newest = heapq.nlargest(most, (each for each in entries if not each.folder), key=lambda each: each.changed)
        return [(0, each) for each in newest]
    parts = words.split()
    there = list(entries)
    found = [(how, each) for each in there if (how := fit(each, words, parts)) != NO_FIT]
    if len(found) < _FEW and len(words) >= _APART and " " not in words:
        apart = re.compile("[^/]*?".join(map(re.escape, words)))
        had = {each.path for _, each in found}
        found += [(6, each) for each in there if each.path not in had and apart.search(each.flat)]
    return heapq.nsmallest(most, found, key=lambda each: (each[0], -each[1].changed, len(each[1].path), each[1].path))


# Which are in memory --------------------------------------------------------------------------------------------------

_lists = dict[tuple[object, ...], Kept]()
_lists_lock = threading.Lock()


def kept(key: tuple[object, ...], make: Callable[[], Kept]) -> Kept:
    """The list with this name; the ones nobody asked for longest are forgotten."""
    with _lists_lock:
        found = _lists.pop(key, None) or make()
        _lists[key] = found  # the last one now
        while len(_lists) > _KEPT:
            del _lists[next(iter(_lists))]
        return found


__all__ = ["MOST_NAMES", "NO_FIT", "Entry", "Kept", "Names", "best", "entry", "fit", "flat", "kept"]
