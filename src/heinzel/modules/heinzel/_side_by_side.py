"""Several calls in one answer of the AI: looks run side by side, what may change something runs alone.

Calls of one group run beside each other: looks beside looks, helpers beside helpers. Any other two run one after the
other, in the order in which the AI named them. So changes keep their order, and a look behind a change sees it. The
calls also stand in the turn's record in that order, whichever thread is first.

All waiting is done on the turn's event loop, never on a thread: there are only so many of those, and calls that held
them all while they waited would leave none for the one they wait for.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Final

ALONE: Final = ""
"""The group of a call that runs beside no other."""
LOOKS: Final = "looks"
HELPERS: Final = "helpers"

Group = str | Callable[[], str]
"""The group of a call, or how to find out where that takes a moment: hz does that on a thread."""


@dataclass(slots=True, eq=False)
class _Call:
    """One call of an answer, from the moment the AI's wish is taken up to its end."""

    ahead: "tuple[_Call, ...]"
    """The calls named before it that were not over then."""
    loop: asyncio.AbstractEventLoop
    group: str = ALONE
    known: asyncio.Event = field(default_factory=asyncio.Event)
    """Set once `group` is known."""
    over: asyncio.Event = field(default_factory=asyncio.Event)
    written: asyncio.Event = field(default_factory=asyncio.Event)
    """Set once the record says that it was asked for, or nobody needs to wait for that."""


_NOW: ContextVar[_Call | None] = ContextVar("heinzel_call_now", default=None)
"""The call a task or a thread works for; a thread that is started for one takes this with it."""


class InOrder:
    """The calls of one turn; used on its event loop only."""

    def __init__(self) -> None:
        """No call is running yet."""
        self._open: list[_Call] = []

    @contextlib.asynccontextmanager
    async def turn(self, group: Group, *, noted: bool = False) -> AsyncGenerator[None]:
        """Wait until a call may run, and hold back what must wait for it; `noted`: it calls `in_the_record`.

        It only ever waits for calls that were named before it, so no two can wait for each other.

        Yields:
            Nothing; the call is over when the block ends.
        """
        mine = _Call(tuple(self._open), asyncio.get_running_loop())
        if not noted:  # nobody waits for a line that it writes somewhere else, or not at all
            mine.written.set()
        self._open.append(mine)
        token = _NOW.set(mine)
        try:
            mine.group = group if isinstance(group, str) else await asyncio.to_thread(group)
            mine.known.set()
            for each in mine.ahead:
                await each.known.wait()
                if mine.group == ALONE or mine.group != each.group:
                    await each.over.wait()
                elif noted:
                    await each.written.wait()
            yield
        finally:
            _NOW.reset(token)
            self._open.remove(mine)
            mine.ahead = ()
            for told in (mine.known, mine.over, mine.written):
                told.set()


def in_the_record() -> None:
    """From the thread of a call, or its task: the record says that it was asked for, so the next one may begin."""
    if (mine := _NOW.get()) is not None:
        with contextlib.suppress(RuntimeError):  # the turn is over, and its loop with it: nobody waits any more
            mine.loop.call_soon_threadsafe(mine.written.set)
