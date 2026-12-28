"""The nights of a Heinzel for its page: what each one did, what it cost, and one press that takes a part back.

An agent has none of it: what a person took back must not be heard again as if it counted (ADR 0223).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._own_standing",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._user_chat",
]

import datetime as dt
from typing import TYPE_CHECKING, Annotated

from pydantic import Field, JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._dream_models import DreamNight, HeinzelLife
from heinzel.modules.heinzel._job_operations import HEADS, Identity, owner_only
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._own_standing import StandingEntry, register_standing_entry
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._own_models import OwnWhen
    from heinzel.modules.heinzel._own_standing import StandingWake

NightId = Annotated[str, Field(pattern=r"^night-[0-9a-f]{24}$", description="The night, as `dreams` names it.")]


class DreamNights(BaseModel):
    """The last nights of one Heinzel."""

    session_id: str = Field(description="The Heinzel.")
    nights: list[DreamNight] = Field(description="The newest first.")


def _when(crud: SessionCrud, session: str) -> "OwnWhen | None":
    from heinzel.modules.heinzel._dream import when_it_dreams  # noqa: PLC0415 - the service asks for it each minute
    from heinzel.modules.heinzel._dream_rest import switched_on  # noqa: PLC0415 - as above

    return when_it_dreams(crud, session) if switched_on() else None


def _waits(crud: SessionCrud, session: str, now: dt.datetime) -> bool:
    from heinzel.modules.heinzel._dream import somebody_writes  # noqa: PLC0415 - only a night that is due asks
    from heinzel.modules.heinzel._dream_rest import bad_moment  # noqa: PLC0415 - as above

    return bad_moment() or somebody_writes(crud, session, now)


def _run(wake: "StandingWake") -> JsonValue:
    from heinzel.modules.heinzel._dream import dream  # noqa: PLC0415 - only a night needs the engine

    return dream(wake)


def register_dreaming() -> None:
    """Let every Heinzel dream once a night; it stands in its own schedule, where its person pauses it.

    `heinzel.dreaming` switches it off for all of them: then it stands in no schedule.
    """
    from heinzel.modules.heinzel._dream_day import LATE  # noqa: PLC0415 - its one number

    register_standing_entry(
        StandingEntry(
            key="dream",
            what="thinks back on its day and tidies its notes",
            when=_when,
            run=_run,
            late=LATE,
            waits=_waits,
        )
    )


def register_dream_operations(module: Module) -> None:
    """Declare the list of nights, Undo and a night by hand."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def dreams(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        limit: Annotated[int, Field(ge=1, le=60, description="How many, newest first.")] = 7,
    ) -> DreamNights:
        """Show what a Heinzel did in its last nights: what it learned, joined and changed, and what it cost.

        Raises:
            HeinzelError: If an agent asks.
        """
        from heinzel.modules.heinzel._dream import nights  # noqa: PLC0415 - only the page asks

        if not is_the_owner(current):
            msg = "Only you see the nights of a Heinzel, in the app or at a terminal"
            raise HeinzelError(msg)
        return DreamNights(session_id=session_id, nights=nights(service, session_id, limit))

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def life(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        first: Annotated[dt.date | None, Field(description="Only from this day on, and from nearer.")] = None,
        last: Annotated[dt.date | None, Field(description="Only up to this day, and from nearer.")] = None,
    ) -> HeinzelLife:
        """Show the life of a Heinzel so far: its beginning, its turning points, its days, weeks and months.

        With `first` and `last` a month comes as its weeks and a week as its days, however long ago it was.

        Raises:
            HeinzelError: If an agent asks.
        """
        from heinzel.modules.heinzel._dream import life_now  # noqa: PLC0415 - only the page asks

        if not is_the_owner(current):
            msg = "Only you see the life of a Heinzel, in the app or at a terminal"
            raise HeinzelError(msg)
        return life_now(service, session_id, first, last)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def undo_dream(  # noqa: PLR0913, PLR0917 - which part of which night
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        night: NightId,
        number: Annotated[int, Field(ge=1, description="The change, as `dreams` numbers it.")],
    ) -> DreamNights:
        """Take back one thing a night did; the note is as it was, and what went into it is back."""
        from heinzel.modules.heinzel._dream import nights, undo  # noqa: PLC0415 - only a press needs it

        owner_only(current)
        undo(kernel, service, session_id, night, number)
        return DreamNights(session_id=session_id, nights=nights(service, session_id))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def dream_now(
        service: SessionCrud, kernel: Kernel, chat: UserChatService, current: CurrentUser, session_id: Identity
    ) -> DreamNights:
        """Let a Heinzel think back on its day now, as it does at night.

        Raises:
            HeinzelError: If nothing happened since the last night, or its jobs have used what a day allows.
        """
        from heinzel.modules.heinzel._dream import Night, nights  # noqa: PLC0415 - only a press needs it

        owner_only(current)
        if Night(kernel, service, chat, session_id).run() is None:
            msg = "Nothing happened since its last night, or its jobs have used what they may use today"
            raise HeinzelError(msg)
        return DreamNights(session_id=session_id, nights=nights(service, session_id))


__all__ = ["register_dream_operations", "register_dreaming"]
