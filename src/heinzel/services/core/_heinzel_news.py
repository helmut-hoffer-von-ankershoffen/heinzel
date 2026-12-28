"""Every change of a Heinzel is told once, where it is written, under a number that only grows.

Whatever writes about a Heinzel, a chat, a job, a terminal, a phone or another program, ends in few places, and those
tell: which Heinzel, and which parts of it. Whoever shows one asks since when it knows, and hears what came after.

The newest number of each Heinzel's parts stands in one file beside the owner's sessions, so that every process knows
it. A number is the time in milliseconds, or one more than the last if that is later: so it goes on growing also when
the file is lost, and a page can hold it. The file holds ids, names of parts and numbers, and nothing about anybody.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import contextlib
import fcntl
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Self

from heinzel.services.core._logging import get_logger, log_event

FILE: Final = "heinzel-news.json"
LOCK: Final = "heinzel-news.lock"
LOOK_SECONDS: Final = 0.25
"""How soon a change of another process is heard: one look at a file's time."""
KEPT_MS: Final = 24 * 60 * 60 * 1000
"""How long the file knows what was told; whoever was away for longer reads everything anew."""
_WAIT: Final = 2.0
"""How long a word waits for the ones before it. Without it the change stands all the same; the list finds it."""

log = get_logger("news")


@dataclass(frozen=True, slots=True)
class Word:
    """What was told: under which number, of whom ("" is no one Heinzel), and which parts."""

    number: int
    session: str
    parts: tuple[str, ...]


@dataclass(slots=True)
class _Kept:
    """What the file holds."""

    number: int = 0
    first: int = 0
    """The number the file began with: one before it is from a file that is lost."""
    gone: int = 0
    """The newest number that was forgotten since."""
    told: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])


_HERE: ContextVar[tuple[list[Word], ...]] = ContextVar("hz_told_here", default=())
_ears: set["Ear"] = set()
_guard = threading.Lock()
_seen: dict[str, tuple[tuple[int, int, int], int]] = {}
"""The number in the file, by its folder, as long as it is this very file."""


def _now() -> int:
    return time.time_ns() // 1_000_000


