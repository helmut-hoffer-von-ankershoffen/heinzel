"""A Heinzel that was deleted for good leaves its tokens and cost in the usage record, and nothing that says whose.

The record is one file, `<state_dir>/ai/usage.jsonl`, that several processes add to and that is cut back now and then;
who writes to it holds `usage.lock` beside it. `usage.gone` holds a digest of each deleted chat's id, by which a request
that is written down after the deletion is known as well. It works on the files alone, for they are also there while the
`ai` module is off.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import fcntl
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Final, cast

from heinzel.services.core._durable_state import StateUnreadableError, lock_exclusive, read_text, refused_once

FILE: Final = "usage.jsonl"
GONE: Final = "usage.gone"
WHOSE: Final = "deleted Heinzels"
"""What stands in place of the name, and what `hz ai usage --by heinzel` calls them."""
ITS_JOBS: Final = "deleted jobs"
_UNFINISHED: Final = ".usage-"
_BEGINS: Final = re.compile(rb'(?=\{"at"\s*:)')
"""Where a line begins that was added behind half a one."""
_HEINZEL: Final = re.compile(rb'"heinzel"\s*:')
_SESSION: Final = re.compile(rb'"session"\s*:\s*"[^"{]+"')
"""An id that is whole: one that was cut off runs into the `{"` of the line behind it."""


@contextmanager
def usage_lock(folder: Path) -> Generator[None]:
    """Hold `usage.lock` in `folder`, across processes: the record itself is replaced as a whole.

    Yields:
        While nobody else writes to the record.
    """
    descriptor = os.open(folder / "usage.lock", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a") as handle:
        lock_exclusive(handle, "The usage record")
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def put_whole(path: Path, content: bytes) -> None:
    """Write `content` beside `path`, for this user only, and put it in its place; only under the lock."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=_UNFINISHED, suffix=".tmp")  # 0600
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _digest(chat: str) -> str:
    return hashlib.sha256(chat.encode()).hexdigest()


def _digests(folder: Path) -> list[str]:
    return (read_text(folder / GONE, "The list of deleted Heinzels in the AI cost file") or "").split()


def _nameless(row: dict[str, Any], turn: str) -> dict[str, Any]:
    """The line without whose it was; `turn` keeps the requests of one answer together."""
    kept = {key: value for key, value in row.items() if key not in {"session", "turn", "job", "job_title"}}
    kept["heinzel"] = WHOSE
    if row.get("turn"):
        kept["turn"] = turn
    if row.get("job"):
        kept["job"] = ITS_JOBS
    return kept


def _dumped(row: dict[str, Any]) -> bytes:
    try:
        return json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
    except UnicodeEncodeError:  # half a character, which only its number can say
        return json.dumps(row, separators=(",", ":")).encode()


def _row(line: bytes) -> dict[str, Any] | None:
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):  # also bytes that are no text, and more brackets than anybody can follow
        return None
    return cast("dict[str, Any]", row) if isinstance(row, dict) else None


def _broken_without(chat: str, line: bytes, turns: defaultdict[Any, str]) -> list[bytes]:
    """What stays of a `line` that can't be read, as lines of their own; `[line]` if nothing in it can be of `chat`.

    Half a line is in no sum. So it goes if it holds the id, or a name and not whose it is: it was cut off before its
    numbers then. A whole line that was added behind it stays, and counts from now on.
    """
    parts, kept = [part for part in _BEGINS.split(line) if part], list[bytes]()
    for part in parts:
        row = _row(part)
        if row is not None:
            kept.append(_dumped(_nameless(row, turns[str(row.get("turn"))])) if row.get("session") == chat else part)
        elif chat.encode() not in part and (_SESSION.search(part) or not _HEINZEL.search(part)):
            kept.append(part)
    return [line] if kept == parts else kept


def ends_in_half_a_line(path: Path) -> bool:
    """Whether hz was ended while it wrote the last line of `path`: the next one must not be added to it."""
    try:
        with path.open("rb") as file:
            if not file.seek(0, os.SEEK_END):
                return False
            file.seek(-1, os.SEEK_END)
            return file.read(1) != b"\n"
    except OSError:
        return False  # not there yet, or whoever writes to it hears it


def without_the_gone(folder: Path, chat: str | None, line: str) -> str:
    """The new `line` of `chat` as it may be written down: nameless if that was deleted. Only under the lock.

    If hz can't tell, it is nameless too: what was spent is kept, and no name comes back. hz says so in its log, and
    the doctor names the file.
    """
    if chat is None:
        return line
    try:
        if _digest(chat) not in _digests(folder):
            return line
    except StateUnreadableError as error:
        refused_once(error, folder / GONE)
    return _dumped(_nameless(json.loads(line), uuid.uuid4().hex)).decode()


def forget_usage(state_dir: Path, chat: str) -> None:
    """Take out of the usage record whose the lines of `chat` are; tokens, cost, times and models stay.

    Harmless to call again. A line that can't be read stays as it is, unless it may name this Heinzel.

    Raises:
        StateUnreadableError: If the record can't be read or is in use; then it is as it was.
        OSError: If the disk refuses it; then it is as it was.
    """
    folder = state_dir / "ai"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with usage_lock(folder):
        if (digest := _digest(chat)) not in (known := _digests(folder)):
            put_whole(folder / GONE, "".join(f"{each}\n" for each in [*known, digest]).encode())
        for left in folder.glob(f"{_UNFINISHED}*"):  # hz ended while it wrote the record anew
            left.unlink(missing_ok=True)
        try:
            lines = (folder / FILE).read_bytes().split(b"\n")
        except FileNotFoundError:
            return
        except OSError as error:
            msg = "The AI cost file can't be read right now, so nothing in it was changed. Try again."
            raise StateUnreadableError(msg) from error
        turns, stay = defaultdict[Any, str](lambda: uuid.uuid4().hex), list[bytes]()
        for line in lines:
            row = _row(line)
            if row is None:
                stay += _broken_without(chat, line, turns) if line else [line]
            else:
                stay.append(
                    _dumped(_nameless(row, turns[str(row.get("turn"))])) if row.get("session") == chat else line
                )
        if stay != lines:
            if lines[-1] and (not stay or stay[-1] != lines[-1]):
                stay.append(b"")  # the half line at the end went or was mended: the next one begins anew
            put_whole(folder / FILE, b"\n".join(stay))


__all__ = [
    "FILE",
    "GONE",
    "ITS_JOBS",
    "WHOSE",
    "ends_in_half_a_line",
    "forget_usage",
    "put_whole",
    "usage_lock",
    "without_the_gone",
]
