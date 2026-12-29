"""How one workspace speaks of the Heinzels of another one: what that one said, with what their pages say (ADR 0219)."""

__lazy_modules__ = ["heinzel.modules.heinzel._move_marks"]

import contextlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Neighbour, Person
from heinzel.modules.heinzel._move_marks import leaves_by
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from heinzel.modules.heinzel._between_store import Connection
    from heinzel.modules.heinzel._session_crud import SessionCrud


def moment(at: float | None) -> datetime | None:
    """A time that is kept as a number."""
    return None if at is None else datetime.fromtimestamp(at, UTC)


@dataclass(frozen=True, slots=True)
class Page:
    """What the page of a Heinzel says about it, wherever it lives."""

    workspace: str
    session: str
    path: str
    """The file, from the folder of its workspace on."""
    mood: str = ""
    because: str = ""
    tags: tuple[str, ...] = ()
    marked: bool = False
    """Whether somebody else's words or private data may stand in it: then only its file is told."""


class Crew:
    """What the notes know of the Heinzels; without notes it is nothing."""

    def pages(self) -> Iterable[Page]:
        """Every page, those that came from other workspaces too."""
        return ()

    def follows(self, heinzel: str) -> Iterable[str]:
        """The tags a Heinzel of this workspace wants to hear of."""
        del heinzel
        return ()

    def all_follow(self, heinzels: Iterable[str]) -> dict[str, list[str]]:
        """The same of many, for each of them."""
        return {each: list(self.follows(each)) for each in heinzels}


def living_there(joined: "Iterable[Connection]", sessions: "SessionCrud") -> "Iterator[tuple[Connection, Person]]":
    """Everybody of the other workspaces, without who came home since that one last said who lives there (ADR 0225).

    Else the page would ask that one for the chat of a Heinzel that lives here (ADR 0243).

    Yields:
        The connection, and who lives behind it.
    """
    own = frozenset[str]()
    with contextlib.suppress(HeinzelError):  # nobody asks: the round of this workspace itself
        own = frozenset(sessions.repository.reserved_session_ids())
    for there in joined:
        for each in there.people or []:
            if each.id in own:
                with contextlib.suppress(HeinzelError, OSError):  # a damaged record: the other's word stands
                    if leaves_by(sessions.repository.control_read(each.id).events) is None:
                        continue
            yield there, each


def neighbour(there: "Connection", one: Person, page: Page | None, *, believed: bool, chats: bool) -> Neighbour:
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


__all__ = ["Crew", "Page", "living_there", "moment", "neighbour", "only_a_name"]
