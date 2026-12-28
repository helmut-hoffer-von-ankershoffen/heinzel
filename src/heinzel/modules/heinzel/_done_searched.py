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


class Within(NamedTuple):
    """Which answer a call was for, and between which two places of the journal it ran; no end while it still runs."""

    turn: str
    begins: int
    ends: int | None


def _during(events: Iterable[SessionEvent], kind: str, within: Within) -> list[SessionEvent]:
    turn, begins, ends = within
    mine = (event for event in events if event.kind == kind and event.turn == turn)
    return [event for event in mine if begins < event.seq and (ends is None or event.seq < ends)]


def searched_in(crud: "SessionCrud", session: str, events: Iterable[SessionEvent], within: Within) -> Searched | None:
    """The search that a call made; None when there is none, or it is no longer kept.

    Several calls may search at the same time. Then nobody can tell which of them it was, and none is named.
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
