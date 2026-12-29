"""One chat turn's operations: answer it, see where it stands, stop it, set it aside.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_done",
    "heinzel.modules.heinzel._chat_room",
    "heinzel.modules.heinzel._context_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._next_in_line",
    "heinzel.modules.heinzel._rewind_operations",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._taken_up",
    "heinzel.modules.heinzel._turn_ahead",
    "heinzel.modules.heinzel._turn_did",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._user_chat",
    "heinzel.modules.heinzel._user_chat_models",
    "heinzel.modules.heinzel._why_unanswered",
]

from typing import Annotated, Literal

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._answer_done import register_answer_done
from heinzel.modules.heinzel._chat_room import ChatRoom
from heinzel.modules.heinzel._context_operations import register_context_operations
from heinzel.modules.heinzel._job_reader import as_seen, for_who_waited, is_the_person
from heinzel.modules.heinzel._next_in_line import hand_on
from heinzel.modules.heinzel._rewind_operations import register_rewind_operations
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._stop_now import StoppedTurn, run_answer
from heinzel.modules.heinzel._taken_up import AfterTheStart, TakenUp
from heinzel.modules.heinzel._turn_ahead import FirstAnswerOfTheLastChat
from heinzel.modules.heinzel._turn_did import did_so_far
from heinzel.modules.heinzel._turn_progress import UserTurnSteps
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.heinzel._user_chat_models import UserChatAnswer, UserTurnResolution, UserTurnState
from heinzel.modules.heinzel._why_unanswered import why_kept, why_unanswered
from heinzel.services.session._first_answer import FirstAnswer

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]


def register_turn_operations(module: Module) -> None:
    """Register what a person does with one turn of their own conversation, how full it is, and what gets one ready."""
    module.service(FirstAnswer, _first_answer)
    register_context_operations(module)
    register_rewind_operations(module)
    register_answer_done(module)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def answer_chat(
        service: UserChatService, crud: SessionCrud, room: ChatRoom, session_id: Identity, request_id: Request
    ) -> UserChatAnswer:
        """Answer one authenticated user's accepted message; an interrupted request is never silently replayed."""
        with why_kept(session_id, request_id):
            answer = run_answer(service.answer(session_id, request_id))
        hand_on(service, crud, answer)
        room.ahead(session_id)
        seen = as_seen(crud, [answer.message])[0]
        return answer.model_copy(update={"message": for_who_waited(crud, session_id, seen)})

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_turn_state(
        service: UserChatService, crud: SessionCrud, session_id: Identity, request_id: Request
    ) -> UserTurnState:
        """Read the recorded turn state; unresolved may still be running."""
        state = service.turn_state(session_id, request_id)
        if state.running and state.turn_id and is_the_person(crud.repository.authentication):
            did = did_so_far(crud, session_id, state.turn_id, service.titles)
            return state.model_copy(update={"did": did})
        if state.running or state.status not in {"pending", "unresolved"}:
            return state
        return state.model_copy(update={"why": why_unanswered(session_id, request_id)})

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
    def stop_chat_turn(
        service: UserChatService, crud: SessionCrud, session_id: Identity, request_id: Request
    ) -> StoppedTurn:
        """Stop the answer that is being written; what it has done stays, a change that has begun is finished."""
        stopped = service.stop(session_id, request_id)
        answer = stopped.answer and for_who_waited(crud, session_id, stopped.answer)
        return stopped.model_copy(update={"answer": answer})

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
    return AfterTheStart(TakenUp(chat, crud, current).look, FirstAnswerOfTheLastChat(chat, crud, current).prepare)
