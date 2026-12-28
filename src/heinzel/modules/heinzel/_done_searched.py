"""What an opened call says of the web when no copy of the answer may be kept: the words, who got them, how many came.

Nobody may keep what a search found (ADR 0226). The journal has the rest, as the line under the answer says it too
(`_search_journal`): it stands between the beginning and the end of the call that did it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._search_journal",
]

from collections.abc import Iterable
from typing import TYPE_CHECKING, NamedTuple

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._search_journal import DONE, READ
from heinzel.modules.heinzel._search_models import PageRead, Searched

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


type Span = tuple[int, int | None]
"""Between which two places of the journal a call ran; no end while it still runs."""


class Within(NamedTuple):
    """Which answer a call was for, when it ran, and when each other call of its kind did."""

    turn: str
    span: Span
    beside: list[Span]


def _holds(span: Span, seq: int) -> bool:
    begins, ends = span
    return begins < seq and (ends is None or seq < ends)


def _during(events: Iterable[SessionEvent], kind: str, within: Within) -> list[SessionEvent]:
    """What was written down while this call ran and no other of its kind; one that still runs has written nothing."""
    if within.span[1] is None:
        return []
    mine = (event for event in events if event.kind == kind and event.turn == within.turn)
    return [
        event
        for event in mine
        if _holds(within.span, event.seq) and not any(_holds(other, event.seq) for other in within.beside)
    ]


def searched_in(crud: "SessionCrud", session: str, events: Iterable[SessionEvent], within: Within) -> Searched | None:
    """The search that a call made; None when there is none, or it is no longer kept.

    Several calls may search at the same time. Where nobody can tell which of them it was, none is named.
    """
    found = _during(events, DONE, within)
    if len({str(event.data.get("number")) for event in found}) != 1:
        return None
    try:
        search = Searched.model_validate(crud.read_body(session, found[-1]))
    except (HeinzelError, OSError, ValidationError):
        return None
    return search.model_copy(update={"words": hidden(search.words)})


def address_in(crud: "SessionCrud", session: str, events: Iterable[SessionEvent], within: Within) -> str:
    """The one address that a call opened; empty when there is none, or more than one."""
    found = _during(events, READ, within)
    if len(found) != 1:
        return ""
    try:
        return hidden(PageRead.model_validate(crud.read_body(session, found[0])).address)
    except (HeinzelError, OSError, ValidationError):
        return ""


__all__ = ["Within", "address_in", "searched_in"]
