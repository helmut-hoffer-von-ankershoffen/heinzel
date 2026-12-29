"""The person reads every word their Heinzels write to each other, and hz wakes whom nobody woke (ADR 0217).

Only the person sees this, in the app and at a terminal: a message may repeat what a Heinzel read of their data.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._message_journal",
    "heinzel.modules.heinzel._message_wakes",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._user_chat",
]

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import Field, JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel, Module, NothingDue
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._job_operations import HEADS
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._job_times import zone_name
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import HeinzelMessage, HeinzelMessages
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._user_chat import UserChatService

if TYPE_CHECKING:
    from rich.console import RenderableType

MOST: Final = 200


def _as_read(message: HeinzelMessage) -> HeinzelMessage:
    """The message as its person reads it: what a command printed or a sub-Heinzel found shows no key (ADR 0242)."""
    return message.model_copy(update={"text": hidden(message.text)}) if message.kind == "ended" else message


def messages_view(crud: SessionCrud, days: int, session: str | None = None, limit: int = MOST) -> HeinzelMessages:
    """What was written in these days, today included; `session`: only from and to this Heinzel."""
    journal = MessageJournal(crud)
    facts, today = journal.facts(), datetime.now(UTC).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    since = today - timedelta(days=days - 1)
    those = facts.since(since) if session is None else facts.about(("", session))
    found = [each for each in those if each.event.ts >= since]
    return HeinzelMessages(
        messages=[_as_read(journal.message(facts, each)) for each in found[-limit:]],
        more=len(found) > limit,
        zone=zone_name(),
    )


def _render(result: HeinzelMessages) -> "RenderableType":
    from heinzel.modules.heinzel._message_render import render_messages  # noqa: PLC0415 - only a terminal needs it

    return render_messages(result)


def _wakes(kernel: Kernel, crud: SessionCrud, chat: UserChatService) -> MessageWakes:
    return MessageWakes(kernel, crud, chat)


def register_message_operations(module: Module) -> None:
    """Declare who wakes a reader, and what the person can read."""
    module.service(MessageWakes, _wakes)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def messages(
        service: SessionCrud,
        current: CurrentUser,
        days: Annotated[int, Field(ge=1, le=60, description="How many days; 1 is today.")] = 1,
        session_id: Annotated[
            SessionId | None, Field(description="Only what this Heinzel wrote or got; empty: all of them.")
        ] = None,
        limit: Annotated[int, Field(ge=1, le=MOST, description="At most so many, the newest.")] = MOST,
    ) -> HeinzelMessages:
        """Show what your Heinzels wrote to each other, word for word.

        Raises:
            HeinzelError: If an agent asks.
        """
        if not is_the_owner(current):
            msg = "Only you read what your Heinzels write to each other, in the app or at a terminal"
            raise HeinzelError(msg)
        return messages_view(service, days, session_id, limit)

    @module.job(schedule="* * * * *", name="messages-left", timeout="20m")
    def messages_left(wakes: MessageWakes) -> NothingDue | JsonValue:
        """Wake a Heinzel whose message woke nobody, because hz was closed too early or a limit held it back."""
        return wakes.left()


__all__ = ["messages_view", "register_message_operations"]
