"""What the person chose beside a message: the text on a card it is about (ADR 0197), or a place to look first (0216).

What the person typed is their word and stays as it is. Which card they meant is kept beside it, by hz's own number:
the subject over a text is a stranger's, and never stands in a message as if the person had said it. So is the place.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_places",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._turn_activity",
]

from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_places import FIRST
from heinzel.modules.heinzel._job_reader import is_the_person
from heinzel.modules.heinzel._point_models import Pointed, Points
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import MessageAccepted, MessageRequest

ABOUT: Final = "message.about"
Words = Annotated[str, Field(description="Your message to this Heinzel, kept privately.", max_length=32000)]
"""A message may also be only a photo: `a_message` refuses one with neither words nor anything added (ADR 0214)."""
WhenBusy = Annotated[
    Literal["follow_up", "steer"],
    Field(description="Queue a follow-up or request steering at the next safe boundary."),
]
AboutCard = Annotated[
    str | None,
    Field(
        pattern=r"^[a-f0-9]{16}/a[0-9]{1,4}$",
        description="The card with the waiting text your message is about, as CHAT/ID; the Heinzel writes it anew.",
    ),
]
PlaceFirst = Annotated[
    str | None,
    Field(
        pattern=r"^mcp-[0-9a-f]{1,64}$",
        description="A place your Heinzel looks at first for this message, as `tool-places` names it.",
    ),
]


def accept(
    crud: "SessionCrud", session: str, request: "MessageRequest", card: str | None, place: str | None = None
) -> "MessageAccepted":
    """Accept a message, and keep what was chosen beside it; the same request again is the same message.

    Raises:
        HeinzelError: If the request was made before with other words, about another card or with another place, or
            somebody else than its person points at things in it.
    """
    if getattr(request, "pointed", None) and not is_the_person(crud.repository.authentication):
        msg = "Only its person points at things in a message"
        raise HeinzelError(msg)
    if card is None and place is None:
        return crud.accept(session, request)
    turn = interactive_turn_id(request.request_id)
    with crud.repository.control_writer(session) as writer:  # first: a turn may start with the message
        if card is not None:
            writer.append(ABOUT, key=turn, turn=turn, data={"card": card})
        if place is not None:
            writer.append(FIRST, key=turn, turn=turn, data={"place": place})
        return crud.accept_within(session, request, writer)


def send(  # noqa: PLR0913, PLR0917 - one message, and all that was chosen beside it
    crud: "SessionCrud",
    session: str,
    request_id: str,
    text: str,
    when_busy: Literal["follow_up", "steer"],
    things: list[str] | None,
    pointed: list[Pointed] | None,
    card: str | None,
    place: str | None,
) -> "MessageAccepted":
    """Make a message of what was typed and chosen, and accept it."""
    from heinzel.modules.heinzel._session_models import a_message  # noqa: PLC0415 - they are read after this file

    return accept(crud, session, a_message(request_id, text, when_busy, things, pointed), card, place)


def card_of(events: "Iterable[SessionEvent]", turn: str) -> str:
    """The card the message that began `turn` is about; empty when it is about none."""
    return next((str(event.data.get("card", "")) for event in events if (event.kind, event.key) == (ABOUT, turn)), "")


__all__ = ["ABOUT", "FIRST", "AboutCard", "PlaceFirst", "Points", "WhenBusy", "Words", "accept", "card_of", "send"]
