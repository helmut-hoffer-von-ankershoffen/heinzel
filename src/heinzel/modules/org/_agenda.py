"""What `hz org agenda` reads: the meeting you are in now and your next one, from the bound `calendar`.

It never fails for a missing or broken calendar: the web app's footer shows it all the time, so an unbound calendar
or an adapter error (an expired sign-in) comes back as `problem`, with the command that fixes it in `fix`.
"""

__lazy_modules__ = [
    "heinzel.modules.org._calendar_merge",
    "heinzel.modules.org._calendar_round",
    "heinzel.modules.org._discovery",
]

import contextlib
import contextvars
import threading
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Annotated, Literal, Protocol, Self, cast
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, ConfigDict, Field, PrivateAttr, ValidationError

from heinzel import (
    Calendar,
    CalendarSource,
    CalendarWeb,
    DetailLine,
    Event,
    HeinzelError,
    LiveTime,
    LiveUntil,
    NotSupportedError,
    OpenUrl,
    RunCommand,
    StatusItem,
    Window,
)
from heinzel.kernel import (
    CAPABILITIES,
    CalendarSources,
    CapabilityView,
    Requirement,
    clean_text,
    declared_unsupported,
    link_problem,
)
from heinzel.modules.org._calendar_merge import Copy, merge_copies
from heinzel.modules.org._calendar_round import CalendarRound
from heinzel.modules.org._discovery import local_timezone
from heinzel.services.core._attention import unsettled
from heinzel.services.core._meeting_events import is_meeting, titled
from heinzel.services.core._meeting_place import meeting_place, near_places
from heinzel.services.core._reminder_look import Around
from heinzel.spec._model import BaseModel

CALENDAR = Requirement.parse("calendar:read")
CALENDAR_WRITE = Requirement.parse("calendar:write")
SET_LOCATION = "set_working_location"
LOOKAHEAD_DAYS = 2
READERS = 4
"""Calendars read at the same time in this process: several answers may read side by side, and each read may start a
tool of its own."""
READ_WAIT = 5.0
"""Seconds a read waits for its turn, then it runs anyway: a calendar that hangs must never stop the others."""
_READING = threading.BoundedSemaphore(READERS)
MAX_CALENDARS = 100
"""The window ends at midnight this many days after today: the rest of today and all of tomorrow."""


class Bindings(Protocol):
    """What the agenda needs to know about bindings; `heinzel.kernel.CapabilityView` is one."""

    def serves(self, requirement: Requirement) -> tuple[str | None, str | None]:
        """The adapter that would serve `requirement` and why it can't, if it can't."""
        ...

    def bound(self, capability: str) -> str | None:
        """The adapter bound to `capability`, or None."""
        ...

    def command(self, capability: str) -> str:
        """The command line that serves `capability`."""
        ...

    def fix(self, capability: str) -> str:
        """What to do so that `capability` is served, ending with the command line that does it."""
        ...


class Chosen(Protocol):
    """Which calendars are switched off; `heinzel.modules.org._selection.CalendarChoice` keeps it on the server."""

    def excluded(self, adapter: str) -> list[str]:
        """The ids of `adapter`'s calendars that are switched off."""
        ...


