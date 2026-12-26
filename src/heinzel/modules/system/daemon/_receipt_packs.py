"""Old receipts in one file per job and month: what such a pack looks like, and how it is read (ADR 0020).

`<receipts>/packed/<job>/<month>-<first id>.jsonl` holds receipts that follow each other in the chain of one job:

- the first line says which: the job, the month, the id of the receipt before them, the id of the last, how many;
- a line for each receipt, oldest first: the name of the file it was in, and its content, unchanged;
- the last line is the SHA-256 of all bytes above it.

A look at all receipts checks a pack as a whole by its last line, and then every receipt in it by its own id and by the
id of the one before it, as for receipts in files of their own. A lost pack shows because the next one, or the first
receipt in a file of its own, names the last id of the one before it. What was found is kept until the file changes.

The receipts in a pack can't change without its sum. So the packing notes the sums of the packs whose receipts were
checked one by one (`CHECKED`), and a look reads the receipts only of a pack whose sum isn't there. Every byte still
counts, and the note is worth nothing but time: without it all are checked again.

The packing is a process of its own each time, so it checks only the packs it goes on with (`packs_of`).

A single file goes only after its receipt is in a pack. So a reader takes the single files first and the packs after
them, and a receipt it finds in both is one receipt.
"""

import hashlib
import json
import os
import re
import stat
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple, cast
from urllib.parse import quote, unquote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from heinzel import HeinzelError

FOLDER = "packed"
"""The folder of the packs, in the folder of the receipts; an hz that knows no packs doesn't look into it."""
SUFFIX = ".jsonl"
CHECKED = ".checked.json"
"""In the folder of the packs: the sums of those whose receipts were checked one by one, and formed a chain."""
FORMAT = 1
LONGEST_HEAD = 4096
"""No first line has more bytes: a job's name fits into a file name."""
LARGEST = 64 * 1024 * 1024
"""No pack has more bytes, so a larger file isn't even read. It leaves room for one very large receipt (`_packing`)."""
_FILE = re.compile(rb'\{"file":"([\w.-]+)",')
"""How hz begins each line of a receipt: the name is there without reading the rest."""
_CANONICAL = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def receipt_id(stored: Mapping[str, Any]) -> str:
    """SHA-256 of a receipt's stored JSON (sorted keys, no whitespace), without its id."""
    content = {key: value for key, value in stored.items() if key != "id"}
    return hashlib.sha256(_CANONICAL.encode(content).encode()).hexdigest()


class Head(BaseModel):
    """The first line of a pack."""

    model_config = ConfigDict(frozen=True)

    format: int = Field(description="The format of the file; a higher one is of a newer hz.")
    job: str = Field(description="The job, as `<module>:<job>`.")
    month: str = Field(description="The month its receipts were written in, as `YYYY-MM`.")
    prev: str | None = Field(description="Id of the receipt before the first one; None if the chain starts here.")
    last: str = Field(description="Id of the last receipt; what follows in the chain names it.")
    count: int = Field(description="How many receipts it holds.")


class Packed(NamedTuple):
    """A receipt in a pack."""

    file: str
    """The name of the file it was in: it starts with the time the receipt was written, which nothing else says."""
    receipt: dict[str, Any]
    """Its content, with the fields this hz doesn't know."""


@dataclass(frozen=True, slots=True)
class Pack:
    """A pack that was as it was written when it was looked at."""

    path: Path
    head: Head

    def receipts(self) -> list[Packed]:
        """Its receipts, oldest first, without those added since it was looked at.

        Raises:
            HeinzelError: If the file was damaged since, or can't be read now.
        """
        return [_packed(line) for line in self._lines()]

    def rendered(self, key: str) -> bool:
        """Whether a run with this idempotency key was rendered.

        Raises:
            HeinzelError: If the file was damaged since, or can't be read now.
        """
        named = json.dumps(key, ensure_ascii=False).encode()  # only the lines with it are worth reading
        found = (_packed(line).receipt for line in self._lines() if named in line)
        return any(one.get("idempotency_key") == key and one.get("disposition") == "rendered" for one in found)

    def files(self) -> set[str]:
        """The names of the files its receipts were in.

        Raises:
            HeinzelError: If the pack was damaged since, or can't be read now.
        """
        return {named[1].decode() if (named := _FILE.match(line)) else _packed(line).file for line in self._lines()}

    def _lines(self) -> list[bytes]:
        try:
            return opened(self.path, self.head.job)[1][: self.head.count]  # it may have grown since
        except OSError as exc:
            raise HeinzelError(_unread(self.path, self.head.job, exc)) from exc


