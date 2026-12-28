"""One Heinzel of another workspace, as this one tells of it (ADR 0219).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import ValidationError

from heinzel.modules.heinzel._between_models import Neighbour, Person
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from heinzel.modules.heinzel._between import Page
    from heinzel.modules.heinzel._between_store import Connection


def moment(at: float | None) -> datetime | None:
    """A time of the clock, in UTC."""
    return None if at is None else datetime.fromtimestamp(at, UTC)


def neighbour(there: "Connection", one: Person, page: "Page | None", *, believed: bool, chats: bool) -> Neighbour:
    """One Heinzel of another workspace: what that one said, with what its page says.

    `believed`: the copies of its notes count as the crew's word. Of a page that is not, or that may repeat a
    stranger's words, only the file is told. A name from a workspace at work is cut to what a name needs.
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


__all__ = ["moment", "neighbour", "only_a_name"]
