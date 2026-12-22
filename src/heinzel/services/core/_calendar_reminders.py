"""Pure planning for calendar reminders; no provider access or background work occurs here.

`heinzel.kernel._calendar_reminders` stays the published path and is this very module: every class and function keeps it
as its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from heinzel.services import _resident
from heinzel.services.core._notifications import Notice, NoticeKind, Notifications
from heinzel.services.core._remembered import remembered
from heinzel.spec._calendar import Event
from heinzel.spec._text import clean_text


class Agenda(Protocol):
    """The generic event selection and provider status used for reminder planning."""

    current: Event | None
    next: Event | None
    asked: Event | None
    calendar: str | None
    problem: str | None


LEAD = timedelta(minutes=5)
MAX_POLL = timedelta(seconds=30)
LATE = timedelta(minutes=10)
"""How long after its start a meeting nobody was reminded of is said: the computer slept, or hz was not running."""
logger = logging.getLogger("heinzel.kernel._calendar_reminders")


@dataclass(frozen=True)
class Reminder:
    """A boundary and its exclusive expiry, identified independently of event title."""

    key: str
    title: str
    kind: str
    due: datetime
    expires: datetime


TITLES = {"start": "Meeting starts soon", "late": "Meeting has started", "end": "Meeting ends soon"}


def plan(events: list[Event], now: datetime, *, provider: str = "") -> list[Reminder]:
    """Plan the latest-starting current and earliest upcoming meeting at an aware instant.

    The caller must refresh the provider before acting and discard plans when the provider is unavailable.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    instant = now.astimezone(UTC)
    meetings = _meetings(events)
    upcoming = [event for event in meetings if event.start.astimezone(UTC) > instant]
    selected = [
        (_running(meetings, instant), "end"),
        (min(upcoming, key=lambda event: (event.start.astimezone(UTC), event.id), default=None), "start"),
    ]
    reminders: list[Reminder] = []
    for event, kind in selected:
        if event is None:
            continue
        boundary = (event.end if kind == "end" else event.start).astimezone(UTC)
        key = _key(event, kind, provider)
        reminders.append(Reminder(key=key, title=event.title, kind=kind, due=boundary - LEAD, expires=boundary))
    return reminders


def _meetings(events: list[Event]) -> list[Event]:
    return [
        event
        for event in events
        if not event.all_day
        and event.kind in {"default", "from_gmail"}
        and event.status.casefold() not in {"cancelled", "canceled"}
        and event.response != "declined"
        and event.start.astimezone(UTC) < event.end.astimezone(UTC)
    ]


def _running(meetings: list[Event], instant: datetime) -> Event | None:
    """The meeting on now; of several the one that began last."""
    current = [event for event in meetings if event.start.astimezone(UTC) <= instant < event.end.astimezone(UTC)]
    return max(current, key=lambda event: (event.start.astimezone(UTC), event.id), default=None)


def _key(event: Event, kind: str, provider: str) -> str:
    identity = f"{provider}\0{event.id}\0{event.start.astimezone(UTC).isoformat()}"
    if kind == "end":
        identity += f"\0{event.end.astimezone(UTC).isoformat()}"
    return "calendar:" + hashlib.sha256(f"{identity}\0{kind}".encode()).hexdigest()


def _late(events: list[Event], now: datetime, provider: str) -> list[Reminder]:
    """The meeting that began a moment ago, said where nothing was before its start: the Mac slept through it."""
    event = _running(_meetings(events), now.astimezone(UTC))
    if event is None:
        return []
    start, end = event.start.astimezone(UTC), event.end.astimezone(UTC)
    late = Reminder(_key(event, "late", provider), event.title, "late", start, min(end, start + LATE))
    return [late] if now < late.expires else []


def agenda_plan(agenda: "Agenda", now: datetime) -> list[Reminder]:
    """Plan only a successfully read, bound calendar; an error never becomes a free calendar."""
    if agenda.problem is not None or agenda.calendar is None:
        return []
    asked = agenda.asked
    if asked is not None and asked.response == "pending":
        asked = asked.model_copy(update={"title": f"Not answered: {asked.title}"})
    events = [event for event in (agenda.current, asked, agenda.next) if event is not None]
    return [*plan(events, now, provider=agenda.calendar), *_late(events, now, agenda.calendar)]


def _believed(notices: list[Notice], notifications: "Notifications", now: datetime) -> list[Notice]:
    """`notices` without those a clock that was ahead recorded: their time has not come yet, so they may go again.

    Asked at every look, also hours before a meeting: once the time they were recorded at is reached, nothing tells
    them apart from true ones. One recorded again since stays.
    """
    true = [notice for notice in notices if remembered(notice.at, now) is not None]
    ahead = [notice for notice in notices if notice.key not in {held.key for held in true}]
    for notice in ahead:
        if notice.popup and notice.delivered_by is None:
            notifications.withdraw(notice.key)
    if ahead:
        notifications.forget_completed({notice.key for notice in ahead})
    return true


def reconcile(agenda: "Agenda", notifications: "Notifications", now: datetime) -> list[Reminder]:
    """Withdraw obsolete pending reminders and atomically record due ones.

    Call only after the user has enabled calendar reminders. An unavailable provider suppresses pending reminders.
    """
    reminders = agenda_plan(agenda, now)
    active = {reminder.key for reminder in reminders}
    recorded = [notice for notice in notifications.recent(200) if notice.kind is NoticeKind.CALENDAR]
    notices = _believed(recorded, notifications, now)
    # A reminder that ran out as a meeting began: hz was awake before it, whatever else begins at that moment.
    awake = {notice.expires for notice in notices}
    for notice in notices:
        if notice.delivered_by is None and notice.key not in active:
            notifications.withdraw(notice.key)
    instant = now.astimezone(UTC)
    for reminder in reminders:
        if reminder.kind == "late" and reminder.due in awake:
            continue
        if reminder.due <= instant < reminder.expires:
            notifications.emit_once(
                NoticeKind.CALENDAR,
                TITLES[reminder.kind],
                " ".join(clean_text(reminder.title).split())[:120] or "(no title)",
                route="/",
                command="hz org agenda",
                key=reminder.key,
                expires=reminder.expires,
            )
    return reminders


def withdraw_pending(notifications: Notifications) -> None:
    """Suppress outstanding calendar notices when consent or provider state is unavailable."""
    for notice in notifications.recent(200):
        if notice.kind is NoticeKind.CALENDAR and notice.delivered_by is None:
            notifications.withdraw(notice.key)


def cycle(
    read: Callable[[], Agenda],
    notifications: Notifications,
    now: datetime,
    *,
    enabled: bool,
    clock: Callable[[], datetime] | None = None,
) -> timedelta:
    """Refresh, reconcile and attempt delivery; return the delay until the next refresh or deadline."""
    if not enabled:
        withdraw_pending(notifications)
        return MAX_POLL
    try:
        agenda = read()
    except Exception:  # noqa: BLE001 - a failed provider cannot keep stale notices deliverable
        logger.warning("calendar reminder source unavailable")
        withdraw_pending(notifications)
        return MAX_POLL
    now = clock() if clock is not None else now
    if not notifications.enabled(NoticeKind.CALENDAR):
        withdraw_pending(notifications)
        return MAX_POLL
    reminders = reconcile(agenda, notifications, now)
    if agenda.problem is None:
        notifications.post_native()
    upcoming = [reminder.due - now.astimezone(UTC) for reminder in reminders if reminder.due > now.astimezone(UTC)]
    return min([MAX_POLL, *upcoming])


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._calendar_reminders", alias=True)
