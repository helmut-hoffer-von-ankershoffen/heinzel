"""One answer to a question at a time: a yes and a no that come together never both count.

A yes changes a Heinzel first and is written down afterwards, so that nothing is lost when hz ends in between. A no from
another window that came in this moment was written down first, and the chat said that nothing had changed. So whoever
answers waits until the answer before it is written down, and then finds the question closed. The lock is a file, for
the two may come from two processes; it goes with the process, so an answer that was cut off leaves the question open.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import functools
import os
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Concatenate, Final, Protocol, cast

from heinzel.services.core._durable_state import lock_exclusive

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.modules.heinzel._session_crud import SessionCrud

LOCK: Final = "heinzel-answers.lock"


class _HasCrud(Protocol):
    crud: "SessionCrud"


@contextmanager
def one_answer(crud: "SessionCrud") -> Generator[None]:
    """Hold the answers of this person.

    Yields:
        Nothing, while nobody else answers.

    Raises:
        StateBusyError: If somebody else holds them for too long.
    """
    root = cast("Path", crud.repository.current.directory.parent)  # type: ignore[attr-defined]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = os.open(root / LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        lock_exclusive(held, "This question")
        yield
    finally:
        os.close(held)


def one_at_a_time[S: _HasCrud, **P, R](answer: Callable[Concatenate[S, P], R]) -> Callable[Concatenate[S, P], R]:
    """`answer`, while nobody else answers."""

    @functools.wraps(answer)
    def alone(self: S, /, *args: P.args, **kwargs: P.kwargs) -> R:
        with one_answer(self.crud):
            return answer(self, *args, **kwargs)

    return alone


__all__ = ["one_answer", "one_at_a_time"]
