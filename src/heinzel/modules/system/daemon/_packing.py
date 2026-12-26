"""Packing old receipts, some at a time, so their files stay few and none is lost (ADR 0020).

What is packed is the beginning of a job's chain: it goes on where the job's last pack ends, and stops before a receipt
that nothing follows yet, so a job's newest one keeps its own file. At every moment each receipt is in its own file, in
a pack, or in both with the same content:

1. The pack is written beside its place under another name, with what it held before, and flushed to the disk.
2. It is read back from there. Every receipt must have its id and name the one before it.
3. It takes its place in one step.
4. Only then the single files go, a few at a time, through the index of the runs (`RunReceipts.remove`).
5. At the end of a round the sums of the packs that were read back are noted, so no look reads their receipts again.

Killed anywhere, the next packing finds what is in both and goes on with step 4. One hz packs at a time: a second one
could write a pack from an older look at it, and so lose what the first one added.

An hz that knows no packs takes packed receipts for lost ones and stops the jobs. An update can start from such an hz
(ADR 0180), so the first pack on a machine waits until none is left there (`older_hz`). If one comes back meanwhile, the
waiting begins anew (`_reads_packs`).

A clock that was ahead for a while leaves a receipt whose name says a time that is still to come. It is as old as the
receipts that follow it in its chain, so it is packed with them and doesn't keep them from it.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._ledger",
    "heinzel.modules.system.daemon._left_copy",
    "heinzel.modules.system.daemon._reads_packs",
    "heinzel.modules.system.daemon._runtime",
]

import contextlib
import errno
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote

from heinzel import HeinzelError, __version__
from heinzel.modules.system.daemon._ledger import judged
from heinzel.modules.system.daemon._left_copy import left_copy
from heinzel.modules.system.daemon._reads_packs import SINCE, after_older_hz, version_in
from heinzel.modules.system.daemon._receipt_packs import (
    CHECKED,
    FOLDER,
    FORMAT,
    LARGEST,
    SUFFIX,
    Head,
    Pack,
    checked,
    folder_of,
    opened,
    packs_of,
    proved,
    seal,
    sum_of,
)
from heinzel.modules.system.daemon._runtime import PRIVATE_FILE, fsync_dir, lock, private_dir, write_private
from heinzel.services.core._durable_state import load

if TYPE_CHECKING:
    from heinzel.modules.system.daemon._run_receipts import RunReceipts

AFTER_START = timedelta(minutes=15)
"""How long the background service runs before receipts are packed: its start has enough to do."""
SETTLED = timedelta(days=7)
"""How long an hz that reads packs has run on a machine before the first one is made there: until then a person may
still go back to the version before it, or have it in memory in a window or a tool that nobody closed."""
KEEP = timedelta(days=3)
"""How long a receipt keeps its own file at least."""
ENOUGH = 500
"""How many files must be old enough before any is packed: each time, a job's pack of the month is written anew."""
AT_ONCE = 2000
"""How many receipts one round packs at most."""
FEW = 50
"""How many files go while the runs wait for the index."""
PAUSE = 0.02
"""Seconds between two such times, so that a run that waits gets its turn."""
FULL = 8 * 1024 * 1024
"""A pack of this many bytes gets no more receipts; the month goes on in another one."""
LONGEST_LINE = LARGEST - 3 * FULL
"""A receipt that needs more bytes keeps its own file, and so do those after it. A pack that isn't full gets fewer than
`FULL` bytes and one line more, so none is larger than `LARGEST`."""
LOCK = ".lock"
LONGEST_NAME = 255
"""File systems take no longer name; a job whose folder would need one keeps its single files."""
_ONLY_FSYNC = frozenset({errno.ENOTSUP, errno.EINVAL, errno.ENOTTY})
"""How a disk says that it doesn't know `F_FULLFSYNC`, as some network shares."""
_NAME = re.compile(r"\d{8}T\d{12}-[0-9a-f]{16}\.json")