class Agenda(BaseModel):
    """The meeting you are in now and your next one, or why they can't be read."""

    now: AwareDatetime = Field(description="When the agenda was read, in your time zone.")
    timezone: str | None = Field(default=None, description="Your IANA time zone when known.")
    current: Event | None = Field(
        default=None,
        description="The event in progress now, not all-day and not cancelled; the one that started last if several "
        "overlap; none if you are free.",
    )
    next: Event | None = Field(
        default=None,
        description="The first meeting starting after now that you accepted or hold yourself, until the end of "
        "tomorrow; none if there is none. One you have not settled is `asked`.",
    )
    asked: Event | None = Field(
        default=None,
        description="A meeting you have not answered or said maybe to (its `response`) that starts no later than "
        "`next`; none if there is none.",
    )
    unanswered: int = Field(
        default=0, description="How many invitations until the end of tomorrow you have not answered."
    )
    current_where: str | None = Field(
        default=None,
        description="Where `current` is as one short line, as the Mac's countdown shows it: the room nearest you, "
        '"+N" for other rooms, or the video service when it has no room; none when neither is known.',
    )
    next_where: str | None = Field(
        default=None, description="Where `next` is as one short line, as `current_where` says it; none when unknown."
    )
    calendar: str | None = Field(
        default=None,
        description="The adapter bound to `calendar`, e.g. google, also when that binding can't be used; none when no "
        "calendar is connected.",
    )
    problem: str | None = Field(
        default=None,
        description="Why there is no agenda: no calendar is connected, its binding can't be used, or reading it "
        "failed (e.g. an expired sign-in); none when it was read.",
    )
    fix: str | None = Field(
        default=None,
        description="The command that connects a calendar when none is; none otherwise (`problem` says what to do).",
    )
    warnings: list[str] = Field(
        default_factory=list[str], description="Selected calendars that could not be read, while others were."
    )
    writable: bool | None = Field(
        default=None,
        description="Whether the bound calendar adapter declares write: true when it does, false when it is "
        "read-only; none when no usable calendar is bound. Says nothing about the granted sign-in scope.",
    )
    web_label: str | None = Field(
        default=None, description='The calendar\'s name for "Open in ...", e.g. Google Calendar; none without one.'
    )
    web_today: str | None = Field(
        default=None, description="The https address of today's day view in the calendar's web app; none without one."
    )
    _around: Around | None = PrivateAttr(default=None)

    @property
    def around(self) -> Around | None:
        """What is known of the calendars, where the read went by it; for the reminders and the cards, never served."""
        return self._around

    def beside(self, around: Around | None) -> Self:
        """This agenda, with what `read_agenda` was told is known."""
        self._around = around
        return self


class CalendarWeekEvent(Event):
    """An occurrence in the weekly view, labeled with its source when available."""

    calendar_id: str | None = Field(default=None, description="Source calendar id, when reading several calendars.")
    where: str | None = Field(
        default=None,
        description="Where it is as one short line, as the countdown shows it; `location` stays the full text.",
    )
    choice: Literal["aside", "open"] | None = Field(
        default=None,
        description="`aside`: you do not go to it, because you chose another meeting at that time; `open`: another "
        "one you accepted starts with it and you have not chosen.",
    )


class CalendarSelection(BaseModel):
    """Excluded calendar ids are meaningful only for the adapter that supplied them."""

    model_config = ConfigDict(extra="forbid")
    adapter: str = ""
    excluded: list[Annotated[str, Field(max_length=1024)]] = Field(default_factory=list, max_length=MAX_CALENDARS)


CalendarOffset = Annotated[int, Field(ge=-52, le=52, description="Weeks before or after this week.")]
CALENDAR_QUERY_LIMIT = 32_768


class CalendarWeekSelection(CalendarSelection):
    """Browser calendar exclusions for one week."""

    # Use the adapter slug grammar of Module.provides. An empty name still means no adapter selected.
    adapter: str = Field(default="", pattern=r"^(?:[a-z][a-z0-9-]*)?$", max_length=CALENDAR_QUERY_LIMIT)
    offset: CalendarOffset = 0


def effective_selection(adapter: str, explicit: CalendarSelection | None, choice: Chosen | None) -> CalendarSelection:
    """What a request names, else what is chosen on the server, else all calendars."""
    if explicit is not None and explicit.adapter:
        return explicit
    return CalendarSelection(adapter=adapter, excluded=choice.excluded(adapter) if choice is not None else [])


def read_selected(
    calendar: Calendar, window: Window, adapter: str, selection: CalendarSelection
) -> tuple[list[Event], list[str], bool]:
    """Plain events of every selected calendar, the warnings of those that failed, and whether any was selected."""
    events, sources, warnings = week_sources(calendar, window, adapter, selection)
    ignored: set[str] = set(selection.excluded) if adapter == selection.adapter else set()
    chosen = sources is None or any(source.id not in ignored for source in sources)
    return [Event.model_validate(e.model_dump(exclude={"calendar_id"})) for e in events], warnings, chosen


@contextlib.contextmanager
def reading() -> Generator[None]:
    """One of the `READERS` turns to read a calendar, or none after `READ_WAIT`.

    Yields:
        Nothing; the turn is given back when the read ends.
    """
    turn = _READING.acquire(timeout=READ_WAIT)
    try:
        yield
    finally:
        if turn:
            _READING.release()


