"""One chat turn's operations: answer it, see where it stands, stop it, set it aside.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_ahead",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._user_chat",
    "heinzel.modules.heinzel._user_chat_models",
]

import asyncio
from typing import Annotated, Literal

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._turn_ahead import FirstAnswerOfTheLastChat
from heinzel.modules.heinzel._turn_progress import UserTurnSteps
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.heinzel._user_chat_models import UserChatAnswer, UserTurnResolution, UserTurnState, UserTurnStop
from heinzel.services.session._first_answer import FirstAnswer

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]


def register_turn_operations(module: Module) -> None:
    """Register what a person does with one turn of their own conversation, and what gets the first one ready."""
    module.service(FirstAnswer, _first_answer)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def answer_chat(service: UserChatService, session_id: Identity, request_id: Request) -> UserChatAnswer:
        """Answer one authenticated user's accepted message; an interrupted request is never silently replayed."""
        return asyncio.run(service.answer(session_id, request_id))

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_turn_state(service: UserChatService, session_id: Identity, request_id: Request) -> UserTurnState:
        """Read the recorded turn state; unresolved may still be running."""
        return service.turn_state(session_id, request_id)

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_turn_steps(
        service: UserChatService,
        session_id: Identity,
        turn_id: Annotated[
            str, Field(pattern=r"^interactive-[0-9a-f]{64}$", description="The turn, as its answer names it.")
        ],
    ) -> UserTurnSteps:
        """Show every step of one turn in plain words, without the arguments."""
        return service.steps(session_id, turn_id)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def stop_chat_turn(service: UserChatService, session_id: Identity, request_id: Request) -> UserTurnStop:
        """Stop the answer that is being written; what it has done stays, a change that has begun is finished."""
        return service.stop(session_id, request_id)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def abandon_chat_turn(
        service: UserChatService,
        session_id: Identity,
        request_id: Request,
        acknowledge_uncertain: Annotated[
            bool, Field(strict=True, description="Confirm the outcome may be unknown and no retry or undo occurs.")
        ],
        expected_status: Annotated[
            Literal["pending", "unresolved"], Field(description="The exact state the owner acknowledged.")
        ],
    ) -> UserTurnResolution:
        """Set aside a stopped uncertain turn or eligible unstarted input; never retry or undo effects.

        Raises:
            HeinzelError: If the uncertain outcome was not acknowledged.
        """
        if not acknowledge_uncertain:
            msg = "Acknowledge the uncertain outcome before setting this turn aside"
            raise HeinzelError(msg)
        return service.abandon(session_id, request_id, expected_status=expected_status)


def _first_answer(chat: UserChatService, crud: SessionCrud, current: CurrentUser) -> FirstAnswer:
    return FirstAnswerOfTheLastChat(chat, crud, current)
