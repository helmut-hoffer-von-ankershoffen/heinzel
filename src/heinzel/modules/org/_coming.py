"""What is coming up in all your calendars, short enough to be read whole: today and the next days.

The week (`_agenda.read_week`) is made for the calendar in the app: it begins on Monday and carries every guest and
every note, so an agent that is handed it on a Friday gets its first days only, for one answer may be so long and no
longer. This answer begins now, is short for each entry, and says first what could not be read and how much is left out.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.org._models", "heinzel.modules.org._selection"]

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Final, cast

from pydantic import AwareDatetime, Field

from heinzel import Calendar, Event, HeinzelError, Module, NotSupportedError, Window, clean_text
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import (
    CALENDAR,
    Bindings,
    CalendarWeekEvent,
    Chosen,
    effective_selection,
    local_now,
    single_source_note,
    week_sources,
)
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._selection import CalendarChoice
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from rich.console import RenderableType

    from heinzel import CalendarSource
    from heinzel.kernel import CalendarSources

Days = Annotated[int, Field(ge=1, le=14, description="How many days, today included; at least two are read.")]
LEAST: Final = 2
"""Today alone says nothing in the evening, and an agent that asked for one day told of tomorrow as if it knew it."""
ROOM: Final = 16_000
"""Characters of entries in one answer; an agent is handed 20,000 of the whole."""
_LINE: Final = 160
_NOTES: Final = 200
_WITH: Final = 6


class ComingEntry(BaseModel):
    """One entry of a calendar."""

    start: AwareDatetime = Field(description="When it starts, in your time zone.")
    end: AwareDatetime = Field(description="When it ends; the next midnight for one that lasts all day.")
    all_day: bool = Field(default=False, description="Whether it lasts all day.")
    title: str = Field(description="Its title.")
    calendar: str = Field(default="", description="The calendar it stands in; empty when there is only one.")
    where: str = Field(default="", description="Its place.")
    people: list[str] = Field(default_factory=list[str], description="Who is invited, by name; a few at most.")
    answer: str = Field(default="", description="Your answer to the invitation, or `pending`; empty for none.")
    kind: str = Field(default="default", description="What it is, such as a focus time, a birthday or a task.")
    notes: str = Field(default="", description="The beginning of its notes.")


class Coming(BaseModel):
    """The entries of all calendars you have switched on, soonest first."""

    now: AwareDatetime = Field(description="When they were read, in your time zone.")
    until: AwareDatetime = Field(description="The end of the last day.")
    covers: str = Field(default="", description="The days that were read; nothing here says what is on another day.")
    problem: str | None = Field(default=None, description="Why nothing was read; none when it was.")
    warnings: list[str] = Field(
        default_factory=list[str], description="Calendars that could not be read, while others were."
    )
    sources_note: str | None = Field(
        default=None, description="Why only the main calendar was read; none when all of them were."
    )
    calendars: list[str] = Field(default_factory=list[str], description="The calendars that were asked.")
    switched_off: int = Field(default=0, description="How many calendars you have switched off; they were not asked.")
    left_out: int = Field(default=0, description="How many of the latest entries had no room in this answer.")
    entries: list[ComingEntry] = Field(default_factory=list[ComingEntry], description="The entries, soonest first.")


def read_coming(calendar: Calendar, bindings: Bindings, now: datetime, days: int, choice: Chosen) -> Coming:
    """Read every calendar that is switched on, from now to the end of the last day; it never fails, but says why."""
    until = datetime.combine(now.date() + timedelta(days=max(days, LEAST)), time(), tzinfo=now.tzinfo)
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        return Coming(now=now, until=until, problem=f"No calendar can be read. {bindings.fix(CALENDAR.capability)}")
    used = effective_selection(adapter, None, choice)
    try:
        events, sources, warnings = week_sources(calendar, Window(since=now, until=until), adapter, used)
    except HeinzelError as exc:
        return Coming(now=now, until=until, problem=str(exc))
    except Exception as exc:  # noqa: BLE001 - a broken connector is a sentence in the answer, as in the agenda
        return Coming(now=now, until=until, problem=f"Reading your calendar failed: {type(exc).__name__}")
    asked = [each for each in sources or [] if each.id not in used.excluded]
    entries, left_out = _that_fit(_lines(events, asked, now, until))
    return Coming(
        now=now,
        until=until,
        covers=f"{now:%A, %d %B} to {until - timedelta(minutes=1):%A, %d %B}",
        warnings=warnings,
        problem="None of your calendars could be read." if asked and len(warnings) == len(asked) else None,
        sources_note=None if sources is not None else single_source_note(adapter),
        calendars=[_line(each.title) for each in asked],
        switched_off=len(sources or []) - len(asked),
        left_out=left_out,
        entries=entries,
    )


def _lines(
    events: list[CalendarWeekEvent], asked: "list[CalendarSource]", now: datetime, until: datetime
) -> list[ComingEntry]:
    titles = {each.id: _line(each.title) for each in asked} if len(asked) > 1 else {}
    shown = [each for each in events if each.status != "cancelled" and each.end > now and each.start < until]
    return [
        ComingEntry(
            start=each.start.astimezone(now.tzinfo),
            end=each.end.astimezone(now.tzinfo),
            all_day=each.all_day,
            title=_line(each.title) or "(no title)",
            calendar=titles.get(each.calendar_id or "", ""),
            where=_line(each.location or ""),
            people=_people(each),
            answer=each.response or "",
            kind=each.kind,
            notes=_line(each.description or "", _NOTES),
        )
        for each in sorted(shown, key=lambda each: (each.start.astimezone(UTC), each.id))
    ]


def _people(event: Event) -> list[str]:
    names = [_line(each.name, 60) for each in event.attendees if each.name]
    more = len(event.attendees) - len(names[:_WITH])
    return [*names[:_WITH], *([f"and {more} more"] if more and names else [])]


def _line(text: str, room: int = _LINE) -> str:
    text = " ".join(clean_text(text).split())
    return text if len(text) <= room else f"{text[: room - 1].rstrip()}…"


def _that_fit(entries: list[ComingEntry]) -> tuple[list[ComingEntry], int]:
    """The entries that have room, soonest first, and how many have none.

    What the person has not answered gives way first: anybody can send invitations, and a flood of them must not push
    out what is agreed.
    """
    size, kept = 0, set[int]()
    for index in sorted(range(len(entries)), key=lambda at: (entries[at].answer == "pending", at)):
        size += len(entries[index].model_dump_json())
        if size > ROOM:
            break
        kept.add(index)
    return [each for index, each in enumerate(entries) if index in kept], len(entries) - len(kept)


def render_coming(coming: Coming) -> "RenderableType":
    """A line for each entry under its day, after what could not be read."""
    from rich.text import Text  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    said = [each for each in (coming.problem, *coming.warnings, coming.sources_note) if each]
    day = ""
    for each in coming.entries:
        if (its_day := f"{max(each.start, coming.now):%A, %d %B}") != day:
            said += ["", day := its_day]
        when = "all day" if each.all_day else f"{each.start:%H:%M} to {each.end:%H:%M}"
        said.append("  " + ", ".join(filter(None, [when, each.title, each.where, each.calendar])))
    if coming.left_out:
        said.append(f"  And {coming.left_out} more.")
    if not coming.entries and coming.problem is None:
        said.append(f"Nothing until {coming.until - timedelta(minutes=1):%A, %d %B}.")
    return Text("\n".join(said).strip("\n"))


class Calendars(BaseModel):
    """The calendars hz reads for you, by name."""

    provider: str | None = Field(default=None, description="The connector they come from; null when there is none.")
    read: list[str] = Field(default_factory=list[str], description="The calendars that are read.")
    switched_off: list[str] = Field(
        default_factory=list[str], description="The calendars you have switched off; they are not read."
    )
    problem: str | None = Field(default=None, description="Why their names are not known; none when they are.")


def read_calendars(calendar: Calendar, bindings: Bindings, choice: Chosen) -> Calendars:
    """The names of the calendars and which of them are switched on; it never fails, but says why."""
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        return Calendars(problem=f"No calendar can be read. {bindings.fix(CALENDAR.capability)}")
    try:
        sources = cast("CalendarSources", calendar).calendars()
    except NotSupportedError:
        return Calendars(provider=adapter, problem=single_source_note(adapter))
    except HeinzelError as exc:
        return Calendars(provider=adapter, problem=str(exc))
    except Exception as exc:  # noqa: BLE001 - a broken connector is a sentence in the answer, as in the agenda
        return Calendars(provider=adapter, problem=f"Reading your calendars failed: {type(exc).__name__}")
    off = set(effective_selection(adapter, None, choice).excluded)
    named = sorted(sources, key=lambda each: not each.primary)
    return Calendars(
        provider=adapter,
        read=[_line(each.title) for each in named if each.id not in off],
        switched_off=[_line(each.title) for each in named if each.id in off],
    )


def render_calendars(result: Calendars) -> "RenderableType":
    """The names, one to a line."""
    from rich.text import Text  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    said = [*([result.problem] if result.problem else []), *(f"  {name}" for name in result.read)]
    if result.switched_off:
        said += ["Switched off:", *(f"  {name}" for name in result.switched_off)]
    return Text("\n".join(said) or "This connector has no calendar.")


def register(module: Module) -> None:
    """Give the org module its operation; private like the agenda, and it carries no word out of hz."""

    @module.operation(
        render=render_coming,
        heads={"cli", "mcp", "web"},
        requires=["calendar:read"],
        optional=True,
        data="calendar",
        contained=True,
    )
    def coming(
        calendar: Calendar, view: CapabilityView, settings: OrgSettings, choice: CalendarChoice, days: Days = 2
    ) -> Coming:
        """Show what is coming up in all your calendars, today and the next days, and what could not be read."""
        return read_coming(calendar, view, local_now(settings.timezone), days, choice)

    # A yes to "reads your calendar" is a yes to these: the card names them before the press (ADR 0194).
    @module.operation(
        render=render_calendars, private=True, heads={"cli", "web"}, requires=["calendar:read"], optional=True
    )
    def calendars(calendar: Calendar, view: CapabilityView, choice: CalendarChoice) -> Calendars:
        """List the calendars hz reads for you, by name, and the ones you have switched off."""
        return read_calendars(calendar, view, choice)