@contextlib.contextmanager
def _in_plain_words() -> Generator[None]:
    """Say what the disk refuses.

    Yields:
        Nothing.

    Raises:
        HeinzelError: In place of an `OSError` of the block.
    """
    try:
        yield
    except OSError as exc:
        why = f"{exc.strerror or type(exc).__name__}{f' ({exc.filename})' if exc.filename else ''}"
        msg = f"Old receipts can't be packed now: {why}. All of them are still there; the next round tries again."
        raise HeinzelError(msg) from exc


@_in_plain_words()
def older_hz(receipts: Path, state: Path, heartbeat: Mapping[str, object], now: datetime, *, running: bool) -> str:
    """Why an hz that knows no packs may still meet one on this machine; empty once none can.

    `state` is the background service's folder in hz's state folder, `heartbeat` the last sign of life there, and
    `running` whether a service has hz in memory now, also one whose sign of life is late.

    Raises:
        HeinzelError: If the disk refuses the note of when the week began.
        StateUnreadableError: If that note can't be read now; it stays, and the next round asks.
    """
    version = version_in(heartbeat)
    if running and version != __version__:
        return f"The background service still runs hz {version}; it packs after its restart."
    after_older_hz(state, heartbeat)
    if next((receipts / FOLDER).glob(f"*/*{SUFFIX}"), None) is not None:
        return ""  # it would stumble over those already
    if any(path.exists() for path in left_copy(state.parent)):
        return "An update that isn't finished can still go back to the hz before it."
    since = load(state / SINCE, "The note of when hz began to read packed receipts", _began, lambda: None)
    if since is None or since > now:
        since = now
        write_private(state / SINCE, json.dumps({"since": now.isoformat()}) + "\n")
    if now - since < SETTLED:
        return f"Receipts are packed from {since + SETTLED:%Y-%m-%d} on, a week after the first hz that reads packs."
    return ""


def _began(text: str) -> datetime | None:
    """When the week began, as the note says it.

    Raises:
        ValueError: If that is no time with a time zone.
    """
    since = datetime.fromisoformat(json.loads(text)["since"])
    if since.tzinfo is None:
        raise ValueError(text)
    return since


def pack_some(receipts: "RunReceipts", now: datetime) -> int:
    """Pack some of the receipts older than `KEEP`, oldest first; how many files went, 0 if there was nothing to do.

    Raises:
        HeinzelError: If the disk refuses; every receipt is still there.
    """
    with _in_plain_words():
        old, ahead = _old_and_ahead(receipts.directory, now)
        if len(old) < ENOUGH:
            return 0
        with lock(receipts.directory / FOLDER / LOCK) as mine:
            if not mine:  # another hz packs
                return 0
            packed = receipts.directory / FOLDER
            for left in (*packed.glob(f"*/.*{SUFFIX}.*"), *packed.glob(f".{CHECKED}.*")):
                left.unlink(missing_ok=True)  # half written when a packing was killed: only who holds the lock writes
            return _Round(receipts).pack(old, ahead)


def _old_and_ahead(directory: Path, now: datetime) -> tuple[list[str], list[str]]:
    """The files older than `KEEP` by their names and those named after a time to come, each oldest first.

    One named otherwise is not hz's to move.
    """
    before, after = (f"{at:%Y%m%dT%H%M%S%f}" for at in (now - KEEP, now))
    try:
        names = [name for name in os.listdir(directory) if _NAME.fullmatch(name)]  # noqa: PTH208 - names only
    except FileNotFoundError:
        return [], []
    return sorted(name for name in names if name < before), sorted(name for name in names if name > after)


class _BusyError(Exception):
    """A run uses the index just now; what is in a pack and in its own file waits for the next round."""


@dataclass(frozen=True, slots=True)
class _Single:
    """A receipt in a file of its own."""

    file: str
    id: str
    prev: str | None
    line: bytes
    """Its line in a pack."""
    ahead: bool = False
    """Whether its name says a time that is still to come, so only what follows it says how old it is."""

    @property
    def month(self) -> str:
        return f"{self.file[:4]}-{self.file[4:6]}"


