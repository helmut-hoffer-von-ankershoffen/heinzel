"""Which places the person switched off for one Heinzel's chat, or added to one message (ADR 0216).

It stands in the Heinzel's own record, by the place and never by an address. The chat's next question then goes out
without the tools of that place; a question that is being answered keeps what it began with. The Heinzel's jobs go by
their own yes (ADR 0197) and are not meant, and a place that is off for every Heinzel stays off here, too.

A place added to a message is a wish for that message alone: hz tells the Heinzel once to look there first.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
]

import json
from typing import TYPE_CHECKING, Final, cast

from heinzel import Kernel
from heinzel.kernel import FoundMcpServers
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.session._tool_places import PLACE, McpPlaces

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel import SessionEvent

SWITCHED: Final = "chat.place-switched"
FIRST: Final = "message.place-first"
_WISH = (
    "The MCP server {} was added to this message. Look there first, before the web and before what you know. "
    "If it has nothing that helps, say so in a few words and go on without it."
)


def off_here(events: "Iterable[SessionEvent]") -> frozenset[str]:
    """The places that are off in the chat with this record."""
    off = set[str]()
    for event in events:
        if event.kind == SWITCHED and isinstance(place := event.data.get("place"), str):
            (off.discard if event.data.get("on") is True else off.add)(place)
    return frozenset(off)


def switch_here(crud: SessionCrud, session: str, place: str, *, on: bool) -> None:
    """Switch one place on or off in this chat; nothing is recorded when it stands so already."""
    repository = crud.repository
    with repository.control_writer(session) as writer:
        if (place in off_here(repository.control_read(session).events)) is on:
            who = {"owner": repository.principal_id, "origin": repository.authentication}
            writer.append(SWITCHED, data={"place": place, "on": on, **who})


def servers_of(kernel: Kernel, places: frozenset[str]) -> frozenset[str]:
    """What the servers of these places are called among a chat's tools."""
    return kernel.resolve(McpPlaces).servers(places) if places and kernel.provides(McpPlaces) else frozenset()


def first_of(events: "Iterable[SessionEvent]", turn: str) -> str:
    """The place to look at first for the message that began `turn`; empty when the person added none."""
    for event in events:
        if (event.kind, event.key) == (FIRST, turn):
            return str(event.data.get("place", ""))
        if event.kind == "message.accepted" and turn == interactive_turn_id(str(event.data.get("message_id", ""))):
            # Chosen in its text, from the list behind an `@` (ADR 0232).
            pointed = cast("list[str]", event.data.get("pointed", []))
            if place := next((each for each in pointed if each.startswith(PLACE)), ""):
                return place
    return ""


def wish(kernel: Kernel, place: str, off: frozenset[str]) -> str:
    """What hz tells the Heinzel of the place the person added to a message; empty when this chat can't use it."""
    if place in off or not kernel.provides(FoundMcpServers):
        return ""
    usable = kernel.resolve(FoundMcpServers).names()
    return next(
        (_WISH.format(json.dumps(name)) for name in servers_of(kernel, frozenset({place})) if name in usable), ""
    )


__all__ = ["FIRST", "SWITCHED", "first_of", "off_here", "servers_of", "switch_here", "wish"]
