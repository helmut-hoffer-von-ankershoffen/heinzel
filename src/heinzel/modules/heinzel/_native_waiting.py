"""How much waits for the person's press, and in which chat the first of it stands (ADR 0249).

It counts and it leads there; nothing here says what waits, and nothing answers it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._own_ask",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._talk_ask",
    "heinzel.modules.heinzel._waiting_cards",
]

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel._job_limit import day_asked
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._own_ask import own_asked
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._talk_ask import talk_asked
from heinzel.modules.heinzel._waiting_cards import with_cards
from heinzel.spec._chat_tool_contracts import AUTHENTICATION

if TYPE_CHECKING:
    from heinzel.kernel import Kernel


@dataclass(frozen=True, slots=True)
class Waits:
    """What waits now."""

    count: int = 0
    chat: str | None = None
    """The chat in which something has waited longest."""
    name: str = ""
    """Its Heinzel."""


def what_waits(kernel: "Kernel", crud: SessionCrud) -> Waits:
    """The questions and cards of all Heinzels that wait for a press.

    Raises:
        HeinzelError: If the list of Heinzels can't be read; a number would then be a guess.
    """
    found = [
        each for each in with_cards(crud.listing(), kernel).sessions if each.waiting_count and each.state != "retired"
    ]
    if not found:
        return Waits()
    since = {each.session_id: min(_since(kernel, crud, each.session_id), default=each.updated_at) for each in found}
    first = min(found, key=lambda each: since[each.session_id])
    return Waits(sum(each.waiting_count for each in found), first.session_id, first.name)


def _since(kernel: "Kernel", crud: SessionCrud, session: str) -> Iterator[datetime]:
    """Since when each thing in this chat waits, as far as hz knows.

    Yields:
        The moment each was asked or prepared.
    """
    events = crud.repository.control_read(session).events
    yield from (each.ts for each in (*facts_of(events).open.values(), *own_asked(events).values()))
    yield from (each.ts for each in (day_asked(events), talk_asked(events)) if each is not None)
    if kernel.provides(McpChatSessions):
        with contextlib.suppress(HeinzelError, OSError), kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            yield from [
                each.proposed for each in kernel.resolve(McpChatSessions).cards(session) if each.state == "waits"
            ]


__all__ = ["Waits", "what_waits"]
