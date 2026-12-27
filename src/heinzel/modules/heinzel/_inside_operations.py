"""What the side panel of a chat reads: what the chat has cost, and what it can use by place.

Private reads for the person at the app and at the command line; no Heinzel and no other agent hears them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_tools",
    "heinzel.modules.heinzel._inside",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._user_chat",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, Module
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._chat_tools import ChatToolPlaces, tool_places
from heinzel.modules.heinzel._inside import ChatInside, ChatSums, price_levels
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._user_chat import UserChatService

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
_SUMS: Final[list[ChatSums]] = []


def _sums() -> ChatSums:
    if not _SUMS:
        _SUMS.append(ChatSums())
    return _SUMS[0]


def register_inside_operations(module: Module) -> None:
    """Declare the two private reads of the chat's side panel."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_inside(chat: UserChatService, service: SessionCrud, session_id: Identity) -> ChatInside:
        """Show what a chat has cost so far, and what the next answer would cost at each level."""
        events = service.repository.control_read(session_id).events
        added = _sums().of(service, session_id, events)
        return ChatInside(
            session_id=session_id,
            so_far=added.so_far,
            levels=price_levels(chat.talks_on(session_id), added.used),
        )

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_tools(
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        place: Annotated[
            str, Field(max_length=200, description="Also name the single things of this place, e.g. `calendar`.")
        ] = "",
    ) -> ChatToolPlaces:
        """List the places a Heinzel can use in its chat, and what it can do at one of them."""
        return tool_places(kernel, current, service, session_id, place)
