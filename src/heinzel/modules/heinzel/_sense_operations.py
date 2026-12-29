"""Where a Heinzel lives, for its page, and what it heard of its surroundings, word for word (ADR 0229).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._runs_on",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._user_chat",
]

from datetime import datetime
from typing import Annotated, Final

from pydantic import Field, JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel, Module, SessionEvent
from heinzel.modules.heinzel._beside import KIND, lines_of
from heinzel.modules.heinzel._job_operations import Identity
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._rewind import said_still
from heinzel.modules.heinzel._runs_on import in_parts, would_run_on
from heinzel.modules.heinzel._senses import lives_on, look_around, looked_at, sensed
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._talk_model import newest, wanted_in
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

_WEB: Final = frozenset({"web"})


class HeinzelHome(BaseModel):
    """Where a Heinzel lives. What hz doesn't know is empty or null, never guessed."""

    computer: str = Field(description="The name of its Mac.")
    kind: str = Field(description="What kind of Mac that is, never which one: no serial number.")
    town: str | None = Field(description="The town of that Mac, never an address and never where you are.")
    since: datetime | None = Field(description="Since when it lives there.")


class HeardLines(BaseModel):
    """What hz said to a Heinzel together with one message."""

    at: datetime = Field(description="When.")
    lines: list[str] = Field(description="Word for word as the AI got them.")


class HeinzelHeard(BaseModel):
    """What a Heinzel heard of its surroundings and of how it is, the newest first."""

    heard: list[HeardLines] = Field(description="Only messages that had such lines.")
    now: dict[str, JsonValue] = Field(
        default_factory=dict[str, JsonValue],
        description="All it senses as things stand, as its own profile tells it: `load`, `outside`, `your_person` and "
        "so on. What hz doesn't know is missing.",
    )
    as_of: datetime | None = Field(
        default=None,
        description="When hz last looked around for `now`; null while it hasn't. The load is always fresh.",
    )


def _person_only(current: CurrentUser) -> None:
    if not is_the_owner(current):
        msg = "Only you see this, in the app"
        raise HeinzelError(msg)


def _runs_on(chat: UserChatService, session: str, events: list[SessionEvent]) -> dict[str, JsonValue]:
    """What its next answer runs on, as its AI will be told; nothing where none can start now."""
    try:
        wanted = wanted_in(newest(events)).on(chat.access_of(session) or "")
        return {"runs_on": {**in_parts(would_run_on(chat.runs_on(session, wanted), chat.last_named))}}
    except HeinzelError:
        return dict[str, JsonValue]()


def register_sense_operations(module: Module) -> None:
    """Declare both; no agent has them, for a Heinzel reads its own profile instead."""

    @module.operation(private=True, heads=_WEB, audience="everyday")
    def home(service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity) -> HeinzelHome:
        """Show on which Mac a Heinzel lives, in which town, and since when."""
        _person_only(current)
        events = service.repository.control_read(session_id).events
        look_around(kernel, service)
        computer, kind, town = lives_on(service)
        return HeinzelHome(computer=computer, kind=kind, town=town, since=events[0].ts if events else None)

    @module.operation(private=True, heads=_WEB, audience="everyday")
    def heard(  # noqa: PLR0913, PLR0917 - its records, its AI, and who asks
        service: SessionCrud,
        chat: UserChatService,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        limit: Annotated[int, Field(ge=1, le=100, description="How many messages, newest first.")] = 10,
    ) -> HeinzelHeard:
        """Show what a Heinzel heard of its surroundings with your messages, and what it senses now."""
        _person_only(current)
        look_around(kernel, service)
        events = service.repository.control_read(session_id).events
        kept = [event for event in said_still(events) if event.kind == KIND]
        found = [HeardLines(at=each.ts, lines=lines_of(service, session_id, each)) for each in kept[-limit:]]
        return HeinzelHeard(
            heard=[each for each in reversed(found) if each.lines],
            now=_runs_on(chat, session_id, events) | sensed(service, session_id, events),
            as_of=looked_at(service),
        )


__all__ = ["HeardLines", "HeinzelHeard", "HeinzelHome", "register_sense_operations"]
