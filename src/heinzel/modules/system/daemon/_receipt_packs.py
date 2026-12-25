"""Old receipts in one file per job and month: what such a pack looks like, and how it is read (ADR 0020).

`<receipts>/packed/<job>/<month>-<first id>.jsonl` holds receipts that follow each other in the chain of one job:

- the first line says which: the job, the month, the id of the receipt before them, the id of the last, how many;
- a line for each receipt, oldest first: the name of the file it was in, and its content, unchanged;
- the last line is the SHA-256 of all bytes above it.

A look at all receipts hashes a pack as a whole. A changed byte or a lost line shows in its last line; a lost pack shows
because the next pack, or the first receipt in a file of its own, names the last id of the one before it. The receipts'
own ids and links are checked while a pack is written (`_packing`), before the single files go.

A single file goes only after its receipt is in a pack. So a reader takes the single files first and the packs after
them, and a receipt it finds in both is one receipt.
"""

import hashlib
import json
import os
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
FORMAT = 1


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

    def _lines(self) -> list[bytes]:
        try:
            return opened(self.path, self.head.job)[1][: self.head.count]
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


def opened(path: Path, job: str) -> tuple[Head, list[bytes]]:
    """The first line of a pack of `job` and the lines of its receipts, if all of it is as it was written.

    Raises:
        HeinzelError: If it isn't, or is of a newer hz; it says what to do.
        OSError: If it can't be read.
    """
    data = path.read_bytes()
    first = data.partition(b"\n")[0]
    if _newer(first):
        msg = f"The packed receipts {path} of {job} are of a newer hz. Update hz with `hz system update`."
        raise HeinzelError(msg)
    end = len(data) - len(seal(b""))
    try:
        head = Head.model_validate_json(first)
    except ValidationError:
        head = None
    if head is None or end <= 0 or data[end:] != seal(data[:end]) or head.job != job:
        msg = f"The packed receipts {path} of {job} are damaged: they aren't as hz wrote them. {_way_out(path)}"
        raise HeinzelError(msg)
    return head, data[:end].split(b"\n")[1:-1]  # `splitlines` would also split at line ends within a receipt


def _newer(first: bytes) -> bool:
    try:
        head: object = json.loads(first)
    except ValueError:
        return False
    found = cast("dict[str, object]", head).get("format") if isinstance(head, dict) else None
    return type(found) is int and found > FORMAT


def _unread(path: Path, job: str, exc: OSError) -> str:
    return f"The packed receipts {path} of {job} can't be read now: {exc.strerror or type(exc).__name__}."


def _way_out(path: Path) -> str:
    return (
        f"Restore the file from a backup, or move {path.parent} and the job's other receipts out of "
        f"{path.parent.parent.parent} to start its chain again."
    )


def packs_of(directory: Path, job: str) -> list[Pack]:
    """The packs of `job` in the order of its chain; `directory` is the folder of the receipts.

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
        try:
            head, problem = _looked_at(str(path), job, signature(path.stat()))
        except FileNotFoundError:
            continue  # moved away just now: the chain says what is missing
        except OSError as exc:
            raise HeinzelError(_unread(path, job, exc)) from exc
        if head is None:
            raise HeinzelError(problem)
        found.append(Pack(path, head))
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
    return ordered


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
    try:
        return opened(Path(file), job)[0], ""
    except HeinzelError as exc:
        return None, str(exc)
