"""What goes on for a Heinzel beside its answers, so that it does not move away from its own work (ADR 0225).

A helper it did not wait for, a summary hz writes ahead and a night outlive the answer that was there before them. Each
holds this lock together with the others for as long as it goes on; who lets the Heinzel stand still needs it alone. The
lock is the process's own: one that is gone holds nothing. It lies with the Heinzel's record and goes with it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import fcntl
import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud

_NAME: Final = "at-work.lock"


def _nothing(_before: "dict[str, JsonValue]", _event: SessionEvent) -> "dict[str, JsonValue]":
    return {}


@contextmanager
def _opened(crud: "SessionCrud", session: str) -> Generator[int]:
    folder = crud.repository.owner_store("control", _nothing, "place-only").root / session
    try:
        descriptor = os.open(folder / _NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except FileNotFoundError:
        msg = "There is no such Heinzel"
        raise HeinzelError(msg) from None
    try:
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def at_work(crud: "SessionCrud", session: str) -> Generator[None]:
    """Something goes on for this Heinzel; it stands still for no move until the block is over.

    Look at its record only inside: it may have left right before.

    Raises:
        HeinzelError: If there is no such Heinzel.

    Yields:
        While it can't leave.
    """
    with _opened(crud, session) as held:
        fcntl.flock(held, fcntl.LOCK_SH)  # only a mover holds it alone, and only for a moment
        yield


@contextmanager
def nobody_at_work(crud: "SessionCrud", session: str) -> Generator[bool]:
    """Whether nothing goes on for this Heinzel now, in any process; then nothing begins while the block runs.

    Raises:
        HeinzelError: If there is no such Heinzel.

    Yields:
        Whether that is so.
    """
    with _opened(crud, session) as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


__all__ = ["at_work", "nobody_at_work"]