def _whole(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def _read(root: Path) -> _Kept:
    """What was told so far; nothing where the file is missing or can't be read."""
    try:
        with (root / FILE).open(encoding="utf-8") as handle:
            found: Any = json.load(handle)
        told = {
            str(session): {str(part): _whole(number) for part, number in parts.items()}
            for session, parts in found["told"].items()
        }
        return _Kept(_whole(found["number"]), _whole(found["first"]), _whole(found["gone"]), told)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return _Kept()


def _write(root: Path, kept: _Kept) -> None:
    """Replace the file whole. It is not forced to the disk: after a crash the numbers go on with the time."""
    beside = root / f".{FILE}.{secrets.token_hex(6)}"
    text = json.dumps(
        {"number": kept.number, "first": kept.first, "gone": kept.gone, "told": kept.told}, separators=(",", ":")
    )
    opened = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(opened, "w", encoding="utf-8") as handle:
            handle.write(text)
        beside.replace(root / FILE)
    finally:
        beside.unlink(missing_ok=True)


@contextlib.contextmanager
def _alone(root: Path) -> Generator[None]:
    """One word at a time, in any process.

    Yields:
        Nothing, while nobody else tells.

    Raises:
        TimeoutError: If somebody else holds it for too long.
    """
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    opened = os.open(root / LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        until = time.monotonic() + _WAIT
        while True:
            try:
                fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise TimeoutError from None
                time.sleep(0.002)
        yield
    finally:
        os.close(opened)


def _forget(kept: _Kept, before: int) -> None:
    """Drop what was told so long ago that nobody asks from there any more."""
    for session, parts in list(kept.told.items()):
        old = [number for number in parts.values() if number < before]
        if not old:
            continue
        kept.gone = max(kept.gone, *old)
        kept.told[session] = {part: number for part, number in parts.items() if number >= before}
        if not kept.told[session]:
            del kept.told[session]


def tell(root: Path, session: str, *parts: str) -> int:
    """Say that these `parts` of a Heinzel changed; `session` "" where it is about no one Heinzel. The new number.

    Told after the change is written, so whoever hears it reads the change. A word that can't be written never undoes
    what it is about: it is logged, and the windows find the change with their next look at the list.
    """
    if not parts:
        return number(root)
    try:
        with _alone(root):
            kept, now = _read(root), _now()
            kept.number = max(kept.number + 1, now)
            kept.first = kept.first or kept.number
            kept.told.setdefault(session, {}).update(dict.fromkeys(parts, kept.number))
            _forget(kept, now - KEPT_MS)
            _write(root, kept)
    except OSError as exc:  # a TimeoutError is one, too
        log_event(log, "heinzel.news.untold", level=logging.WARNING, error_type=type(exc).__name__)
        return number(root)
    word = Word(kept.number, session, tuple(dict.fromkeys(parts)))
    for heard in _HERE.get():
        heard.append(word)
    with _guard:
        listening = [ear for ear in _ears if ear.root == root]
    for ear in listening:
        ear.wake()
    return word.number


def number(root: Path) -> int:
    """The newest number; 0 before the first word. One look at the file's time, and it is read only when it changed."""
    try:
        info = (root / FILE).stat()
    except OSError:
        return 0
    sign, key = (info.st_ino, info.st_mtime_ns, info.st_size), str(root)
    known = _seen.get(key)
    if known is not None and known[0] == sign:
        return known[1]
    found = _read(root).number
    _seen[key] = (sign, found)  # a newer file than the one looked at has another sign, so it is read once more
    return found


def since(root: Path, number: int) -> tuple[Word, ...] | None:
    """What was told after `number`, one word for each Heinzel, the oldest first; 0 is before the first word.

    None when nobody can say: the number is from before what the file knows, or from another file. Take everything then.
    """
    kept = _read(root)
    if number > kept.number or number < kept.gone or 0 < number < kept.first:
        return None
    found = list[Word]()
    for session, parts in kept.told.items():
        if new := {part: told for part, told in parts.items() if told > number}:
            found.append(Word(max(new.values()), session, tuple(new)))
    return tuple(sorted(found, key=lambda word: word.number))


@contextlib.contextmanager
def told_here() -> Generator[list[Word]]:
    """Hear what this very call tells, also from the threads it starts with its own context.

    Yields:
        The words, as they are told; whoever else tells meanwhile is not among them.
    """
    heard = list[Word]()
    before = _HERE.set((*_HERE.get(), heard))
    try:
        yield heard
    finally:
        _HERE.reset(before)


class Ear:
    """Waits for the next word: at once for one of this process, and a quarter of a second for one of another."""

    def __init__(self, root: Path) -> None:
        """Hear everything after the newest number of now. Made and used in one event loop."""
        self.root = root
        self.heard = number(root)
        """The newest number this one has answered for."""
        self._loop = asyncio.get_running_loop()
        self._woken = asyncio.Event()

    def __enter__(self) -> Self:
        """Listen."""
        with _guard:
            _ears.add(self)
        return self

    def __exit__(self, *_: object) -> None:
        """Listen no more."""
        with _guard:
            _ears.discard(self)

    def wake(self) -> None:
        """Look now; from any thread."""
        with contextlib.suppress(RuntimeError):  # its loop is closed: nobody waits there any more
            self._loop.call_soon_threadsafe(self._woken.set)

    async def wait(self, seconds: float) -> bool:
        """Whether something was told since this last said so: as soon as it is, or False after `seconds`."""
        until = self._loop.time() + seconds
        while True:
            self._woken.clear()  # before the look: what is told during it wakes the wait below
            if (now := number(self.root)) != self.heard:
                self.heard = now
                return True
            if (left := until - self._loop.time()) <= 0:
                return False
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._woken.wait(), min(left, LOOK_SECONDS))


__all__ = ["FILE", "LOOK_SECONDS", "Ear", "Word", "number", "since", "tell", "told_here"]
