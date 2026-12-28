"""The operations behind a Heinzel's hands in the calendar (ADR 0248).

What puts, changes and cancels has no head and no agent: it runs from a tool of the Heinzel that hz has checked, or
from the press on a card, which shows every value it runs with. The person sees what was done, takes it back, and
answers suggestions.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_hands",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._hands_words",
]

from typing import Annotated, Any, Final, Literal

from pydantic import AwareDatetime, Field

from heinzel import Calendar, CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import CapabilityView
from heinzel.modules.heinzel._calendar_hands import (
    CalendarDesk,
    ComesBack,
    Done,
    Entry,
    Kept,
    guests_of,
    kept,
    notes_hidden,
    when_said,
)
from heinzel.modules.heinzel._hands_journal import NOT_THERE, Hand, HandId, HandsJournal
from heinzel.modules.heinzel._hands_words import file_line, line_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._selection import CalendarChoice
from heinzel.spec._lets import OperationLet
from heinzel.spec._model import BaseModel
from heinzel.spec._outcomes import UnknownOutcomeError, nobody_knows

_HEADS: Final = frozenset({"cli", "web", "api-private"})
_WRITES: Final[dict[str, Any]] = {
    "private": True,
    "read_only": False,
    "heads": set(),
    "agents": "never",
    "requires": ["calendar:read,write"],
    # A calendar that is not there or can only be read is no Doctor finding: no Heinzel is offered these tools then.
    "health_feature": "calendar_hands",
}
_READS: Final[dict[str, Any]] = {
    "private": True,
    "heads": set(),
    "requires": ["calendar:read"],
    "optional": True,
    "data": "calendar",
    "contained": True,
}
_NOBODY_KNOWS: Final = (
    "Nobody knows whether “{title}” is in your calendar now: the calendar did not answer in time. Look there first. hz "
    "does not try it again, so that it never stands there twice"
)
_CHANGED_CARD: Final = "Nothing was done: the card does not say what it would do. Ask your Heinzel for a new one"

Whose = Annotated[SessionId, Field(description="The Heinzel.")]
When = Annotated[str, Field(max_length=200, description="When it is, in words.")]
Turn = Annotated[str, Field(max_length=200, description="The answer it belongs to.")]
Id = Annotated[str, Field(min_length=1, max_length=1024, description="The entry, in the calendar's own notation.")]


class Named(BaseModel):
    """The entry somebody means, as hz found it."""

    event: str = Field(description="The entry, in the calendar's own notation.")
    stands: Kept = Field(description="How it stands now.")
    mine: bool = Field(description="Whether it belongs to the person.")
    guests: int = Field(description="How many others are in it.")
    series: bool = Field(description="Whether it is one of a series.")
    notes_hidden: bool = Field(default=False, description="Whether its notes may hold more than hz can see.")
    comes_back: ComesBack = Field(default="itself", description="What Undo could make of it once it is cancelled.")


class Beside(BaseModel):
    """What else is at that time."""

    others: int = Field(description="How many other entries take time then.")
    sure: bool = Field(description="Whether every calendar could be read.")


class Did(BaseModel):
    """What was done, and the name of the record of it."""

    hand_id: str = Field(description="The name of the record, for taking it back.")
    line: str = Field(description="What was done, in hz's words.")
    done: Done = Field(description="What was done, with how it stood before and after.")


class HandShown(BaseModel):
    """One thing a Heinzel did outside hz, as its person sees it."""

    hand_id: str = Field(description="Its name, for taking it back.")
    turn: str = Field(description="The turn it was done in.")
    at: AwareDatetime = Field(description="When.")
    line: str = Field(description="What was done, in hz's words.")
    url: str = Field(default="", description="Where the file is that it made or changed; empty for an entry.")
    said: bool = Field(default=False, description="Whether the answer of that turn says it already.")
    state: Literal["done", "undone", "waits", "taken", "refused", "unsure"] = Field(
        description="Done or taken back; a suggestion waits, was taken or was refused, or was taken and nobody knows "
        "whether the calendar has it."
    )
    undo: str = Field(default="", description="What Undo does to others, such as its guests; empty when nothing.")


class Hands(BaseModel):
    """What a Heinzel did outside hz, the newest first."""

    session_id: str = Field(description="The Heinzel.")
    hands: list[HandShown] = Field(description="Each thing it did or suggested.")


class CalendarSuggestion(BaseModel):
    """An entry a Heinzel suggests; nothing of it is in the calendar yet."""

    session_id: str = Field(description="The Heinzel that suggests it.")
    hand_id: str = Field(description="The suggestion.")
    by: str = Field(description="The Heinzel's name.")
    title: str = Field(description="Its title.")
    start: AwareDatetime = Field(description="When it would start.")
    end: AwareDatetime = Field(description="When it would end.")
    all_day: bool = Field(default=False, description="Whether it would last all day.")
    place: str = Field(default="", description="Where it would be.")
    notes: str = Field(default="", description="Its notes.")
    moves: str | None = Field(default=None, description="The entry it would move; none for a new one.")
    why: str = Field(default="", description="Why it suggests it.")
    guests_told: int = Field(default=0, description="How many guests get a mail when it is taken.")
    unsure: bool = Field(
        default=False,
        description="Whether it was taken and nobody knows if the calendar has it; it can't be taken again.",
    )


class CalendarSuggestions(BaseModel):
    """All suggestions that wait for an answer."""

    suggestions: list[CalendarSuggestion] = Field(description="The suggestions, in the order they would begin.")


def _desk(calendar: Calendar, view: CapabilityView, settings: OrgSettings, choice: CalendarChoice) -> CalendarDesk:
    return CalendarDesk(calendar, view, settings, choice)


def _keep(crud: SessionCrud, session: str, turn: str, done: Done) -> Did:
    line = line_of(done)
    return Did(hand_id=HandsJournal(crud).did(session, turn, done, line), line=line, done=done)


def inner(kernel: Kernel, name: str) -> OperationLet:
    """One of the operations of this file, for the code that may run it."""
    return next(let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name))


def _person_only(current: CurrentUser) -> None:
    from heinzel.modules.heinzel._job_operations import owner_only  # noqa: PLC0415 - an hz in its update lacks it

    owner_only(current)


def register_calendar_operations(module: Module) -> None:  # noqa: C901, PLR0915 - one declaration after the other
    """Declare them."""

    @module.operation(**_READS)
    def calendar_named(  # noqa: PLR0913, PLR0917 - what is injected, and what is asked
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        which: Annotated[str, Field(min_length=1, max_length=300, description="Words of its title.")],
        day: Annotated[str, Field(max_length=40, description="Its day, when it was named.")] = "",
    ) -> Named:
        """Find the one entry somebody means."""
        desk = _desk(calendar, view, settings, choice)
        found = desk.named(which, day)
        return Named(
            event=found.id,
            stands=kept(found),
            mine=found.organized_by_user,
            guests=guests_of(found),
            series=found.series is not None,
            notes_hidden=notes_hidden(found),
            comes_back=desk.comes_back(found),
        )

    @module.operation(**_READS)
    def calendar_beside(  # noqa: PLR0913, PLR0917 - what is injected, and what is asked
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        start: AwareDatetime,
        end: AwareDatetime,
        but: Annotated[str, Field(max_length=1024)] = "",
    ) -> Beside:
        """Count what else takes time then."""
        others, sure = _desk(calendar, view, settings, choice).beside(start, end, but)
        return Beside(others=others, sure=sure)

    @module.operation(**_WRITES)
    def calendar_put(  # noqa: PLR0913, PLR0917 - all that stands on the card
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        crud: SessionCrud,
        session_id: Whose,
        title: Annotated[str, Field(max_length=300, description="Its title.")],
        when: When,
        expected_start: AwareDatetime,
        expected_end: AwareDatetime,
        expected_all_day: bool = False,
        place: Annotated[str, Field(max_length=300, description="Where it is.")] = "",
        notes: Annotated[str, Field(max_length=4000, description="Its notes.")] = "",
        guests: Annotated[list[str] | None, Field(max_length=50, description="Who gets an invitation by mail.")] = None,
        repeat: Annotated[str, Field(max_length=200, description="How it repeats.")] = "",
        expected_request_id: Turn = "",
    ) -> Did:
        """Put this into your calendar: guests get an invitation by mail."""
        _as_shown(when, expected_start, expected_end, all_day=expected_all_day)
        entry = Entry(
            title=title,
            start=expected_start,
            end=expected_end,
            all_day=expected_all_day,
            place=place,
            notes=notes,
            guests=tuple(guests or ()),
            repeat=repeat,
        )
        done = _desk(calendar, view, settings, choice).put(entry)
        return _keep(crud, session_id, expected_request_id, done)

    @module.operation(**_WRITES)
    def calendar_change(  # noqa: PLR0913, PLR0917 - all that stands on the card
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        crud: SessionCrud,
        session_id: Whose,
        entry: Annotated[str, Field(max_length=600, description="The entry as it is.")],
        expected_event: Id,
        expected_state: Kept,
        new_time: Annotated[str | None, Field(max_length=200, description="Its new time.")] = None,
        expected_start: AwareDatetime | None = None,
        expected_end: AwareDatetime | None = None,
        expected_all_day: bool | None = None,
        new_title: Annotated[str | None, Field(max_length=300, description="Its new title.")] = None,
        new_place: Annotated[str | None, Field(max_length=300, description="Where it is now.")] = None,
        new_notes: Annotated[str | None, Field(max_length=4000, description="Its new notes.")] = None,
        add_notes: Annotated[str | None, Field(max_length=4000, description="What is added below its notes.")] = None,
        guests: Annotated[list[str] | None, Field(max_length=50, description="All guests it has then.")] = None,
        guests_told: Annotated[int, Field(description="How many get a mail about it.")] = 0,
        whole_series: Annotated[bool, Field(description="Whether every one of the series changes.")] = False,
        expected_request_id: Turn = "",
    ) -> Did:
        """Change this entry in your calendar: guests get a mail about it.

        Raises:
            HeinzelError: If the card did not say what it does, or the entry was changed since.
        """
        if entry != line_of(Done(did="put", event=expected_event, after=expected_state), bare=True) or (
            new_notes is not None and add_notes is not None
        ):
            raise HeinzelError(_CHANGED_CARD)
        if expected_start is not None and expected_end is not None:
            _as_shown(new_time or "", expected_start, expected_end, all_day=bool(expected_all_day))
        desk = _desk(calendar, view, settings, choice)
        if guests_told < guests_of(desk.standing(expected_event)):
            raise HeinzelError(_CHANGED_CARD)
        done = desk.change(
            expected_event,
            expected_state,
            title=new_title,
            start=expected_start,
            end=expected_end,
            all_day=expected_all_day,
            place=new_place,
            notes=new_notes if add_notes is None else add_notes,
            ending=None if add_notes is None else "",
            guests=guests,
            series=whole_series,
        )
        return _keep(crud, session_id, expected_request_id, done)

    @module.operation(**_WRITES)
    def calendar_cancel(  # noqa: PLR0913, PLR0917 - all that stands on the card
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        crud: SessionCrud,
        session_id: Whose,
        entry: Annotated[str, Field(max_length=600, description="The entry.")],
        expected_event: Id,
        expected_state: Kept,
        guests_told: Annotated[int, Field(description="How many get a mail that it is off.")] = 0,
        whole_series: Annotated[bool, Field(description="Whether every one of the series goes.")] = False,
        undo: Annotated[str, Field(max_length=400, description="What Undo can do afterwards.")] = "",  # noqa: ARG001 - said on the card
        expected_request_id: Turn = "",
    ) -> Did:
        """Cancel this entry in your calendar: guests get a mail that it is off.

        Raises:
            HeinzelError: If the card did not say what it does, or the entry was changed since.
        """
        if entry != line_of(Done(did="put", event=expected_event, after=expected_state), bare=True):
            raise HeinzelError(_CHANGED_CARD)
        desk = _desk(calendar, view, settings, choice)
        if guests_told < guests_of(desk.standing(expected_event)):
            raise HeinzelError(_CHANGED_CARD)
        done = desk.cancel(expected_event, expected_state, series=whole_series)
        return _keep(crud, session_id, expected_request_id, done)

    @module.operation(**_WRITES)
    def calendar_take_back(  # noqa: PLR0913, PLR0917 - what is injected
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        crud: SessionCrud,
        session_id: Whose,
        hand_id: HandId,
    ) -> Hand:
        """Take back one thing that was done in the calendar.

        Raises:
            HeinzelError: If there is no such thing, or the entry was changed since.
        """
        journal = HandsJournal(crud)
        hand = journal.one(session_id, hand_id, "done")
        if hand.done is None:
            msg = "There is nothing to take back"
            raise HeinzelError(msg)
        _desk(calendar, view, settings, choice).undo(hand.done)
        journal.end(session_id, hand_id)
        return hand.model_copy(update={"state": "undone"})

    @module.operation(private=True, heads=_HEADS, audience="everyday")
    def hands(current: CurrentUser, crud: SessionCrud, session_id: Whose) -> Hands:
        """Show what a Heinzel did in your calendar and your files, and what of it you took back."""
        _person_only(current)
        return _shown(crud, session_id)

    @module.operation(private=True, read_only=False, heads=_HEADS, audience="everyday", agents="never")
    def hand_undo(current: CurrentUser, kernel: Kernel, crud: SessionCrud, session_id: Whose, hand_id: HandId) -> Hands:
        """Take back one thing a Heinzel did in your calendar or your files."""
        _person_only(current)
        of_a_file = HandsJournal(crud).one(session_id, hand_id, "done").file is not None
        back = "files-take-back" if of_a_file else "calendar-take-back"
        kernel.invoke(inner(kernel, back), session_id=session_id, hand_id=hand_id)
        return _shown(crud, session_id)

    @module.operation(private=True, heads=_HEADS, audience="everyday")
    def calendar_suggestions(current: CurrentUser, crud: SessionCrud) -> CalendarSuggestions:
        """Show the entries your Heinzels suggest for your calendar."""
        _person_only(current)
        return CalendarSuggestions(suggestions=_waiting(crud))

    @module.operation(private=True, read_only=False, heads=_HEADS, audience="everyday", agents="never")
    def calendar_suggestion_answer(  # noqa: PLR0913, PLR0917 - what is injected, and the answer
        current: CurrentUser,
        kernel: Kernel,
        crud: SessionCrud,
        session_id: Whose,
        hand_id: HandId,
        take: Annotated[bool, Field(description="Yes puts it into your calendar; no takes the suggestion away.")],
    ) -> CalendarSuggestions:
        """Take a suggestion into your calendar, or say no to it."""
        _person_only(current)
        journal = HandsJournal(crud)
        if take:
            kernel.invoke(inner(kernel, "calendar-take-in"), session_id=session_id, hand_id=hand_id)
        else:
            journal.end(session_id, hand_id, take=False)
        return CalendarSuggestions(suggestions=_waiting(crud))

    @module.operation(**_WRITES)
    def calendar_take_in(  # noqa: PLR0913, PLR0917 - what is injected
        calendar: Calendar,
        view: CapabilityView,
        settings: OrgSettings,
        choice: CalendarChoice,
        crud: SessionCrud,
        session_id: Whose,
        hand_id: HandId,
    ) -> Did:
        """Do what a suggestion says.

        Raises:
            HeinzelError: If it was answered already, or the calendar refuses; then it waits again.
            UnknownOutcomeError: If nobody knows whether the calendar did it; then it is not offered again.
        """
        journal = HandsJournal(crud)
        waiting = journal.one(session_id, hand_id, "waits")
        suggested = waiting.suggested
        if suggested is None:
            raise HeinzelError(NOT_THERE)
        journal.end(session_id, hand_id, take=True)  # first: two presses never make two entries
        desk, entry = _desk(calendar, view, settings, choice), suggested.entry
        try:
            if suggested.event is None or suggested.seen is None:
                done = desk.put(entry)
            else:
                event, seen = suggested.event, suggested.seen
                done = desk.change(event, seen, start=entry.start, end=entry.end, all_day=entry.all_day)
        except Exception as exc:
            if not isinstance(exc, HeinzelError) or nobody_knows(exc):
                journal.unsure(session_id, hand_id)
                raise UnknownOutcomeError(_NOBODY_KNOWS.format(title=entry.title)) from exc
            # It is not in the calendar, so it still waits.
            journal.suggest(session_id, waiting.turn, suggested, waiting.line)
            raise
        return _keep(crud, session_id, waiting.turn, done)  # Undo stands below the answer that suggested it


def _as_shown(when: str, start: AwareDatetime, end: AwareDatetime, *, all_day: bool) -> None:
    """Refuse a card whose words are not its times.

    Raises:
        HeinzelError: If they are not.
    """
    if when.partition(" (")[0] != when_said(start, end, all_day=all_day):
        raise HeinzelError(_CHANGED_CARD)


def _shown(crud: SessionCrud, session: str) -> Hands:
    there = HandsJournal(crud).of(session)[:100]
    found = [
        HandShown(
            hand_id=each.hand_id,
            turn=each.turn,
            at=each.at,
            line=each.line if each.file is None else file_line(each.file, link=False),
            url="" if each.file is None or each.file.did == "trash" else each.file.after.url,
            said=each.said,
            state=each.state,
            undo=each.undo,
        )
        for each in there
    ]
    return Hands(session_id=session, hands=found)


def _waiting(crud: SessionCrud) -> list[CalendarSuggestion]:
    from heinzel.modules.heinzel._job_journal import JobJournal  # noqa: PLC0415 - only this list needs the others
    from heinzel.modules.heinzel._other_heinzels import Others  # noqa: PLC0415

    found = list[CalendarSuggestion]()
    for one in Others(JobJournal(crud), "").living():
        for hand in HandsJournal(crud).of(one.session):
            if hand.state not in {"waits", "unsure"} or hand.suggested is None:
                continue
            entry = hand.suggested.entry
            found.append(
                CalendarSuggestion(
                    session_id=one.session,
                    hand_id=hand.hand_id,
                    by=one.name,
                    title=entry.title,
                    start=entry.start,
                    end=entry.end,
                    all_day=entry.all_day,
                    place=entry.place,
                    notes=entry.notes,
                    moves=hand.suggested.event,
                    why=hand.suggested.why,
                    guests_told=hand.suggested.guests_told,
                    unsure=hand.state == "unsure",
                )
            )
    return sorted(found, key=lambda each: each.start)


__all__ = ["Beside", "Did", "Named", "inner", "register_calendar_operations"]
