"""The sending of one message, and how the terminal gets its answer.

The app sends a message and asks for its answer in two calls. In the terminal nobody knew of the second one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_a_card",
    "heinzel.modules.heinzel._session_crud",
]

import shlex
from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from heinzel import Module
from heinzel.modules.heinzel._about_a_card import AboutCard, PlaceFirst, Points, WhenBusy, Words, send
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import Along, MessageAccepted, RequestId, SessionId

if TYPE_CHECKING:
    from rich.console import RenderableType


Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]


def render_queued(result: MessageAccepted) -> "RenderableType":
    """That the message has no answer yet, and the exact command that gets it."""
    from rich.text import Text  # noqa: PLC0415 - only the terminal draws

    session = shlex.quote(result.session_id)
    if result.disposition == "steered":
        said, command = "Added to the answer that is being written. Read it", f"session {session}"
    else:
        said, command = (
            "Sent, not answered yet. Get the answer",
            f"answer-chat {session} {shlex.quote(result.request_id)}",
        )
    return Text(f"{said}:\n  hz heinzel {command}", overflow="ignore", no_wrap=True)


def register_chat(module: Module) -> None:
    """Register the sending of one message: here, where how the terminal hears of it is said."""

    @module.operation(private=True, read_only=False, audience="everyday", agents="propose", render=render_queued)
    def chat(  # noqa: PLR0913, PLR0917 - one message, to whom, what it is about and what goes along
        service: SessionCrud,
        session_id: Identity,
        request_id: Request,
        message: Words,
        when_busy: WhenBusy = "follow_up",
        about: AboutCard = None,
        things: Along = None,
        place_first: PlaceFirst = None,
        pointed: Points = None,
    ) -> MessageAccepted:
        """Durably queue a message for this Heinzel; acceptance is distinct from a completed model answer."""
        return send(service, session_id, request_id, message, when_busy, things, pointed, about, place_first)