def _read_calendar(reader: CalendarSources, source: CalendarSource, window: Window) -> tuple[list[Copy], str | None]:
    """The events of one calendar and why it could not be read; what a read gave before it failed still counts."""
    held: list[Copy] = []
    # In a round of several answers only the one that reads takes a turn, not those that wait for what it finds.
    shared = isinstance(reader, CalendarRound)
    try:
        with contextlib.nullcontext() if shared else reading():
            held.extend(
                (source.id, source.primary, _on_local_days(event, window.since.tzinfo))
                for event in reader.events_for(source.id, window)
            )
    except HeinzelError as exc:
        return held, f"{clean_text(source.title)}: {exc}"
    except Exception as exc:  # noqa: BLE001 - keep other calendars visible when one adapter read fails
        return held, f"{clean_text(source.title)}: {type(exc).__name__}"
    return held, None


def _side_by_side[T](read: Callable[[CalendarSource], T], sources: list[CalendarSource]) -> list[T]:
    """What `read` gives for each source, in their order, a few at a time.

    Each calendar is a network call of its own; one after the other, the footer's meeting waited for their sum.
    """
    if len(sources) < 2:  # noqa: PLR2004 - nothing to run beside it
        return [read(source) for source in sources]
    with ThreadPoolExecutor(max_workers=min(len(sources), READERS), thread_name_prefix="hz-calendar-read") as pool:
        # Each in a copy of the caller's context, as `_meetings_cache.read_all` runs its reads.
        started = [pool.submit(contextvars.copy_context().run, read, source) for source in sources]
        return [one.result() for one in started]


type SourceRead = tuple[CalendarSource, list[Copy], str | None]
"""One calendar, what it gave, and why it could not be read."""


def _all_read(read: list[SourceRead]) -> list[Copy]:
    return [copy for _, held, _ in read for copy in held]


def week_sources(
    calendar: Calendar,
    window: Window,
    adapter: str,
    selection: CalendarSelection,
    steady: Callable[[list[SourceRead]], list[Copy]] = _all_read,
) -> tuple[list[CalendarWeekEvent], list[CalendarSource] | None, list[str]]:
    source_reader = cast("CalendarSources", calendar)
    try:
        sources = source_reader.calendars() if callable(getattr(source_reader, "calendars", None)) else None
    except NotSupportedError as exc:
        if exc.capability != "calendar" or exc.method != "calendars":
            raise
        sources = None
    if sources is None:
        found = (_on_local_days(event, window.since.tzinfo) for event in calendar.events(window))
        return _labeled(merge_copies((None, True, event) for event in found)), None, []
    if len(sources) > MAX_CALENDARS or len({source.id for source in sources}) != len(sources):
        msg = "The calendar connector returned too many or duplicate calendars."
        raise HeinzelError(msg)
    ignored: set[str] = set(selection.excluded) if adapter == selection.adapter else set()
    selected = [source for source in sources if source.id not in ignored]
    read = _side_by_side(lambda source: _read_calendar(source_reader, source, window), selected)
    copies = steady([(source, held, warning) for source, (held, warning) in zip(selected, read, strict=True)])
    warnings = [warning for _, warning in read if warning is not None]
    # The one merge point of every surface: an entry several calendars hold is shown once (`_calendar_merge`).
    own = any(source.primary for source in sources)
    return _labeled(merge_copies(copies, own=own)), sources, warnings


def _own_day(moment: datetime, zone: tzinfo | None) -> date:
    """The date an all-day start or end stands for.

    Its own date when it is midnight in the zone it carries (the contract), else the date of the nearest midnight in
    `zone` (a connector that sends the local midnight as a UTC instant).
    """
    if moment.timetz().replace(tzinfo=None) == time():
        return moment.date()
    local = moment.astimezone(zone) + timedelta(hours=12)
    return local.date()


def _on_local_days(event: Event, zone: tzinfo | None) -> Event:
    """An all-day event as midnights of its own dates in your zone: it covers [start date, end date), end exclusive.

    The calendar stamps its dates as midnight in the calendar's zone, or in UTC when it names none; read as instants in
    another zone they spill into the day after (west of you) or before (east of you), so yesterday's all-day event
    showed again under Today. Moved onto your midnights, every surface that compares instants sees the right days.
    """
    if not event.all_day:
        return event
    first, last = _own_day(event.start, zone), _own_day(event.end, zone)
    last = max(last, first + timedelta(days=1))
    return event.model_copy(
        update={
            "start": datetime.combine(first, time(), tzinfo=zone),
            "end": datetime.combine(last, time(), tzinfo=zone),
        }
    )


