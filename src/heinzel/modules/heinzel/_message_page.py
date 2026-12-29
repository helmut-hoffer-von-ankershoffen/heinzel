"""One page of a conversation: its newest messages, or the ones before or behind a page the reader has.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

import base64
import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError

from heinzel import HeinzelError, SessionEvent, SessionRead
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_protocol import SessionRepository

MAX_CURSOR = 1024
INVALID_CURSOR = "This message cursor belongs to a different conversation or is invalid; reopen the session"


class LaterCursor(BaseModel):
    """The page behind a message."""

    model_config = ConfigDict(extra="forbid", strict=True)
    v: Literal[1] = 1
    session_id: str
    after: int = Field(ge=0)


class SearchJumpCursor(BaseModel):
    """The page that begins at a message a search found, bound to what the search had read."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    v: Literal[2] = 2
    session_id: str
    owner: str
    storage: str
    target: int = Field(gt=0)
    high: int = Field(gt=0)
    high_hash: str


class EarlierCursor(BaseModel):
    """The page before a message."""

    model_config = ConfigDict(extra="forbid", strict=True)
    v: Literal[3] = 3
    session_id: str
    before: int = Field(gt=0)


@dataclass(frozen=True, slots=True)
class Around:
    """The page around a message: where a chat is opened to go back in time (ADR 0234). No client carries it."""

    place: int
    before: int
    """How many messages stand above it, so that whoever comes there sees what it was about."""


type Cursor = LaterCursor | SearchJumpCursor | EarlierCursor
_CURSOR: TypeAdapter[Cursor] = TypeAdapter(LaterCursor | SearchJumpCursor | EarlierCursor)


def encoded(cursor: Cursor) -> str:
    """The cursor as a client carries it."""
    return base64.urlsafe_b64encode(cursor.model_dump_json().encode()).decode().rstrip("=")


def decoded(cursor: str) -> Cursor:
    """What a client brought back.

    Raises:
        HeinzelError: If it is none of hz's cursors.
    """
    if len(cursor) > MAX_CURSOR:
        raise HeinzelError(INVALID_CURSOR)
    try:
        return _CURSOR.validate_json(base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True))
    except (ValueError, ValidationError):
        raise HeinzelError(INVALID_CURSOR) from None


def place_in(session: str, cursor: str) -> Cursor:
    """The place in this conversation that a client brought back.

    Raises:
        HeinzelError: If it is no cursor, or one of another conversation.
    """
    place = decoded(cursor)
    if place.session_id != session:
        raise HeinzelError(INVALID_CURSOR)
    return place


@dataclass(frozen=True, slots=True)
class MessagePage:
    """At most as many messages as asked for, oldest first, and how to read on in both directions."""

    events: Sequence[SessionEvent]
    earlier: str | None
    later: str | None


def message_around(messages: Sequence[SessionEvent], around: int | datetime) -> int | None:
    """The number of the message a number or a moment means: that one or the next, else the newest; None in no talk."""
    if isinstance(around, datetime):
        meant = (event.seq for event in messages if event.ts >= around)
    else:
        meant = (event.seq for event in messages if event.seq >= around)
    return next(meant, messages[-1].seq if messages else None)


def position(
    session_id: str, cursor: str | None, repository: "SessionRepository", journal: SessionRead
) -> Cursor | None:
    """Where a page is read from, if the cursor is one of this conversation; None: at its end.

    Raises:
        HeinzelError: If the cursor is another conversation's, stands behind the end or no longer fits the journal.
    """
    if cursor is None:
        return None
    place, events, hashes = place_in(session_id, cursor), journal.events, journal.hashes
    if isinstance(place, SearchJumpCursor):
        storage = hashlib.sha256(repository.search_storage_id.encode()).hexdigest()
        if (
            place.owner != repository.principal_id
            or place.storage != storage
            or place.target > place.high
            or place.high > len(events)
            or len(hashes) != len(events)
            or hashes[place.high - 1] != place.high_hash
            or events[place.target - 1].seq != place.target
            or events[place.target - 1].kind not in {"message.accepted", "message.replied"}
        ):
            raise HeinzelError(INVALID_CURSOR)
    elif (place.before if isinstance(place, EarlierCursor) else place.after) > (events[-1].seq if events else 0):
        msg = "This message cursor is ahead of the committed conversation; reopen the session"
        raise HeinzelError(msg)
    return place


def message_page(
    session_id: str, messages: Sequence[SessionEvent], cursor: Cursor | Around | None, limit: int
) -> MessagePage:
    """The page `cursor` leads to; without one the newest messages, where a conversation is read and goes on.

    Raises:
        HeinzelError: If the cursor stands behind the end of the conversation.
    """
    last = messages[-1].seq if messages else 0
    match cursor:
        case None:
            first, end = max(0, len(messages) - limit), len(messages)
        case EarlierCursor(before=before):
            end = sum(event.seq < before for event in messages)
            first = max(0, end - limit)
        case LaterCursor(after=after):
            first = sum(event.seq <= after for event in messages)
            end = first + limit
        case SearchJumpCursor(target=target):
            first = sum(event.seq < target for event in messages)
            end = first + limit
        case Around(place=place, before=before):
            at = min(sum(event.seq < place for event in messages), max(0, len(messages) - 1))
            end = min(len(messages), max(0, at - before) + limit)
            first = max(0, end - limit)
    page = messages[first:end]
    if not page:
        return MessagePage(page, None, None)
    return MessagePage(
        page,
        encoded(EarlierCursor(session_id=session_id, before=page[0].seq)) if first > 0 else None,
        encoded(LaterCursor(session_id=session_id, after=page[-1].seq)) if page[-1].seq < last else None,
    )
