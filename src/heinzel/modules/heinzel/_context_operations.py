"""The operations about how full a chat is, and about its summary (ADR 0203).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_room",
    "heinzel.modules.heinzel._context_models",
    "heinzel.modules.heinzel._context_text",
    "heinzel.modules.heinzel._context_text_models",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._session_crud",
]

import asyncio
from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._chat_room import LETTERS, ChatRoom
from heinzel.modules.heinzel._context_models import ChatContext, ChatSummary
from heinzel.modules.heinzel._context_text import ContextReader
from heinzel.modules.heinzel._context_text_models import AnswerContext, ContextText
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]

_WEB: Final = frozenset({"web"})
_TURN: Final = r"^[a-z]+-[0-9a-f]{8,64}$"


def person_only(current: CurrentUser) -> None:
    """Refuse everybody but the owner of this hz, as a person.

    Raises:
        HeinzelError: If somebody or something else asks.
    """
    if not is_the_owner(current):
        msg = "Only you see this, in the app"
        raise HeinzelError(msg)


class SumUpStopped(BaseModel):
    """What came of a Stop."""

    stopping: bool = Field(description="False: nothing was being summed up any more.")


def register_context_operations(module: Module) -> None:
    """Register what a person asks and does about how full a chat is."""
    module.service(ChatRoom)

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_context(
        service: ChatRoom,
        session_id: Identity,
        every: Annotated[
            bool, Field(description="List every single thing, not only the 20 largest of a part.")
        ] = False,
    ) -> ChatContext:
        """Show how full the AI's memory of a chat is, what fills it, and what the next question costs."""
        return service.context(session_id, every=every)

    @module.operation(private=True, heads=_WEB, audience="everyday")
    def answer_context(  # noqa: PLR0913, PLR0917 - what a reader is made of, and which answer
        kernel: Kernel,
        crud: SessionCrud,
        current: CurrentUser,
        room: ChatRoom,
        session_id: Identity,
        turn_id: Annotated[str, Field(pattern=_TURN, description="The answer's `turn_id`.")],
    ) -> AnswerContext:
        """Show what the AI had before it when it gave one answer: its rules, tools, talk, notes and files."""
        person_only(current)
        return ContextReader(kernel, crud, current, room, session_id, turn_id).of_answer()

    @module.operation(private=True, heads=_WEB, audience="everyday")
    def context_text(  # noqa: PLR0913, PLR0917 - what a reader is made of, and which text
        kernel: Kernel,
        crud: SessionCrud,
        current: CurrentUser,
        room: ChatRoom,
        session_id: Identity,
        ref: Annotated[str, Field(min_length=1, max_length=400, description="Which one, as `ref` of a thing there.")],
        turn_id: Annotated[
            str | None,
            Field(pattern=_TURN, description="As this answer had it; left out: as the next question has it."),
        ] = None,
    ) -> ContextText:
        """Show one thing of what an AI has before it, word for word: a rule, a tool, a message, what it sensed."""
        person_only(current)
        return ContextReader(kernel, crud, current, room, session_id, turn_id).text(ref)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def sum_up(service: ChatRoom, session_id: Identity) -> ChatContext:
        """Sum up the older part of a chat now, so that it takes less room; the messages stay as they are."""
        return asyncio.run(service.sum_up(session_id))

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def sum_up_at(
        service: ChatRoom,
        session_id: Identity,
        kb: Annotated[
            int | None, Field(ge=1, le=1000, description="How long the talk may get, in kB; left out: by itself.")
        ] = None,
    ) -> ChatContext:
        """Choose how long a chat may get before its older part is summed up; it holds from the next answer on."""
        return service.sum_up_at(session_id, kb)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def stop_sum_up(service: ChatRoom, session_id: Identity) -> SumUpStopped:
        """Stop the summary that is being written; the chat stays as it was."""
        return SumUpStopped(stopping=service.stop(session_id))

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_summary(service: ChatRoom, session_id: Identity) -> ChatSummary:
        """Show what a Heinzel still knows of the older part of a chat, and what you added to it."""
        return service.summary(session_id)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def add_to_summary(
        service: ChatRoom,
        session_id: Identity,
        text: Annotated[str, Field(min_length=1, max_length=LETTERS, description="What is missing, in one line.")],
    ) -> ChatSummary:
        """Add what is missing in a chat's summary; the Heinzel reads it with every question from now on."""
        return service.add(session_id, text)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def take_out_of_summary(
        service: ChatRoom,
        session_id: Identity,
        line_id: Annotated[
            str, Field(min_length=1, max_length=64, description="The line, as `chat-summary` names it.")
        ],
    ) -> ChatSummary:
        """Take a line of yours out of a chat's summary again."""
        return service.take_out(session_id, line_id)