def _labeled(merged: list[tuple[str | None, Event]]) -> list[CalendarWeekEvent]:
    return [
        CalendarWeekEvent.model_validate(
            event.model_dump()
            | {"ical_uid": event.ical_uid, "original_start": event.original_start}  # never dumped, so never served
            | ({} if source is None else {"calendar_id": source})
        )
        for source, event in merged
    ]


class CalendarWeek(BaseModel):
    """A bounded week of calendar events or an explanation why it could not be read."""

    timezone: str | None = Field(default=None, description="IANA profile time zone when known.")
    since: AwareDatetime = Field(description="The beginning of the week in your time zone.")
    until: AwareDatetime = Field(description="The exclusive end of the week in your time zone.")
    events: list[CalendarWeekEvent] = Field(
        default_factory=list[CalendarWeekEvent], description="Non-cancelled events overlapping the week."
    )
    calendars: list[CalendarSource] | None = Field(
        default=None, description="Readable calendars, or none for a single-calendar adapter."
    )
    adapter: str | None = Field(default=None, description="The bound adapter whose calendar ids these are.")
    excluded: list[str] = Field(
        default_factory=list[str], description="Ids of the calendars switched off for this adapter; the rest are read."
    )
    warnings: list[str] = Field(default_factory=list[str], description="Selected calendars that could not be read.")
    sources_note: str | None = Field(
        default=None,
        description="Why there are no calendars to choose from: the bound adapter can't list them, so only its main "
        "calendar is read, and the command that may bring a version that can; none when it lists them.",
    )
    problem: str | None = Field(default=None, description="Why the calendar could not be read, if unavailable.")
    fix: str | None = Field(default=None, description="A command to connect a calendar, if available.")
    web: CalendarWeb | None = Field(
        default=None,
        description="Where the calendar's own web app shows this week and each of its days; none when the adapter "
        "has no web app or doesn't say.",
    )
    working_location_editable: bool = Field(
        default=False,
        description="Whether the working location of a day can be set here: the bound adapter defines "
        "`set_working_location` and may write the calendar, and the account can have one. Says nothing about the "
        "granted sign-in scope.",
    )
    has_working_locations: bool = Field(
        default=True, description="False when the adapter knows that this account can't have working locations."
    )
    answerable: bool = Field(default=False, description="Whether an invitation can be answered from here.")


def location_editable(view: CapabilityView, adapter: str | None) -> bool:
    """Whether `adapter`, bound to `calendar` with write, supports `set_working_location`; builds no adapter."""
    if adapter is None or view.serves(CALENDAR_WRITE) != (adapter, None):
        return False
    spec = CAPABILITIES[CALENDAR.capability]
    return SET_LOCATION in spec.methods and any(
        found.let.capability == CALENDAR.capability
        and found.let.adapter == adapter
        and "write" in found.let.modes
        and SET_LOCATION not in declared_unsupported(found.let.factory, spec)
        for found in view.adapters
    )


def has_locations(calendar: Calendar) -> bool:
    """Whether the account can have working locations; only the adapter's own no counts, never that it couldn't say."""
    ask = getattr(calendar, "has_working_locations", None)
    try:
        return not callable(ask) or ask() is not False
    except Exception:  # noqa: BLE001 - a broken adapter must not break the calendar
        return True


def read_web(calendar: Calendar, days: list[date]) -> CalendarWeb | None:
    """The calendar's web addresses for `days`, https only; none when the adapter has no `web`, fails or says none."""
    method = getattr(calendar, "web", None)
    if not callable(method):
        return None
    try:
        found = method(days)
    except (HeinzelError, NotSupportedError):
        return None
    except Exception:  # noqa: BLE001 - a broken adapter must not break the calendar
        return None
    if not isinstance(found, CalendarWeb) or not found.label.strip() or _web_problem(found.week):
        return None
    return CalendarWeb(
        label=clean_text(found.label).strip()[:80],
        week=found.week,
        days={day: link for day, link in found.days.items() if not _web_problem(link)},
    )


def _web_problem(link: str) -> str | None:
    return link_problem(link) or (None if link.startswith("https://") else f"{link[:40]!r} isn't an https link")


def single_source_note(adapter: str) -> str:
    """Why only one calendar is read: the adapter lists none, so its main calendar stands for all of them (k5azd)."""
    return (
        f"The {adapter} calendar connector can't list your calendars, so only its main calendar is read. "
        "A newer version may: hz system update"
    )


