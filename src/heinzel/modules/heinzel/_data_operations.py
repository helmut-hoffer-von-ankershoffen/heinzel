"""What a Heinzel may read of your data: the open questions, your answer, and taking an Always back (ADR 0193).

The answer is a press in the signed-in app and comes from nowhere else: not from the command line, MCP or a token, and
never from an agent. The web app shows the questions as cards in the chat and the rights on the Heinzel's page.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_hour",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._user_chat",
]

from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module, clean_text
from heinzel.kernel import PRIVATE_WRITE
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._data_hour import hours, until
from heinzel.modules.heinzel._data_journal import (
    always_since,
    closed_questions,
    kept_in,
    missed,
    press,
    questions,
    take_back,
)
from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._job_sources import sources
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind

Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
Kind = Annotated[DataKind, Field(description="The kind of your data.")]
AT_THE_APP: Final = frozenset({"web-session", "web-device"})
"""Where a press comes from: the app, signed in on this computer or on a paired device."""
_NAME_LIMIT = 64


class DataRight(BaseModel):
    """A kind of your data this Heinzel may always read."""

    kind: DataKind = Field(description="The kind of data.")
    since: datetime = Field(description="When you pressed Always, in UTC.")


class DataHour(BaseModel):
    """A kind of your data this Heinzel may read in this chat for a while."""

    kind: DataKind = Field(description="The kind of data.")
    until: datetime = Field(description="When that ends by itself, in UTC.")


class DataQuestion(BaseModel):
    """A question of this Heinzel that waits for your press."""

    id: str = Field(description="The question, as the answer names it.")
    kind: DataKind = Field(description="The kind of data it wants to read.")
    source: JobSource | None = Field(
        default=None, description="Where a yes lets it read, as far as hz knows now: every account, and what is wrong."
    )


class DataClosed(BaseModel):
    """A question of this Heinzel that was never answered and can't be any more: the chat went on."""

    id: str = Field(description="The question.")
    kind: DataKind = Field(description="The kind of data it asked to read.")
    turn_id: str = Field(description="The answer it asked in.")


class DataMissed(BaseModel):
    """A kind of your data this Heinzel went without while nobody was there to ask."""

    kind: DataKind = Field(description="The kind of data.")
    at: datetime = Field(description="When it last went without, in UTC.")


class DataRights(BaseModel):
    """What this Heinzel may read of your data, what it asks for now, and what it went without."""

    session_id: SessionId = Field(description="The Heinzel.")
    ai: str | None = Field(description="The AI that gets what it reads; none when hz can't tell now.")
    allowed: list[DataRight] = Field(description="What it may always read, until you take it back.")
    hours: list[DataHour] = Field(description="What it may read in this chat for an hour, until you take it back.")
    questions: list[DataQuestion] = Field(description="What it asks you now, in the chat.")
    closed: list[DataClosed] = Field(description="What it asked and you left when the chat went on.")
    missed: list[DataMissed] = Field(description="What it went without while nobody was there, since your last word.")
    kept_in: datetime | None = Field(
        description="When it last went without a step outside hz while nobody was there, in UTC: it had read your data."
    )


class DataAnswered(BaseModel):
    """Your answer, and the message that carries it back into the conversation."""

    request_id: RequestId | None = Field(
        description="The accepted message to have answered now; none while another question of that answer is open."
    )
    message: str | None = Field(description="What the message says, in hz's own words.")


def _owner(current: CurrentUser) -> str:
    """The way the owner themselves asks; no agent, and nobody else.

    Raises:
        HeinzelError: If the caller is not the owner, may not write their private data, or is an agent.
    """
    context, caller = current.context(), caller_or_none()
    if (
        context.principal != current.owner()
        or PRIVATE_WRITE not in context.permissions
        or (caller is not None and caller.kind != "person")
    ):
        msg = "Only you decide what a Heinzel may read, and no agent does it for you"
        raise HeinzelError(msg)
    return context.authentication


def _pressed(current: CurrentUser) -> None:
    """Hold an answer to a press in the signed-in app.

    Raises:
        HeinzelError: If it comes from anywhere else.
    """
    if _owner(current) not in AT_THE_APP:
        msg = "Answer this on the card in the app's chat; a yes is only ever a press there"
        raise HeinzelError(msg)


def _ai(chat: UserChatService, session: str) -> str | None:
    """The name of the AI a turn of this Heinzel runs on now, on one line; None when none can be told."""
    try:
        plugin = chat.plugin_selected(session)
        if plugin is None:
            return "Claude Code" if chat.claude_level(session) is not None else None
    except HeinzelError:
        return None
    title = getattr(plugin.source.adapter, "title", None)
    words = " ".join(clean_text(title).split()) if isinstance(title, str) else ""
    return words[:_NAME_LIMIT] or plugin.source.name


def register_data_operations(module: Module) -> None:
    """Declare what a person sees and decides about a Heinzel's reading."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def data_rights(service: SessionCrud, chat: UserChatService, kernel: Kernel, session_id: Identity) -> DataRights:
        """Show what this Heinzel may read of your data, and what it asks you now."""
        events = service.repository.control_read(session_id).events
        asked = questions(events)
        where = {source.data: source for source in sources(kernel, {question.kind for question in asked})}
        return DataRights(
            session_id=session_id,
            ai=_ai(chat, session_id),
            allowed=[DataRight(kind=kind, since=since) for kind, since in always_since(events).items()],
            hours=[
                DataHour(kind=kind, until=ends)
                for kind, pressed in hours(events, service.clock()).items()
                if (ends := until(pressed.data)) is not None
            ],
            questions=[DataQuestion(id=each.id, kind=each.kind, source=where.get(each.kind)) for each in asked],
            closed=[DataClosed(id=q.id, kind=q.kind, turn_id=q.turn) for q in closed_questions(events)],
            missed=[DataMissed(kind=kind, at=at) for kind, at in missed(events).items()],
            kept_in=kept_in(events),
        )

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def answer_data_question(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        question: Annotated[str, Field(pattern=r"^data-[0-9a-f]{32}$", description="The question you answer.")],
        answer: Annotated[
            Literal["always", "hour", "once", "no"],
            Field(
                description="`always` until you take it back, `hour` for reading in this chat in the next hour, `once` "
                "for the next answer only, or `no`."
            ),
        ],
    ) -> DataAnswered:
        """Answer whether this Heinzel may read a kind of your data; only your own press in the app counts."""
        _pressed(current)
        message = press(service, session_id, question, answer)
        return DataAnswered(
            request_id=message.request_id if message else None, message=message.text if message else None
        )

    @module.operation(
        private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday", agents="never"
    )
    def take_back_data(service: SessionCrud, current: CurrentUser, session_id: Identity, kind: Kind) -> None:
        """Take back that this Heinzel may read a kind of your data, also in an answer that runs."""
        _owner(current)
        take_back(service.repository, session_id, kind, service.clock())
