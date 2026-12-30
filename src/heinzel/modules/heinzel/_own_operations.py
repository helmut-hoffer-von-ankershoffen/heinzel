"""What a person sees and changes of the schedule a Heinzel keeps itself (ADR 0206).

An agent over MCP may read it, without the words that were written after a read. It changes nothing and is offered no
change: only its person does, in the app, at a terminal or over the API.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_standing",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._own_tools",
    "heinzel.modules.heinzel._own_view",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_ends",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._session_crud",
]

import secrets
from datetime import UTC, date, datetime
from typing import Annotated, Final

from pydantic import Field, ValidationError
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._change_models import THE_PERSON
from heinzel.modules.heinzel._job_models import Tell
from heinzel.modules.heinzel._job_operations import Identity, owner_only
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import MAX_PROMPT, MAX_WHAT, OwnEntry, OwnPause, OwnTimes, OwnWhen, Where
from heinzel.modules.heinzel._own_standing import standing_entry, switch_standing
from heinzel.modules.heinzel._own_times import with_days
from heinzel.modules.heinzel._own_tools import moment
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._rule_ends import with_ends_beside
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._rule_sides import with_rule_beside
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId
from heinzel.services.core import _jobs_changed

HEADS: Final = frozenset({"cli", "web", "api-private", "mcp-stdio"})
CHANGES: Final = HEADS - {"mcp-stdio"}
"""Who may change it, as with a job: no agent is even offered it."""
EntryId = Annotated[RequestId, Field(description="The entry, as `own-schedule` names it.")]


def _render(result: OwnTimes) -> RenderableType:
    from heinzel.modules.heinzel import _own_render  # noqa: PLC0415 - only a terminal needs it

    return _own_render.render_own(result)


def _switch(service: SessionCrud, session: str, entry_id: str, pause: OwnPause | None) -> None:
    """Pause an entry, or let it go on; nothing of a pause is caught up on."""
    journal = OwnJournal(service)
    if standing_entry(entry_id) is not None:
        switch_standing(journal, session, entry_id, pause, THE_PERSON)
        return
    entry = journal.one(session, entry_id).entry
    if pause is not None or entry.rests(datetime.now(UTC)):
        journal.save_entry(session, entry.model_copy(update={"pause": pause}))


def _with_sound(before: OwnEntry | None, said: bool | None) -> bool:
    """What was said, else as it was before."""
    return said if said is not None else before is not None and before.with_sound


def _let_sound(service: SessionCrud, session: str, entry_id: str, *, on: bool) -> None:
    journal = OwnJournal(service)
    entry = journal.one(session, entry_id).entry if standing_entry(entry_id) is None else None
    if entry is None or entry.tell == "never":
        msg = "It sends no notification, so no sound can go with it"
        raise HeinzelError(msg)
    if entry.with_sound is not on:
        journal.save_entry(session, entry.model_copy(update={"with_sound": on}))


def _changed(service: SessionCrud, kernel: Kernel, session: str) -> OwnTimes:
    _jobs_changed.tell(kernel.settings.state_dir)
    return own_times(service, session, kernel=kernel)


def _register_sound(module: Module) -> None:
    @module.operation(private=True, read_only=False, heads=CHANGES, audience="everyday", agents="never", render=_render)
    def sound_own_entry(  # noqa: PLR0913, PLR0917 - which entry, and yes or no
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        entry_id: EntryId,
        on: Annotated[bool, Field(description="Whether its notification comes with a sound.")] = True,
    ) -> OwnTimes:
        """Let one entry of a Heinzel's own schedule tell you with a sound, or without one again.

        Raises:
            HeinzelError: If hz set it for every Heinzel, or it sends no notification.
        """
        owner_only(current)
        _let_sound(service, session_id, entry_id, on=on)
        return _changed(service, kernel, session_id)


def _beside(before: OwnEntry | None, when: OwnWhen) -> OwnWhen:
    """The times of an entry that is written anew whole, with the rule it had: an end left out is taken away."""
    if before is None:
        return when
    said = {} if when.once is not None else {"until": when.until, "count": when.count}  # one moment can't say any
    return with_ends_beside(before.when, with_rule_beside(before.when, when), said)


def register_own_operations(module: Module) -> None:
    """Declare the list and the four changes."""
    _register_sound(module)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def own_schedule(service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity) -> OwnTimes:
        """Show when a Heinzel wakes itself and with which words, each in one line."""
        mine = is_the_owner(current)
        times = own_times(service, session_id, hears_all=mine, kernel=kernel)
        if mine:
            return times
        hidden = {"line": "Left out here: it may repeat private data.", "prompt": "", "rule": None}
        entries = [
            each.model_copy(update=hidden) if each.after_reading or each.rule is not None else each
            for each in times.entries
        ]
        return times.model_copy(update={"entries": entries})

    @module.operation(private=True, read_only=False, heads=CHANGES, audience="everyday", agents="never", render=_render)
    def save_own_entry(  # noqa: PLR0913, PLR0917 - an entry in plain fields, so that nobody writes JSON for it
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        what: Annotated[
            str, Field(min_length=1, max_length=MAX_WHAT, description="What it does: “looks whether the parcel came”.")
        ],
        prompt: Annotated[str, Field(min_length=1, max_length=MAX_PROMPT, description="The words it wakes with.")],
        every_minutes: Annotated[int | None, Field(ge=5, le=1440, description="Every so many minutes.")] = None,
        first: Annotated[str, Field(description="With every so many minutes: not before this time, like 08:00.")] = "",
        last: Annotated[str, Field(description="And not after this one, like 22:00.")] = "",
        at: Annotated[list[str] | None, Field(description="Or clock times, like 07:00.")] = None,
        days: Annotated[list[str] | None, Field(description="Only on these days, like mon; empty: every day.")] = None,
        once: Annotated[str, Field(description="Or one moment, like 2027-01-04T15:30; then it is over.")] = "",
        until: Annotated[str, Field(description="When all of it ends: a moment or a day; empty: no end.")] = "",
        times: Annotated[int | None, Field(ge=1, le=1000, description="Only so many times; empty: no end.")] = None,
        starts: Annotated[date | None, Field(description="The first day; empty: at once.")] = None,
        every_weeks: Annotated[int | None, Field(ge=2, le=8, description="With days: every so many weeks.")] = None,
        of_month: Annotated[
            list[str] | None, Field(description="Or days of each month: 1, last, last fri, first workday.")
        ] = None,
        not_on: Annotated[list[date] | None, Field(description="Days it leaves out, like 2027-02-02.")] = None,
        tell: Annotated[Tell, Field(description="When it sends you a notification.")] = "needs-you",
        where: Annotated[
            Where | None, Field(description="Where it comes: phone, here or both; empty: as before, else hz decides.")
        ] = None,
        with_sound: Annotated[
            bool | None, Field(description="Whether it comes with a sound; empty: as before, else without.")
        ] = None,
        entry_id: Annotated[str, Field(max_length=128, description="The entry this replaces; empty: a new one.")] = "",
    ) -> OwnTimes:
        """Wake a Heinzel at times with your words, or write an entry of its schedule anew; it counts at once.

        Raises:
            HeinzelError: If it isn't you, the times don't fit, or it would wake more often than a day allows.
        """
        owner_only(current)
        now, journal = datetime.now(UTC), OwnJournal(service)
        before = journal.one(session_id, entry_id).entry if entry_id else None
        trigger = rule_in(before.when) if before is not None else None
        timed = any((every_minutes, first, last, at, days, once, starts, every_weeks, of_month, not_on))
        try:
            when = OwnWhen.model_validate(
                {
                    "rule": trigger if not timed else None,  # its times are left out, so it stays on its trigger
                    "every_minutes": every_minutes,
                    "first": first or None,
                    "last": last or None,
                    "times": at or [],
                    "days": days or [],
                    "once": moment(once, now) if once else None,
                    "until": moment(until, now, end=True) if until else None,
                    "count": times,
                    "starts": starts,
                    "every_weeks": every_weeks,
                    "of_month": of_month or [],
                    "not_on": sorted(set(not_on or [])),
                }
            )
            when = _beside(before, with_days(when, now))
            if rule_in(when) is not None and before is not None:
                when = when.model_copy(update={"aside": before.when.aside})
            entry = OwnEntry(
                entry_id=entry_id or f"own-{secrets.token_hex(4)}",
                what=what,
                prompt=prompt,
                when=when,
                tell=tell,
                where=where or (before.where if before is not None else None),
                with_sound=_with_sound(before, with_sound),
                pause=before.pause if before is not None else None,
                runs_on=before.runs_on if before is not None else None,
                after_reading=before is not None and before.after_reading and before.prompt == prompt,
            )
        except ValidationError as exc:
            raise HeinzelError(exc.errors()[0]["msg"].removeprefix("Value error, ")) from None
        journal.save_entry(session_id, entry)
        return _changed(service, kernel, session_id)

    @module.operation(private=True, read_only=False, heads=CHANGES, audience="everyday", agents="never", render=_render)
    def pause_own_entry(  # noqa: PLR0913, PLR0917 - which entry, until when and why
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        entry_id: EntryId,
        until: Annotated[
            str, Field(description="When it goes on by itself, like 2027-01-04T08:00; empty: when you say so.")
        ] = "",
        why: Annotated[str, Field(max_length=MAX_WHAT, description="Why, in a few words.")] = "",
    ) -> OwnTimes:
        """Pause one entry of a Heinzel's own schedule; it can't start that again itself."""
        owner_only(current)
        end = moment(until, datetime.now(UTC)) if until else None
        _switch(service, session_id, entry_id, OwnPause(by="person", why=why, until=end))
        return _changed(service, kernel, session_id)

    @module.operation(private=True, read_only=False, heads=CHANGES, audience="everyday", agents="never", render=_render)
    def resume_own_entry(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, entry_id: EntryId
    ) -> OwnTimes:
        """Let a paused entry of a Heinzel's own schedule go on; nothing of the pause is caught up on."""
        owner_only(current)
        _switch(service, session_id, entry_id, None)
        return _changed(service, kernel, session_id)

    @module.operation(private=True, read_only=False, heads=CHANGES, audience="everyday", agents="never", render=_render)
    def drop_own_entry(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, entry_id: EntryId
    ) -> OwnTimes:
        """Take one entry out of a Heinzel's own schedule.

        Raises:
            HeinzelError: If hz set it for every Heinzel; that one can only be paused.
        """
        owner_only(current)
        if standing_entry(entry_id) is not None:
            msg = "hz sets this for every Heinzel; you can pause it"
            raise HeinzelError(msg)
        OwnJournal(service).drop_entry(session_id, entry_id)
        return _changed(service, kernel, session_id)
