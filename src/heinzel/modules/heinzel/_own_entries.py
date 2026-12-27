"""All that wakes one Heinzel by itself, and when the next of it comes (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180): the chat reads it, also in an hz that updates itself
and knows nothing yet of what `_own_runs` needs.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_standing",
]

from datetime import datetime
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_records import own_facts
from heinzel.modules.heinzel._own_standing import standing_kept
from heinzel.modules.heinzel._own_times import Kept, next_at

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud


def entries_of(crud: "SessionCrud", session: str, events: "list[SessionEvent]", now: datetime) -> list[Kept]:
    """All that wakes a Heinzel by itself: what it set, then what hz set."""
    facts = own_facts(events)
    return [*OwnJournal(crud).kept(session, facts), *standing_kept(crud, session, facts, now)]


def next_of(entries: list[Kept], now: datetime) -> datetime | None:
    """When something comes next; None when nothing does."""
    return min((at for each in entries if (at := next_at(each, now)) is not None), default=None)


__all__ = ["entries_of", "next_of"]
