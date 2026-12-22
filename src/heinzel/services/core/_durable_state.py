"""Reading a list or record that is written back later: only a missing file is empty.

A read that fails for any other reason (no free file handles, no permission, a half file) must never count as "the
list is empty": the next change would save the empty list over the real one. The rules, for every such list:

- A missing file is empty.
- A file that cannot be read (`OSError` but a missing file) refuses the change with a plain message and leaves the file
  alone: `StateUnreadableError`. A background job logs that once (`refused_once`) and tries again at its next run.
- A file that is read but does not fit (half a file, a schema this version does not know) is kept beside the new one,
  once, with its date (`name.damaged-YYYYMMDD`), before anything new is written; the list then starts empty.

Reads that are never written back (a cache, a gate that is strict when unreadable) do not use this; the test
`tests/unit/state_read_guard_test.py` lists them with the reason.
"""

import errno
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

from heinzel.services.core._logging import log_event
from heinzel.spec._errors import HeinzelError

_log = logging.getLogger("heinzel.state")
_MAX_COPIES = 9
_refused: set[str] = set()


class StateUnreadableError(HeinzelError):
    """A saved list could not be read, so the change to it is refused; the file is left as it is."""


def read_text(path: Path, what: str) -> str | None:
    """The text of `path`; None only when the file is missing.

    Raises:
        StateUnreadableError: When the file exists (or may) but can't be read, for example for lack of file handles.
    """
    try:
        return path.read_bytes().decode("utf-8", errors="replace")  # bytes that are no text fail the parser: damage
    except FileNotFoundError:
        return None
    except OSError as error:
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
        log_event(_log, "state.damaged.kept", level=logging.WARNING, path=str(path), copy=copy.name)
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
    reason = "no free file handles" if error.errno in {errno.EMFILE, errno.ENFILE} else (error.strerror or "an error")
    msg = f"{what} can't be read now ({reason}); nothing was changed. Try again."
    raise StateUnreadableError(msg) from None