def week_window(now: datetime, offset: int = 0) -> Window:
    """The local calendar week of `now`, or one `offset` weeks away: Monday's midnight to the next Monday's."""
    monday = now.date() - timedelta(days=now.weekday()) + timedelta(weeks=offset)
    return Window(
        since=datetime.combine(monday, time(), tzinfo=now.tzinfo),
        until=datetime.combine(monday + timedelta(days=7), time(), tzinfo=now.tzinfo),
    )


def agenda_window(now: datetime) -> Window:
    """What the agenda reads: from `now` to the end of tomorrow."""
    midnight = datetime.combine(now.date() + timedelta(days=LOOKAHEAD_DAYS), time(), tzinfo=now.tzinfo)
    return Window(since=now, until=midnight)


def read_week(  # noqa: PLR0913, PLR0917 - the week, and where the selection comes from
    calendar: Calendar,
    bindings: Bindings,
    now: datetime,
    offset: int,
    selection: CalendarSelection | None = None,
    choice: Chosen | None = None,
) -> CalendarWeek:
    """Read one local calendar week through the bound calendar capability."""
    window = week_window(now, offset)
    since, until = window.since, window.until
    zone = getattr(now.tzinfo, "key", None)
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        bound = bindings.bound(CALENDAR.capability)
        if bound is None:
            return CalendarWeek(
                timezone=zone,
                since=since,
                until=until,
                problem="No calendar connected.",
                fix=bindings.command("calendar"),
            )
        return CalendarWeek(
            timezone=zone,
            since=since,
            until=until,
            problem=f"Calendar unavailable: {problem}. {bindings.fix('calendar')}",
        )
    try:
        used = effective_selection(adapter, selection, choice)
        events, sources, warnings = week_sources(calendar, window, adapter, used)
    except HeinzelError as exc:
        return CalendarWeek(timezone=zone, since=since, until=until, problem=str(exc))
    except Exception as exc:  # noqa: BLE001 - isolate a broken calendar adapter from the web view
        return CalendarWeek(
            timezone=zone, since=since, until=until, problem=f"Reading your calendar failed: {type(exc).__name__}"
        )
    plain: list[Event] = list(events)
    placed = [
        event.model_copy(update={"where": meeting_place(event, near_places(plain, event.start, zone))})
        if event.location
        else event
        for event in events
    ]
    return CalendarWeek(
        timezone=zone,
        since=since,
        until=until,
        calendars=sources,
        adapter=adapter,
        excluded=used.excluded,
        warnings=warnings,
        sources_note=None if sources is not None else single_source_note(adapter),
        web=read_web(calendar, [since.date() + timedelta(days=n) for n in range(7)]),
        has_working_locations=has_locations(calendar),
        events=sorted(
            (
                event
                for event in placed
                if event.status != "cancelled"
                and event.start.astimezone(UTC) < until.astimezone(UTC)
                and event.end.astimezone(UTC) > since.astimezone(UTC)
            ),
            key=lambda event: event.start.astimezone(UTC),
        ),
    )


def local_now(timezone: str | None) -> datetime:
    """Now in `timezone` (an IANA name), or in this machine's zone when it is unset.

    The machine's zone by name where /etc/localtime says it, so that tomorrow's times are right across a daylight
    saving change; a fixed offset only where it doesn't.
    """
    name = timezone or local_timezone()
    return datetime.now(ZoneInfo(name)) if name else datetime.now().astimezone()


