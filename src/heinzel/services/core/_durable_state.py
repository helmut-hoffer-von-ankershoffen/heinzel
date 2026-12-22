"""Reading a list or record that is written back later: only a missing file is empty.

A read that fails for any other reason (no free file handles, no permission, a half file) must never count as "the
list is empty": the next change would save the empty list over the real one. The rules, for every such list:

- A missing file is empty.
- A file that cannot be read (for now, as far as hz can tell) refuses the change with a plain message and
  leaves the file alone: `StateUnreadableError`. A background job logs that once (`refused_once`) and tries again at
  its next run.
- A file that belongs to another user or is closed to the reader (after one `sudo hz`) refuses the same way, and the
  message points to `hz system doctor`, which names the command that fixes it.
- A file that fails to read for any other reason (a network home, a file macOS is still fetching, a bad block) is
  never set aside: only content that was read completely and can't be parsed counts as damaged. `hz system doctor`
  names a file that can't be read.
- A file that is read but does not fit (half a file, a schema this version does not know) is kept beside the new one,
  once, with its date (`name.damaged-YYYYMMDD`), before anything new is written; the list then starts empty.

Reads that are never written back (a cache, a gate that is strict when unreadable) do not use this; the test
`tests/unit/state_read_guard_test.py` lists them with the reason.
"""

import errno
import fcntl
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

from heinzel.services.core._logging import log_event
from heinzel.spec._errors import HeinzelError

_log = logging.getLogger("heinzel.state")
_MAX_COPIES = 9
_refused: set[str] = set()
_CLOSED = {errno.EACCES, errno.EPERM}


LOCK_SECONDS = 10.0
"""How long a change waits for the lock of a list another process holds, before it says so."""


class StateUnreadableError(HeinzelError):
    """A saved list could not be read, so the change to it is refused; the file is left as it is."""


class StateBusyError(StateUnreadableError):
    """The lock of a saved list stayed held; the change is refused and nothing was changed (callers treat it so)."""


def lock_exclusive(handle: object, what: str, seconds: float | None = None) -> None:
    """Take the exclusive lock on the open file `handle`, waiting at most `seconds`.

    Raises:
        StateBusyError: If another process holds it for that long (a stopped or stuck one): plain message.
    """
    seconds = LOCK_SECONDS if seconds is None else seconds
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[arg-type]
        except BlockingIOError:
            if time.monotonic() >= deadline:
                msg = f"{what} is in use by another hz process for {seconds:g} seconds; nothing was changed. Try again."
                raise StateBusyError(msg) from None
            time.sleep(0.02)
        else:
            return


def read_text(path: Path, what: str) -> str | None:
    """The text of `path`; None only when the file is missing.

    Raises:
        StateUnreadableError: When the file exists (or may) but can't be read, for example for lack of file handles.
    """
    try:
        return path.read_bytes().decode("utf-8", errors="replace")  # bytes that are no text fail the parser: damage
    except FileNotFoundError:
        return None
    except OSError as error:  # whatever the error (a bad block too): the file is left alone and the change refused
        _refuse(what, error)


def load[T](path: Path, what: str, parse: Callable[[str], T], empty: Callable[[], T]) -> T:
    """What `path` holds, parsed by `parse`; `empty()` when it is missing or, after a copy is kept, damaged.

    Raises:
        StateUnreadableError: When the file can't be read; nothing is changed.
    """
    text = read_text(path, what)
    if text is None:
        return empty()
    try:
        return parse(text)
    except (ValueError, TypeError, KeyError, AttributeError):  # pydantic's ValidationError is a ValueError
        keep_damaged(path, what)
        return empty()


def keep_damaged(path: Path, what: str) -> Path | None:
    """Copy a damaged `path` beside itself as `name.damaged-YYYYMMDD`, unless that copy is already there.

    Returns:
        The copy, or None when the file is gone.

    Raises:
        StateUnreadableError: When the copy can't be made: nothing new may then be written over the file.
    """
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        _refuse(what, error)
    day = datetime.now(UTC).strftime("%Y%m%d")
    for number in range(1, _MAX_COPIES + 1):
        copy = path.with_name(f"{path.name}.damaged-{day}" + ("" if number == 1 else f"-{number}"))
        try:
            descriptor = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            try:
                if copy.read_bytes() == data:
                    return copy  # kept before: once is enough
            except OSError:
                pass
            continue
        except OSError as error:
            _refuse(what, error)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
        except OSError as error:
            copy.unlink(missing_ok=True)
            _refuse(what, error)
        _said(what, path, copy)
        return copy
    return None


def _said(what: str, path: Path, copy: Path) -> None:
    """Log that a damaged file was kept; the notice that tells the person comes from the copy lying there."""
    log_event(_log, "state.damaged.kept", level=logging.WARNING, path=str(path), what=what, copy=copy.name)


def kept_copies(under: Path, *, days: int = 30, depth: int = 3) -> list[Path]:
    """The `name.damaged-DATE` files below `under` made in the last `days` days: the memory of what was set aside.

    Whichever process set a file aside, this finds it: nothing is held in memory.
    """
    found: list[Path] = []
    limit = datetime.now(UTC).timestamp() - days * 86400
    pending = [(under, 1)]
    while pending:
        folder, level = pending.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if level < depth:
                        pending.append((Path(entry.path), level + 1))
                elif ".damaged-" in entry.name and entry.stat(follow_symlinks=False).st_mtime >= limit:
                    found.append(Path(entry.path))
            except OSError:
                continue
    return sorted(found)


def set_aside(path: Path, what: str) -> Path | None:
    """Rename `path` to `name.damaged-YYYYMMDD[-n]` without reading it, so the list can start new.

    Returns:
        The new name, or None when the file can't be renamed either.
    """
    day = datetime.now(UTC).strftime("%Y%m%d")
    for number in range(1, _MAX_COPIES + 1):
        copy = path.with_name(f"{path.name}.damaged-{day}" + ("" if number == 1 else f"-{number}"))
        if copy.exists():
            continue
        try:
            path.rename(copy)
        except FileNotFoundError:
            return None
        except OSError:
            return None
        _said(what, path, copy)
        return copy
    return None


def refused_once(error: StateUnreadableError, path: Path) -> None:
    """Log a refusal for `path` once per process: a job that tries again every run says it once, not every time."""
    if str(path) in _refused:
        return
    _refused.add(str(path))
    log_event(_log, "state.read.refused", level=logging.WARNING, path=str(path), reason=str(error))


def reset_refusals() -> None:
    """Forget what `refused_once` logged (for tests)."""
    _refused.clear()


def _refuse(what: str, error: OSError) -> NoReturn:
    """Refuse the change.

    Raises:
        StateUnreadableError: Always, with a plain message.
    """
    if error.errno in _CLOSED:
        msg = (
            f"{what} belongs to another user or is closed to you; nothing was changed. "
            "Run `hz system doctor`: it names the command that fixes this."
        )
        raise StateUnreadableError(msg) from None
    reason = "no free file handles" if error.errno in {errno.EMFILE, errno.ENFILE} else (error.strerror or "an error")
    msg = f"{what} can't be read now ({reason}); nothing was changed. Try again."
    raise StateUnreadableError(msg) from None
