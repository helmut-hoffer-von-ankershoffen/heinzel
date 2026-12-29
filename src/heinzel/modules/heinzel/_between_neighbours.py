"""How one workspace speaks of the Heinzels of another one: what that one said, with what their pages say (ADR 0219)."""

__lazy_modules__ = ["heinzel.modules.heinzel._move_marks"]

import contextlib
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Neighbour, Person
from heinzel.modules.heinzel._move_marks import leaves_by
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from heinzel.modules.heinzel._between_pages import Page
    from heinzel.modules.heinzel._between_store import Connection
    from heinzel.modules.heinzel._session_crud import SessionCrud


def moment(at: float | None) -> datetime | None:
    """A time that is kept as a number."""
    return None if at is None else datetime.fromtimestamp(at, UTC)


def living_there(joined: "Sequence[Connection]", sessions: "SessionCrud") -> "Iterator[tuple[Connection, Person]]":
    """Who lives in which of these workspaces: nobody of this one, and each only where the oldest connection has it.

    Whoever lives here, or did, is nobody else's, whatever another workspace says, also a retired one and one whose
    records are damaged: else the page would ask there for the chat of a Heinzel that lives here (ADR 0243). Only one
    that left by a move lives there from then on (ADR 0225).

    Yields:
        A connection and one Heinzel of it, in the order of `joined`, which has the newest first.
    """
    homes = {each.id: there.id for there in joined for each in there.people or []}
    for each in sessions.repository.heads():
        if each.session in homes and not _moved_away(sessions, each.session):
            del homes[each.session]
    for there in joined:
        yield from ((there, each) for each in there.people or [] if homes.get(each.id) == there.id)


def _moved_away(sessions: "SessionCrud", heinzel: str) -> bool:
    with contextlib.suppress(HeinzelError, OSError):
        return leaves_by(sessions.repository.control_read(heinzel).events) is not None
    return False  # what hz can't read lives here still


def neighbour(there: "Connection", one: Person, page: "Page | None", *, believed: bool, chats: bool) -> Neighbour:
    """One Heinzel of another workspace: what that one said, with what its page says.

    `believed`: the copies of its notes count as the crew's word. Of a page that is not, or that may repeat a
    stranger's words, only the file is told. A name from a workspace at work is cut to what a name needs.
    `chats`: whether its chat can be opened from here (ADR 0243).
    """
    said = page if page is not None and believed and not page.marked else None
    return Neighbour(
        id=one.id,
        name=one.name if there.shares == "everything" else only_a_name(one.name),
        workspace=there.name,
        connection=there.id,
        role=one.role,
        jobs=one.jobs,
        wakes=one.wakes if there.shares == "everything" else [],
        look=_look(one),
        mood=one.mood or (said.mood if said else ""),
        because=said.because if said else "",
        tags=list(said.tags) if said else [],
        follows=one.follows if there.shares == "everything" else [],
        page=page.path if page else "",
        home=there.address,
        path=f"/heinzel/{one.id}",
        as_of=datetime.fromtimestamp(there.people_at or 0, UTC),
        there=there.there,
        heard=moment(there.heard),
        chats=chats,
    )


def only_a_name(name: str) -> str:
    """Letters, digits and what stands between the parts of a name, three words at most: no room for an order."""
    return " ".join(re.sub(r"[^\w' -]", " ", name).split()[:3])[:40].strip() or "A Heinzel"


def _look(person: Person) -> HeinzelAppearance | None:
    try:
        return HeinzelAppearance.model_validate(person.look)
    except ValidationError:
        return None


__all__ = ["living_there", "moment", "neighbour", "only_a_name"]