def read_agenda(
    calendar: Calendar,
    bindings: Bindings,
    now: datetime,
    choice: Chosen | None = None,
    known: Callable[[], Around] | None = None,
) -> Agenda:
    """The event in progress at `now` and the next one, read from the selected calendars if an adapter serves them.

    Every calendar is read unless `choice` switched it off, so the footer, the menu bar and the reminders agree with
    the sidebar. With `known` it goes by what that says of the calendars, also of one that can't be read now.
    """
    adapter, problem = bindings.serves(CALENDAR)
    if adapter is None or problem is not None:
        bound = bindings.bound(CALENDAR.capability)
        if bound is None:
            return Agenda(
                now=now,
                timezone=getattr(now.tzinfo, "key", None),
                problem=f"No calendar connected ({CALENDAR}: {problem}).",
                fix=bindings.command(CALENDAR.capability),
            )
        # Bound, but to an adapter that can't serve (not installed, ambiguous, lacking read): a broken binding to
        # repair, not a calendar to connect.
        return Agenda(
            now=now,
            timezone=getattr(now.tzinfo, "key", None),
            calendar=bound,
            problem=f"Your calendar binding {bound!r} can't be used: {problem}. {bindings.fix(CALENDAR.capability)}",
        )
    writable = bindings.serves(CALENDAR_WRITE)[1] is None
    window = agenda_window(now)
    try:
        around = None if known is None else known()
        events, warnings, chosen = (
            read_selected(calendar, window, adapter, effective_selection(adapter, None, choice))
            if around is None
            else ([e for e in around.everything if e.end > now and e.start < window.until], [], True)
        )
        if warnings and not events and chosen:
            return Agenda(
                now=now,
                timezone=getattr(now.tzinfo, "key", None),
                calendar=adapter,
                problem=warnings[0],
                writable=writable,
            )
    except HeinzelError as exc:
        return Agenda(
            now=now, timezone=getattr(now.tzinfo, "key", None), calendar=adapter, problem=str(exc), writable=writable
        )
    except Exception as exc:  # noqa: BLE001 - isolation boundary: a broken adapter must not break the footer
        return Agenda(
            now=now,
            timezone=getattr(now.tzinfo, "key", None),
            calendar=adapter,
            problem=f"Reading your {adapter} calendar failed: {type(exc).__name__}",
            writable=writable,
        )
    instant = now.astimezone(UTC)
    meetings = [e for e in events if is_meeting(e)]
    running = [e for e in meetings if e.start.astimezone(UTC) <= instant < e.end.astimezone(UTC)]
    upcoming = [e for e in meetings if e.start.astimezone(UTC) > instant and titled(e)]
    web = read_web(calendar, [now.date()])
    # You are in a meeting you accepted before one you said maybe to, and never in one you did not answer.
    joined = [e for e in running if titled(e)] or [e for e in running if e.response == "tentative"]
    current = max(joined, key=lambda e: (e.start.astimezone(UTC), e.id), default=None)
    following = min(upcoming, key=lambda e: (e.start.astimezone(UTC), e.id), default=None)
    zone = getattr(now.tzinfo, "key", None)

    def where(event: Event | None) -> str | None:
        return None if event is None else meeting_place(event, near_places(events, event.start, zone))

    return Agenda(
        now=now,
        web_label=None if web is None else web.label,
        web_today=None if web is None else web.days.get(now.date()),
        current=current,
        next=following,
        asked=unsettled([e for e in meetings if e is not current], now, None if following is None else following.start),
        unanswered=sum(e.response == "pending" and e.end.astimezone(UTC) > instant for e in meetings),
        current_where=where(current),
        next_where=where(following),
        timezone=zone,
        calendar=adapter,
        writable=writable,
        warnings=warnings,
    ).beside(around)


MAX_TITLE = 60
"""How much of a meeting's title the status bar shows."""


def _title(event: Event) -> str:
    title = " ".join(clean_text(event.title).split()) or "(no title)"
    return title if len(title) <= MAX_TITLE else f"{title[: MAX_TITLE - 1]}…"


def status_item(agenda: Agenda) -> StatusItem | None:
    """The meeting you are in, with its join link, or the next one with how soon; or why there is none (ADR 0056)."""
    if agenda.current is not None:
        url = agenda.current.conference_url
        join = OpenUrl(url=url) if url and link_problem(url) is None and url.startswith("https://") else None
        return StatusItem(
            text=f"{_title(agenda.current)} until",
            tone="ok",
            icon="video",
            live=LiveTime(at=agenda.current.end),
            detail=[DetailLine(text="Click to join")] if join else [],
            effect=join,
        )
    if agenda.asked is not None:
        word = "Not answered" if agenda.asked.response == "pending" else "Maybe"
        return StatusItem(
            text=f"{word}: {_title(agenda.asked)}", icon="calendar-clock", live=LiveUntil(at=agenda.asked.start)
        )
    if agenda.next is not None:
        return StatusItem(
            text=f"Next: {_title(agenda.next)}", icon="calendar-clock", live=LiveUntil(at=agenda.next.start)
        )
    if agenda.problem is not None:
        try:
            fix = RunCommand(command=agenda.fix) if agenda.fix else None
        except ValidationError:  # not a plain `hz` command: the detail says what to do
            fix = None
        return StatusItem(
            text="No calendar" if agenda.calendar is None else "Calendar unavailable",
            icon="calendar",
            detail=[DetailLine(text=agenda.problem[:80], tone="warn")],
            effect=fix,
        )
    return None
