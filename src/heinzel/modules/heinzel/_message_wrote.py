"""What one Heinzel wrote to others and into topics in a time, for whoever tells what it did (ADR 0217, ADR 0231).

It tells who wrote what to whom, for a turn of another Heinzel. What this turn may not hear is there without its words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._message_journal",
    "heinzel.modules.heinzel._message_names",
    "heinzel.modules.heinzel._message_told",
    "heinzel.modules.heinzel._message_wakes",
    "heinzel.modules.heinzel._session_crud",
]

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_names import Names
from heinzel.modules.heinzel._message_told import from_a_connector, may_read
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel import Kernel

MOST: Final = 200
_AT_HAND: Final = timedelta(days=58)
"""So far back the records of the last three months surely go; before that all of them are read."""


@dataclass(frozen=True, slots=True)
class Wrote:
    """One message."""

    at: datetime
    to: list[str]
    """Names, or topics with their #."""
    words: str | None
    """None: they may repeat private data that this turn may not hear."""
    strangers: bool
    """Whether a stranger's words may be in it."""
    message: str
    """Its id."""
    private: bool
    """Whether it was written after private data was read, so that whoever hears its words has read some, too."""
    connector: bool = False
    """Whether a connector of the person's Claude account answered some of that."""


def wrote(  # noqa: PLR0913 - who, when, and for whom it is told
    kernel: "Kernel", who: tuple[str, str], since: datetime, until: datetime, *, reader: str, hears_all: bool
) -> list[Wrote]:
    """What this Heinzel wrote from `since` until just before `until`, the newest first and 200 at most.

    `who`: its workspace, empty for this one, and its id. Of one that lives elsewhere only what reached this workspace
    is known. `reader`: the Heinzel whose turn hears it; `hears_all`: whether that turn may hear private data.
    """
    crud = kernel.resolve(SessionCrud)
    journal, names = MessageJournal(crud), Names(crud, reader, kernel, hears_all=hears_all)
    facts = journal.facts(everything=crud.clock() - since > _AT_HAND)
    found = [each for each in facts.written.values() if each.kind == "message" and each.is_by(who)]
    messages = [journal.message(facts, each) for each in found if since <= each.event.ts < until]
    company = kernel.resolve(MessageWakes).company(reader) if kernel.provides(MessageWakes) else None
    return [
        Wrote(
            at=each.at,
            to=[f"#{topic}" for topic in each.topics] or [names.of(one) for one in each.to],
            words=each.text if may_read(each, company) and (hears_all or each.mark is None) else None,
            strangers=each.chain.outside,
            message=each.message_id,
            private=each.mark is not None,
            connector=from_a_connector(each),
        )
        for each in reversed(messages[-MOST:])
    ]


__all__ = ["MOST", "Wrote", "wrote"]
