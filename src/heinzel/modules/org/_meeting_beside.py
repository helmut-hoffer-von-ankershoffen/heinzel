"""What the countdown knows beside the calendar, for the meeting cards and the week: which meetings I go to."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._attention_store",
    "heinzel.modules.org._extend_settings",
]

from datetime import datetime

from heinzel import HeinzelError
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import CALENDAR_WRITE, Agenda, CalendarWeek, location_editable
from heinzel.modules.org._attention_drafts import Writes
from heinzel.modules.org._attention_service import countdown_enabled, serve_read
from heinzel.modules.org._attention_store import opened
from heinzel.modules.org._attention_week import WeekLine, week_line
from heinzel.modules.org._extend_settings import meeting_settings
from heinzel.modules.org._meetings import MeetingCards, Now, read_meetings
from heinzel.modules.org._meetings_cache import Reads
from heinzel.services.core._attention import (
    AttentionRead,
    CalendarEvents,
    Known,
    Unread,
    anchor_of,
    aside_of,
    counted,
)
from heinzel.services.core._attention_overlap import undecided


def cards(reads: Reads, now: Now, writes: Writes) -> MeetingCards:
    """The meeting cards of one round of reads, with the countdown as it stands now."""
    found, read, aside, line = reads.events, AttentionRead(), frozenset[str](), None
    if found is not None:
        try:
            read = serve_read(lambda: found, writes, reads.speaker, keep=False)
            aside = _set_aside(found, now.at)[0]
            line = _week(now.at)
        except HeinzelError:
            read = AttentionRead()
    agenda = reads.agenda
    week = reads.week if agenda.problem is None and reads.week is not None and reads.week.problem is None else None
    said = _unread(agenda)
    unread = None if said is None else Unread(since=said[0], every=said[1])
    beside: dict[str, object] = {
        "unread": unread if found is None else found.unread,
        "overlap": read.overlap,
        "long_run": read.long_run,
        "notice": read.notice,
        "week": line,
    }
    known = () if found is None else found.events
    shown = read_meetings(agenda, week, read.object, now.at, now.me, aside=aside, known=known)
    return shown.model_copy(update=beside)


def _unread(agenda: Agenda) -> tuple[int | None, bool] | None:
    """Since when which calendars can't be read. The `Agenda` a running rc38 holds after an update has no `around`."""
    around = agenda.around if hasattr(agenda, "around") else None
    return None if around is None else around.unread


def _week(now: datetime) -> WeekLine | None:
    """How the week went so far; none while the countdown or this line is switched off."""
    if not countdown_enabled() or not meeting_settings()[0].week_line:
        return None
    with opened(now, keep=False) as store:
        return week_line(store.week, now)


def _set_aside(found: CalendarEvents, now: datetime) -> tuple[frozenset[str], frozenset[str]]:
    """The ids of the meetings set aside for another one, and of those still to choose between."""
    provider = found.provider or ""
    with opened(now, keep=False) as store:
        day = Known(found.events, provider, (), store.answers, store.picks, found.complete, found.me, found.home)
    aside, mine = aside_of(day), counted(day)
    names = {event.id: anchor_of(event, provider) for event in mine}
    left = frozenset(key for key, name in names.items() if name in aside)
    return left, frozenset(event.id for event in mine if undecided(mine, event, aside, provider))


def marked(week: CalendarWeek, now: datetime) -> CalendarWeek:
    """`week`, with a mark on each meeting I do not go to, and on those at one time I have not chosen between."""
    if week.problem is not None or not countdown_enabled():
        return week
    try:
        aside, open_ = _set_aside(CalendarEvents(provider=week.adapter, events=list(week.events)), now)
    except HeinzelError:  # the week is shown all the same
        return week
    events = [
        event.model_copy(update={"choice": "aside" if event.id in aside else "open"})
        if event.id in aside | open_
        else event
        for event in week.events
    ]
    return week.model_copy(update={"events": events})


def editable(week: CalendarWeek, view: CapabilityView) -> CalendarWeek:
    """`week`, saying whether its working locations can be set here: by this adapter, in this account."""
    if week.problem is not None:
        return week
    return week.model_copy(
        update={
            # A week read by an older hz that still runs has no such field.
            "working_location_editable": getattr(week, "has_working_locations", True)
            and location_editable(view, week.adapter),
            "answerable": view.serves(CALENDAR_WRITE)[1] is None,
        }
    )
