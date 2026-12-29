"""What is in all your calendars, short enough to be read whole: all of today and the next days.

The week (`_agenda.read_week`) is made for the calendar in the app: it begins on Monday and carries every guest and
every note, so an agent that is handed it on a Friday gets its first days only, for one answer may be so long and no
longer. This answer is short for each entry, and says first what could not be read and how much is left out.

It begins at midnight and not now: read from now on, a full day looks empty in the evening, and "no appointments today"
is false. So it says of each entry whether it is over, and in words what was read and how today stands.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.org._models", "heinzel.modules.org._selection"]

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Final, Literal, cast

from pydantic import AwareDatetime, Field, PrivateAttr

from heinzel import Calendar, Event, HeinzelError, Module, NotSupportedError, Window, clean_text
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import (
    CALENDAR,
    SINGLE_SOURCE,
    Bindings,
    CalendarWeekEvent,
    Chosen,
    effective_selection,
    local_now,
    week_sources,
)
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._selection import CalendarChoice
from heinzel.spec._looked_at import known_as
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

    state: Literal["over", "now", "coming"] = Field(
        default="coming", description="Whether it is over, on now, or still to come."
    )
    start: AwareDatetime = Field(description="When it starts, in your time zone.")
    end: AwareDatetime = Field(description="When it ends; the next midnight for one that lasts all day.")
    day: str = Field(default="", description="The day it starts, in words: Monday, 07 December.")
    all_day: bool = Field(default=False, description="Whether it lasts all day.")
    title: str = Field(description="Its title.")
    calendar: str = Field(default="", description="The calendar it stands in; empty when there is only one.")
    where: str = Field(default="", description="Its place.")
    people: list[str] = Field(default_factory=list[str], description="Who is invited, by name; a few at most.")
    answer: str = Field(default="", description="Your answer to the invitation, or `pending`; empty for none.")
    kind: str = Field(default="default", description="What it is, such as a focus time, a birthday or a task.")
    notes: str = Field(default="", description="The beginning of its notes.")
    _id_there: str = PrivateAttr(default="")


class Coming(BaseModel):
    """The entries of all calendars you have switched on, in the order they begin."""

    now: AwareDatetime = Field(description="When they were read, in your time zone.")
    since: AwareDatetime = Field(description="The midnight today began with; what ended before is not in the list.")
    until: AwareDatetime = Field(description="The end of the last day.")
    covers: str = Field(default="", description="In words, from when to when and in which calendars it was read.")
    today: str = Field(default="", description="In words, how today stands: what is over, on now and still to come.")
    problem: str | None = Field(default=None, description="Why nothing was read; none when it was.")
    warnings: list[str] = Field(
        default_factory=list[str], description="Calendars that could not be read, while others were."
    )
    sources_note: str | None = Field(
        default=None, description="Why only the main calendar was read; none when all of them were."
    )
    calendars: list[str] = Field(default_factory=list[str], description="The calendars that were asked.")
    switched_off: int = Field(default=0, description="How many calendars you have switched off; they were not asked.")
    left_out: int = Field(default=0, description="How many entries that are not over had no room in this answer.")
    over_left_out: int = Field(default=0, description="How many that are over had no room; they give way first.")
    entries: list[ComingEntry] = Field(
        default_factory=list[ComingEntry], description="The entries, in the order they begin."
    )


def read_coming(calendar: Calendar, bindings: Bindings, now: datetime, days: int, choice: Chosen) -> Coming:
    """Read every calendar that is on, all of today to the end of the last day; it never fails, but says why."""
    since = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
    until = since + timedelta(days=max(days, LEAST))
    nothing = Coming(now=now, since=since, until=until)
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        why = f"No calendar can be read. {bindings.fix(CALENDAR.capability)}"
        return nothing.model_copy(update={"problem": why})
    used = effective_selection(adapter, None, choice)
    try:
        events, sources, warnings = week_sources(calendar, Window(since=since, until=until), adapter, used)
    except HeinzelError as exc:
        return nothing.model_copy(update={"problem": str(exc)})
    except Exception as exc:  # noqa: BLE001 - a broken connector is a sentence in the answer, as in the agenda
        return nothing.model_copy(update={"problem": f"Reading your calendar failed: {type(exc).__name__}"})
    asked = [each for each in sources or [] if each.id not in used.excluded]
    read = ["your main calendar only"] if sources is None else _that_were_read(asked, warnings)
    lines = _lines(events, asked, nothing)
    entries, left_out, over_left_out = _that_fit(lines)
    return Coming(
        now=now,
        since=since,
        until=until,
        covers=_covers(nothing, read) if read else "No calendar was read.",
        today=_today(lines, since, whole=not warnings) if read else "",
        warnings=warnings,
        problem="None of your calendars could be read." if asked and len(warnings) == len(asked) else None,
        sources_note=None if sources is not None else SINGLE_SOURCE,
        calendars=[_line(each.title) for each in asked],
        switched_off=len(sources or []) - len(asked),
        left_out=left_out,
        over_left_out=over_left_out,
        entries=entries,
    )


def _that_were_read(asked: "list[CalendarSource]", warnings: list[str]) -> list[str]:
    """The names of the calendars no warning is about; each warning begins with the name of its calendar."""
    return [
        _line(each.title)
        for each in asked
        if not any(warning.startswith(f"{clean_text(each.title)}: ") for warning in warnings)
    ]


def _covers(span: Coming, read: list[str]) -> str:
    """What was read, in words an agent can hold to: a time that is not in it is not known to be empty."""
    names = ", ".join([*read[:_WITH], *([f"and {len(read) - _WITH} more"] if len(read) > _WITH else [])])
    return (
        f"{span.since:%A, %d %B}, 00:00 to {span.until - timedelta(minutes=1):%A, %d %B}, 24:00, in {names}. "
        f"It is now {span.now:%A, %H:%M}. What is at any other time, or in another calendar, is not known."
    )


def _today(lines: list[ComingEntry], since: datetime, *, whole: bool) -> str:
    """How today stands: "nothing today" and "nothing more today" are not the same."""
    states = [each.state for each in lines if each.start < since + timedelta(days=1)]
    over, on, ahead = (states.count(state) for state in ("over", "now", "coming"))
    if on or ahead:
        counted = [(over, "over"), (on, "on now"), (ahead, "still to come")]
        said = [f"{count} {'is' if count == 1 else 'are'} {what}" for count, what in counted if count]
        text = f"Today: {', '.join([*said, *([] if ahead else ['nothing more is to come'])])}."
    elif over:
        text = f"Nothing more today; {over} {'entry of today is' if over == 1 else 'entries of today are'} over."
    else:
        text = "Nothing today."
    return text if whole else f"{text} But not every calendar could be read."


def _lines(events: list[CalendarWeekEvent], asked: "list[CalendarSource]", span: Coming) -> list[ComingEntry]:
    titles = {each.id: _line(each.title) for each in asked} if len(asked) > 1 else {}
    now = span.now
    shown = [
        each
        for each in events
        if each.status != "cancelled"
        and each.start < span.until
        and (each.end > span.since or each.start >= span.since)
    ]
    shown.sort(key=lambda each: (each.start.astimezone(UTC), each.id))
    lines = [
        ComingEntry(
            state="over" if each.end <= now else "now" if each.start <= now else "coming",
            start=each.start.astimezone(now.tzinfo),
            end=each.end.astimezone(now.tzinfo),
            day=f"{each.start.astimezone(now.tzinfo):%A, %d %B}",
            all_day=each.all_day,
            title=_line(each.title) or "(no title)",
            calendar=titles.get(each.calendar_id or "", ""),
            where=_line(each.location or ""),
            people=_people(each),
            answer=each.response or "",
            kind=each.kind,
            notes=_line(each.description or "", _NOTES),
        )
        for each in shown
    ]
    for line, each in zip(lines, shown, strict=True):
        known_as(line, each.id)
    return lines


def _people(event: Event) -> list[str]:
    names = [_line(each.name, 60) for each in event.attendees if each.name]
    more = len(event.attendees) - len(names[:_WITH])
    return [*names[:_WITH], *([f"and {more} more"] if more and names else [])]


def _line(text: str, room: int = _LINE) -> str:
    text = " ".join(clean_text(text).split())
    return text if len(text) <= room else f"{text[: room - 1].rstrip()}…"


def _that_fit(entries: list[ComingEntry]) -> tuple[list[ComingEntry], int, int]:
    """The entries that have room, in their order, and of how many there is none: of those ahead, and of those over.

    What is over gives way first, then what the person has not answered: anybody can send invitations, and a flood of
    them must not push out what is agreed.
    """
    size, kept = 0, set[int]()
    for index in sorted(
        range(len(entries)), key=lambda at: (entries[at].state == "over", entries[at].answer == "pending", at)
    ):
        size += len(entries[index].model_dump_json())
        if size > ROOM:
            break
        kept.add(index)
    out = [each.state for index, each in enumerate(entries) if index not in kept]
    over = out.count("over")
    return [each for index, each in enumerate(entries) if index in kept], len(out) - over, over


def render_coming(coming: Coming) -> "RenderableType":
    """A line for each entry under its day, after what could not be read."""
    from rich.text import Text  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    said = [each for each in (coming.problem, *coming.warnings, coming.sources_note) if each]
    day = ""
    for each in coming.entries:
        if (its_day := f"{max(each.start, coming.since):%A, %d %B}") != day:
            said += ["", day := its_day]
        when = "all day" if each.all_day else f"{each.start:%H:%M} to {each.end:%H:%M}"
        over = "over" if each.state == "over" else ""
        said.append("  " + ", ".join(filter(None, [when, each.title, each.where, each.calendar, over])))
    if coming.left_out:
        said.append(f"  And {coming.left_out} more.")
    if coming.over_left_out:
        said.append(f"  And {coming.over_left_out} more that are over.")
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
    sources_note: str | None = Field(
        default=None,
        description="That only the main calendar is read, because the connector can't list them, and that an update "
        "may help; none when it lists them.",
    )
    problem: str | None = Field(default=None, description="Why their names are not known; none when they are.")


def read_calendars(calendar: Calendar, bindings: Bindings, choice: Chosen) -> Calendars:
    """The names of the calendars and which of them are switched on; it never fails, but says why."""
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        return Calendars(problem=f"No calendar can be read. {bindings.fix(CALENDAR.capability)}")
    try:
        source_reader = cast("CalendarSources", calendar)
        sources = source_reader.calendars() if callable(getattr(source_reader, "calendars", None)) else None
    except NotSupportedError:
        sources = None
    except HeinzelError as exc:
        return Calendars(provider=adapter, problem=str(exc))
    except Exception as exc:  # noqa: BLE001 - a broken connector is a sentence in the answer, as in the agenda
        return Calendars(provider=adapter, problem=f"Reading your calendars failed: {type(exc).__name__}")
    if sources is None:
        return Calendars(provider=adapter, sources_note=SINGLE_SOURCE)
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

    said = [*filter(None, (result.problem, result.sources_note)), *(f"  {name}" for name in result.read)]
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
        """Show all of today and the next days in your calendars; never call a time empty that was not read."""
        return read_coming(calendar, view, local_now(settings.timezone), days, choice)

    # A yes to "reads your calendar" is a yes to these: the card names them before the press (ADR 0194).
    @module.operation(
        render=render_calendars, private=True, heads={"cli", "web"}, requires=["calendar:read"], optional=True
    )
    def calendars(calendar: Calendar, view: CapabilityView, choice: CalendarChoice) -> Calendars:
        """List the calendars hz reads for you, by name, and the ones you have switched off."""
        return read_calendars(calendar, view, choice)