class _Round:
    """One round of packing, by whoever holds the lock."""

    def __init__(self, receipts: "RunReceipts") -> None:
        """Nothing is packed yet."""
        self.receipts = receipts
        self.directory = receipts.directory
        self.gone = 0
        self.written: set[Path] = set()
        """The packs this round wrote and read back."""

    def pack(self, old: Sequence[str], ahead: Sequence[str]) -> int:
        """Pack up to `AT_ONCE` of the files `old` and of those `ahead` that come before one of them; how many went.

        A clock that was wrong for a while gave names that sort before those of the receipts they follow. So if nothing
        among the oldest can be packed, more of them are looked at.

        Raises:
            OSError: If the disk refuses.
        """
        look = AT_ONCE
        try:
            with contextlib.suppress(_BusyError):
                self._some(old[:look], ahead[:look])
                while not self.gone and look < max(len(old), len(ahead)):
                    look *= 4
                    self._some(old[:look], ahead[:look])
        finally:  # what one job's disk refuses doesn't take the note from the others
            if self.written:
                with contextlib.suppress(OSError):  # without the note a look takes longer, and finds the same
                    self._note_checked()
        return self.gone

    def _note_checked(self) -> None:
        """Note the sums of all packs whose receipts were checked, those of a lost note after another check.

        Raises:
            OSError: If the note can't be written.
        """
        known, sums = checked(self.directory), set[str]()
        for path in (self.directory / FOLDER).glob(f"*/*{SUFFIX}"):
            with contextlib.suppress(HeinzelError, OSError):  # a damaged pack: the doctor and the job list say so
                if (said := sum_of(path)) not in known and path not in self.written:
                    proved(path, unquote(path.parent.name))
                sums.add(said)
        write_private(self.directory / FOLDER / CHECKED, json.dumps(sorted(sums), indent=0) + "\n")

    def _some(self, old: Sequence[str], ahead: Sequence[str]) -> None:
        """Pack what can be packed of these files, job by job. One job's trouble doesn't keep the others from it.

        Raises:
            OSError: If the disk refused one of them, after the others.
        """
        found: dict[str, list[_Single]] = defaultdict(list)
        for file in (*old, *ahead):
            path = self.directory / file
            try:
                stored: object = json.loads(path.read_text(encoding="utf-8"))
                job, receipt, _problem = judged(path, stored)
            except (OSError, ValueError):
                continue
            if job is None or receipt is None:
                continue  # no receipt, or a damaged one: what is packed ends before it
            line = json.dumps({"file": file, "receipt": stored}, ensure_ascii=False, separators=(",", ":")).encode()
            if len(line) <= LONGEST_LINE:
                found[job].append(_Single(file, receipt.id, receipt.prev, line, ahead=file > old[-1]))
        refused: OSError | None = None
        for job, singles in found.items():
            if job in {"", ".", ".."} or len(folder_of(self.directory, job).name) > LONGEST_NAME:
                continue  # it can have no folder of its own
            try:
                self._job(job, singles)
            except HeinzelError:
                continue  # its packs are damaged: the doctor and the job list say so
            except OSError as exc:
                refused = refused or exc
        if refused is not None:
            raise refused

    def _job(self, job: str, singles: Sequence[_Single]) -> None:
        """Pack the receipts that follow the job's packs, and remove the files of all that are in a pack.

        Raises:
            HeinzelError: If the job's packs are damaged.
            OSError: If the disk refuses.
        """
        months = {one.month for one in singles}
        packs = packs_of(self.directory, job, months)
        packed = {one.receipt["id"] for pack in packs if pack.head.month in months for one in pack.receipts()}
        self._remove([one.file for one in singles if one.id in packed])
        tail = packs[-1] if packs else None
        loose = [one for one in singles if one.id not in packed]
        for members in _portions(_following(tail, loose)[: max(0, AT_ONCE - self.gone)]):
            tail = _written(self.directory, job, tail, members)
            self.written.add(tail.path)
            self._remove([one.file for one in members])

    def _remove(self, files: Sequence[str]) -> None:
        """Remove files whose receipts are in a pack.

        Raises:
            _BusyError: If a run uses the index for long.
        """
        for few in batched(files, FEW, strict=False):
            if not self.receipts.remove(few):
                raise _BusyError
            self.gone += len(few)
            time.sleep(PAUSE)