def _packed(line: bytes) -> Packed:
    return Packed(**cast("dict[str, Any]", json.loads(line)))


def folder_of(directory: Path, job: str) -> Path:
    """Where the packs of `job` lie; its name says which job even if a pack can't."""
    return directory / FOLDER / quote(job, safe="")


def signature(info: os.stat_result) -> tuple[int, int, int, int]:
    """What changes with a file: inode, size, modification and change time."""
    return (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def seal(body: bytes) -> bytes:
    """The last line of a pack whose other lines are `body`."""
    return b'{"sha256":"%s"}\n' % hashlib.sha256(body).hexdigest().encode()


def sum_in(last: bytes) -> str:
    """The sum the last line of a pack names; of another line, some text that is no sum."""
    return last.removeprefix(b'{"sha256":"').removesuffix(b'"}\n').decode(errors="replace")


def sum_of(path: Path) -> str:
    """The sum the pack `path` names, without a look at the rest of it.

    Raises:
        OSError: If it can't be read, or is too short.
    """
    with path.open("rb") as handle:
        handle.seek(-len(seal(b"")), os.SEEK_END)
        return sum_in(handle.read())


def checked(directory: Path) -> frozenset[str]:
    """The sums of the packs below `directory`, the folder of the receipts, that were checked receipt by receipt."""
    path = directory / FOLDER / CHECKED
    try:
        return _sums(str(path), signature(path.stat()))
    except (OSError, ValueError, RecursionError):  # not there, or some text that isn't the note
        return frozenset()


@lru_cache(maxsize=16)
def _sums(file: str, _state: tuple[int, int, int, int]) -> frozenset[str]:
    """What the note says, kept until it changes; a read that fails isn't kept.

    Raises:
        OSError: If it can't be read.
        ValueError: If it isn't JSON.
        RecursionError: If it is nested without end.
    """
    said: object = json.loads(Path(file).read_text(encoding="utf-8"))
    return frozenset(str(one) for one in cast("list[object]", said)) if isinstance(said, list) else frozenset()


def opened(path: Path, job: str) -> tuple[Head, list[bytes]]:
    """The first line of a pack of `job` and the lines of its receipts, if its last line says it is as it was written.

    Raises:
        HeinzelError: If it isn't, or is of a newer hz; it says what to do.
        OSError: If it can't be read.
    """
    head, lines, _sum = _opened(path, job)
    return head, lines


def _opened(path: Path, job: str) -> tuple[Head, list[bytes], str]:
    """What `opened` gives, and the sum of the pack.

    Raises:
        HeinzelError: As `opened`.
        OSError: As `opened`.
    """
    found = path.stat()
    if not stat.S_ISREG(found.st_mode) or found.st_size > LARGEST:
        raise HeinzelError(_damaged(path, job))
    data = path.read_bytes()
    head = _head(data.partition(b"\n")[0], path, job)
    end = len(data) - len(seal(b""))
    lines = data[:end].split(b"\n")[1:-1]  # `splitlines` would also split at line ends within a receipt
    if end <= 0 or data[end:] != seal(data[:end]) or head.count != len(lines):
        raise HeinzelError(_damaged(path, job))
    return head, lines, sum_in(data[end:])


def _head(first: bytes, path: Path, job: str) -> Head:
    """The first line of the pack `path` of `job`.

    Raises:
        HeinzelError: If it is none, or of a newer hz; it says what to do.
    """
    if _newer(first):
        msg = f"The packed receipts {path} of {job} are of a newer hz. Update hz with `hz system update`."
        raise HeinzelError(msg)
    try:
        head = Head.model_validate_json(first)
    except ValidationError:
        head = None
    if head is None or head.job != job:
        raise HeinzelError(_damaged(path, job))
    return head


def proved(path: Path, job: str, known: Collection[str] = ()) -> tuple[Head, list[bytes]]:
    """What `opened` gives, if also every receipt has its own id and names the one before it.

    A pack whose sum is among the `known` ones holds what was checked before, so its receipts aren't read again.

    Raises:
        HeinzelError: If that isn't so, or the pack is of a newer hz; it says what to do.
        OSError: If it can't be read.
    """
    head, lines, said = _opened(path, job)
    if said not in known and not _is_chain(head, lines):
        raise HeinzelError(_damaged(path, job))
    return head, lines


def _is_chain(head: Head, lines: Sequence[bytes]) -> bool:
    last = head.prev
    try:
        for line in lines:
            one = _packed(line).receipt
            if one["prev"] != last or one["job"] != head.job or one["id"] != receipt_id(one):
                return False
            last = one["id"]
    except (ValueError, TypeError, KeyError):  # lines that hold no receipt
        return False
    return last == head.last


def _newer(first: bytes) -> bool:
    try:
        head: object = json.loads(first)
    except (ValueError, RecursionError):
        return False
    found = cast("dict[str, object]", head).get("format") if isinstance(head, dict) else None
    return type(found) is int and found > FORMAT


def _unread(path: Path, job: str, exc: OSError) -> str:
    return f"The packed receipts {path} of {job} can't be read now: {exc.strerror or type(exc).__name__}."


def _damaged(path: Path, job: str) -> str:
    return (
        f"The packed receipts {path} of {job} are damaged: they aren't as hz wrote them. Restore the file from a "
        f"backup, or move {path.parent} and the job's other receipts out of {path.parent.parent.parent} to start its "
        "chain again."
    )


def packs_of(directory: Path, job: str, months: Collection[str] | None = None) -> list[Pack]:
    """The packs of `job` in the order of its chain; `directory` is the folder of the receipts.

    With `months`, only the packs of these and the last one are checked as a whole, and of the others only the first
    line is read: so what the packing costs doesn't grow with the years.

    Raises:
        HeinzelError: If one is damaged or missing, or can't be read now; it says what to do.
    """
    folder, found = folder_of(directory, job), list[Pack]()
    try:
        with os.scandir(folder) as entries:
            paths = sorted(Path(entry.path) for entry in entries if _is_pack(entry.name))
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise HeinzelError(_unread(folder, job, exc)) from exc
    for path in paths:
        if pack := _pack(path, job, whole=months is None or path.name[:7] in months):
            found.append(pack)
    follows = {pack.head.prev: pack for pack in found}
    ordered: list[Pack] = []
    while (pack := follows.pop(ordered[-1].head.last if ordered else None, None)) is not None:
        ordered.append(pack)
    if len(ordered) != len(found):
        msg = (
            f"The receipt chain of {job} is broken: {len(found)} files of packed receipts in {folder}, "
            f"{len(ordered)} chained. Restore the missing ones from a backup, or move the folder and the job's other "
            f"receipts out of {directory} to start its chain again."
        )
        raise HeinzelError(msg)
    if months is not None and ordered:
        last = _pack(ordered.pop().path, job, whole=True)  # what is packed next names its last receipt
        ordered += [last] if last else []
    return ordered


def _pack(path: Path, job: str, *, whole: bool) -> Pack | None:
    """One pack of `job`, checked as a `whole` or only by its first line; None if it was moved away just now.

    Raises:
        HeinzelError: If it is damaged, or can't be read now; it says what to do.
    """
    try:
        found = path.stat()
        if whole:
            head, problem = _looked_at(str(path), job, signature(found))
        elif stat.S_ISREG(found.st_mode):
            with path.open("rb") as handle:
                head, problem = _head(handle.readline(LONGEST_HEAD), path, job), ""
        else:
            head, problem = None, _damaged(path, job)
    except FileNotFoundError:
        return None  # the chain says what is missing
    except OSError as exc:
        raise HeinzelError(_unread(path, job, exc)) from exc
    if head is None:
        raise HeinzelError(problem)
    return Pack(path, head)


def _is_pack(name: str) -> bool:
    return name.endswith(SUFFIX) and not name.startswith(".")


def all_packs(directory: Path) -> tuple[dict[str, list[Pack]], dict[str, str]]:
    """The packs of every job, each in the order of its chain, and the jobs whose packs are damaged, with what is wrong.

    Read the single files before: what is packed meanwhile is found here.
    """
    found: dict[str, list[Pack]] = {}
    broken: dict[str, str] = {}
    try:
        with os.scandir(directory / FOLDER) as entries:
            folders = sorted(entry.name for entry in entries if entry.is_dir())
    except OSError:
        return found, broken  # none yet; if they are only closed to us, every chain says what it lacks
    for name in folders:
        job = unquote(name)
        try:
            packs = packs_of(directory, job)
        except HeinzelError as exc:
            broken[job] = str(exc)
        else:
            if packs:
                found[job] = packs
    return found, broken


@lru_cache(maxsize=10_000)
def _looked_at(file: str, job: str, _state: tuple[int, int, int, int]) -> tuple[Head | None, str]:
    """The first line of a pack and what is wrong with the file, kept until it changes, as for a single receipt.

    Raises:
        OSError: If it can't be read; that isn't kept.
    """
    path = Path(file)
    try:
        return proved(path, job, checked(path.parents[2]))[0], ""
    except HeinzelError as exc:
        return None, str(exc)
