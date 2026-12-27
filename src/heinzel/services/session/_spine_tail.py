"""What was added to a journal since somebody read it, for whoever keeps what the records before it say (ADR 0049).

`_spine_memory` hands out all records of a journal, and forgets one that is too long. Who only wants to know what is
new would go through all of them again for one more line. Here a journal is remembered by how long it was, the hash of
all its bytes and its last few records: as sure as there, for a line counts only behind the very bytes that were read.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel.services.session._session_folders import is_at
from heinzel.services.session._session_io import child, directory, identifier, open_file
from heinzel.services.session._session_lines import follow
from heinzel.services.session._spine_memory import _seal as seal_of  # pyright: ignore[reportPrivateUsage]
from heinzel.services.session._spine_memory import _stamp as stamp_of  # pyright: ignore[reportPrivateUsage]
from heinzel.spec._errors import HeinzelError
from heinzel.spec._session import SessionEvent, SessionRead

if TYPE_CHECKING:
    from _hashlib import HASH

    from heinzel.services.session._session_store import SessionStore
    from heinzel.services.session._spine_memory import Key, Seal, Stamp

LAST: Final = 256
"""So many of the last records are kept: enough for all who read a journal now and then while others write into it."""
_JOURNALS: Final = 64
_TRIES: Final = 5
"""So often a journal is looked at again that others write into at this very moment; then all of it is read."""

type At = tuple[int, str | None]
"""Where in a journal somebody stands: the number of the last record they know, and its hash."""
BEGIN: Final[At] = (0, None)


@dataclass(frozen=True, slots=True)
class More:
    """What comes after a place in a journal."""

    events: list[SessionEvent]
    at: At
    """Where whoever has gone through them stands."""
    anew: bool = False
    """These are all records from the first on: what was known before does not hold any more."""
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class _Tail:
    size: int
    digest: "HASH"
    at: At
    before: At
    """Where the first of `events` begins."""
    events: tuple[SessionEvent, ...]
    hashes: tuple[str, ...]
    stamp: "Stamp"
    seal: "Seal | None" = None

    def after(self, at: At) -> list[SessionEvent] | None:
        """The records behind `at`; None when they are not kept any more, or when nobody ever stood there."""
        first = at[0] - self.before[0]
        if not 0 <= first <= len(self.events):
            return None
        there = self.hashes[first - 1] if first else self.before[1]
        return list(self.events[first:]) if there == at[1] else None


class TailMemory:
    """The ends of the journals this process read last."""

    def __init__(self) -> None:
        """Remember nothing yet."""
        self._tails: OrderedDict[Key, _Tail] = OrderedDict()
        self._guard = threading.Lock()

    def get(self, key: "Key") -> _Tail | None:
        """What is known of a journal."""
        with self._guard:
            return self._tails.get(key)

    def keep(self, key: "Key", tail: _Tail | None) -> None:
        """Remember this of it from now on; None: nothing."""
        with self._guard:
            self._tails.pop(key, None)
            if tail is not None:
                self._tails[key] = tail
                while len(self._tails) > _JOURNALS:
                    self._tails.popitem(last=False)

    def appended(self, root: Path, session: str, line: bytes, info: os.stat_result) -> None:
        """The index knows this further line, with which the file is as `info` says."""
        key = str(root), session
        known = self.get(key)
        if known is None:
            return
        event = SessionEvent.model_validate_json(line)
        if known.size + len(line) != info.st_size or (event.seq - 1, event.prev) != known.at:
            self.keep(key, None)
            return
        digest = known.digest.copy()
        digest.update(line)
        self.keep(key, _with(known, digest, [event], [hashlib.sha256(line).hexdigest()], stamp_of(info)))


def _with(known: _Tail, digest: "HASH", events: list[SessionEvent], hashes: list[str], stamp: "Stamp") -> _Tail:
    """The end of a journal that went on with these records."""
    every, their = (*known.events, *events), (*known.hashes, *hashes)
    cut = max(len(every) - LAST, 0)
    before = (known.before[0] + cut, their[cut - 1]) if cut else known.before
    at = (known.at[0] + len(events), their[-1] if their else known.at[1])
    return _Tail(stamp[2], digest, at, before, every[cut:], their[cut:], stamp)


TAILS: Final = TailMemory()


def further(store: "SessionStore", session: str, at: At = BEGIN) -> More:
    """What was written into a journal behind `at`, as sure as `SessionStore.read` says it.

    Raises:
        HeinzelError: If the id or file is unsafe.
        FileNotFoundError: If there is no such journal.
    """
    identifier(session)
    key = str(store.root), session
    known = TAILS.get(key)
    if known is not None and known.seal is not None and seal_of(*key, "session.jsonl") == known.seal:
        events = known.after(at)
        if events is not None:
            return More(events, known.at)
    found = row = None
    with directory(store.root) as root:
        for _ in range(_TRIES):
            found = _scanned(root, session, known)
            # The lines count once the index knows the very file they were read from.
            row = store._asked(root, session, lambda _index, rows: rows.get(session))  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
            if found is None or is_at(row, found[0].stamp, found[0].at) or (row is not None and row["problem"]):
                break  # else it went on between the two looks
    if found is not None and is_at(row, found[0].stamp, found[0].at):
        tail, read = found
        seal = seal_of(*key, "session.jsonl")
        tail = replace(tail, seal=seal if seal is not None and seal[-1] == tail.stamp else None)
        TAILS.keep(key, tail)
        events = tail.after(at)
        if events is not None:
            return More(events, tail.at)
        if read is not None:
            return More(read, tail.at, anew=True)
    whole = store.read(session)
    stands = len(whole.events), whole.hashes[-1] if whole.hashes else None
    return More(whole.events, stands, anew=True, problem=whole.problem)


def _scanned(root: int, session: str, known: _Tail | None) -> tuple[_Tail, list[SessionEvent] | None] | None:
    """The journal as it is now, and all its records if it had to be gone through from the first on.

    Raises:
        FileNotFoundError: If there is none.
    """
    try:
        with child(root, session) as folder:
            descriptor = open_file(folder, "session.jsonl", os.O_RDONLY)
            with os.fdopen(descriptor, "rb") as handle:
                stamp, digest = stamp_of(os.fstat(descriptor)), hashlib.sha256()
                if known is not None:
                    digest.update(handle.read(known.size))
                    if digest.digest() != known.digest.digest():
                        handle.seek(0)
                        known, digest = None, hashlib.sha256()
                read, size = SessionRead(), known.size if known is not None else 0
                lines = follow(handle, read, known.at if known is not None else BEGIN)
                while size < stamp[2] and (line := next(lines, None)) is not None:
                    digest.update(line)  # what is written while it is read belongs to the next look
                    size += len(line)
    except FileNotFoundError:
        raise
    except (OSError, HeinzelError):
        return None  # `SessionStore.read` says what is wrong with it
    if read.problem or size != stamp[2]:
        return None
    begun = known or _Tail(0, hashlib.sha256(), BEGIN, BEGIN, (), (), stamp)
    return _with(begun, digest, read.events, read.hashes, stamp), None if known is not None else read.events


__all__ = ["BEGIN", "TAILS", "At", "More", "TailMemory", "further"]