def _following(tail: Pack | None, loose: Sequence[_Single]) -> list[_Single]:
    """The receipts that follow `tail`, in the order of the chain, as far as each is followed by an old one."""
    follows = {one.prev: one for one in loose}
    if len(follows) != len(loose):  # two that follow the same one: a broken chain stays as it is
        return []
    chain: list[_Single] = []
    last = tail.head.last if tail else None
    while (one := follows.get(last)) is not None and one.id in follows:
        chain.append(one)
        last = one.id
    newest = last is not None and follows.get(last)
    while chain and newest and chain[-1].ahead and newest.ahead:  # they may be from just now
        newest = chain.pop()
    return chain


def _portions(chain: Sequence[_Single]) -> Generator[list[_Single]]:
    """What goes into one pack each: receipts of one month, and no more than fill it.

    Yields:
        One or more receipts that follow each other.
    """
    portion: list[_Single] = []
    size = 0
    for one in chain:
        if portion and (one.month != portion[0].month or size >= FULL):
            yield portion
            portion, size = [], 0
        portion.append(one)
        size += len(one.line)
    if portion:
        yield portion


def _written(directory: Path, job: str, tail: Pack | None, members: Sequence[_Single]) -> Pack:
    """Put `members` into the job's last pack `tail`, or into a new one if that is full or of another month.

    Raises:
        HeinzelError: If `tail` is damaged.
        OSError: If the disk refuses, or gives back something else than was written. `tail` is as it was then.
    """
    month, prev = members[0].month, tail.head.last if tail else None
    path = folder_of(directory, job) / f"{month}-{members[0].id[:16]}{SUFFIX}"
    lines = [one.line for one in members]
    if tail is not None and tail.head.month == month and tail.path.stat().st_size < FULL:
        path, prev = tail.path, tail.head.prev
        lines = [*opened(path, job)[1], *lines]
    head = Head(format=FORMAT, job=job, month=month, prev=prev, last=members[-1].id, count=len(lines))
    body = b"\n".join([head.model_dump_json().encode(), *lines, b""])
    private_dir(path.parent)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body + seal(body))
            handle.flush()
            _to_disk(handle.fileno())
        temporary.chmod(PRIVATE_FILE)  # the umask may have narrowed it
        _read_back(temporary, head, lines)
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    for folder in (path.parent, path.parent.parent, directory):  # the first pack made the folders too
        fsync_dir(folder)
    return Pack(path, head)


def _to_disk(descriptor: int) -> None:
    """Flush a pack for good: on a Mac `fsync` leaves it in the disk's cache, and the removal of the files may be first.

    Raises:
        OSError: If that fails.
    """
    os.fsync(descriptor)
    if sys.platform == "darwin":
        try:
            fcntl.fcntl(descriptor, fcntl.F_FULLFSYNC)
        except OSError as exc:
            if exc.errno not in _ONLY_FSYNC:
                raise


def _read_back(path: Path, head: Head, lines: Sequence[bytes]) -> None:
    """Check the file as a stranger would: every receipt by its id, each naming the one before it.

    Raises:
        OSError: If it isn't what was to be written, or that is no chain.
    """
    with contextlib.suppress(HeinzelError):
        if proved(path, head.job) == (head, list(lines)):
            return
    raise OSError(errno.EIO, f"the pack of {head.job} for {head.month} doesn't read back as it was written")
