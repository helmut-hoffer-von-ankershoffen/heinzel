"""Pure planning for calendar reminders; no provider access or background work occurs here.

`heinzel.kernel._calendar_reminders` stays the published path and is this very module: every class and function keeps it
as its `__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh
beneath a process that held the published module serves that resident namespace.
"""

import hashlib
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Literal, Protocol

from heinzel.services import _resident
from heinzel.services.core._meeting_events import has_others, titled
from heinzel.services.core._meeting_words import PRIVATE_TITLE
from heinzel.services.core._notifications import Notice, NoticeKind, Notifications
from heinzel.services.core._remembered import remembered
from heinzel.services.core._reminder_look import GOOD_FOR, LATE, Around, Look, look, missed
from heinzel.spec._calendar import Event
from heinzel.spec._text import clean_text


class Agenda(Protocol):
    """The generic event selection and provider status used for reminder planning."""

    current: Event | None
    next: Event | None
    asked: Event | None
    calendar: str | None
    problem: str | None

    @property
    def around(self) -> Around | None:
        """Every meeting the read found; None when it does not say."""
        ...


class Looks(Protocol):
    """Where the last look at the calendar is kept, across restarts."""

    def last(self) -> Look | None: ...
    def keep(self, look: Look) -> None: ...
    def forget(self) -> None: ...


LEAD = timedelta(minutes=5)
MAX_POLL = timedelta(seconds=30)
UNREAD_AFTER = timedelta(minutes=15)
"""How long a calendar is asked in vain, awake and with a network, before that is said, once."""
UNREAD_REST = timedelta(hours=1)
"""How long after such a notice no other one comes, also for a calendar that comes and goes."""
UNREAD = "calendar-unread:"
"""How the key of that notice begins: it makes no sound and is not pushed."""
logger = logging.getLogger("heinzel.kernel._calendar_reminders")


@dataclass(frozen=True)
class Reminder:
    """A boundary and its exclusive expiry, identified independently of event title."""

    key: str
    title: str
    kind: str
    due: datetime
    expires: datetime
    note: str = ""
    """What ends its line when the meeting is known only from an old read."""
    common: str = ""
    """The key of a notice that names every accepted meeting of this start; recorded, it says this one too."""
    names: str = ""
    """The same for those this reminder names: one of a notice that names them all, and more, says it too."""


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
        title = PRIVATE_TITLE if event.private else event.title
        reminders.append(Reminder(key=key, title=title, kind=kind, due=boundary - LEAD, expires=boundary))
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


def _naming(event: Event, ids: Iterable[str], provider: str) -> str:
    """The key of a notice that names the meetings `ids`, which start with `event`: it can be asked whom it names."""
    start = _key(event.model_copy(update={"id": ""}), "together", provider)
    return ":".join([start, *sorted({hashlib.sha256(each.encode()).hexdigest()[:16] for each in ids})])


def _names_all(key: str, wanted: str) -> bool:
    """Whether the notice `key` names each meeting that `wanted`, a key of `_naming`, does; one of another form none."""
    those, these = key.split(":"), wanted.split(":")
    return those[:2] == these[:2] and set(these[2:]) <= set(those[2:])


def _at_once(event: Event, around: Around) -> set[str]:
    """The ids of the accepted meetings that start with `event`, also of one set aside for another."""
    together: Mapping[str, str] = getattr(around, "together", {})  # the class an hz before an update holds has none
    return {event.id, *(each for each, first in together.items() if first == together.get(event.id))}


def _says(key: str, event: Event, provider: str) -> bool:
    """Whether the notice `key` says the start of `event`, alone or with others.

    A notice says only what it names: once the chosen one is cancelled, the other is still to be said.
    """
    return key == _key(event, "start", provider) or _names_all(key, _naming(event, [event.id], provider))


def _planned(item: Reminder, events: list[Event], around: Around, provider: str) -> Reminder:
    """`item` with what ends its line; the start of several goes by their common key."""
    event = next(event for event in events if item.key in {_key(event, kind, provider) for kind in ("start", "end")})
    item = replace(item, note=around.note(event))
    if item.kind != "start":
        return item
    several: frozenset[str] = getattr(around, "several", frozenset())
    named = several if event.id in several else {event.id}
    names, common = _naming(event, named, provider), _naming(event, _at_once(event, around), provider)
    return replace(item, key=names if event.id in several else item.key, common=common, names=names)


def _unseen(notice: Notice) -> bool:
    """Whether it was taken back before anything showed it: it told nobody."""
    return notice.held == "withdrawn" and notice.delivered_by is None


def _told(notifications: "Notifications", now: datetime) -> list[Notice]:
    """The calendar's notices so far, without those of a clock that was ahead and those taken back unseen."""
    recorded = [notice for notice in notifications.recent(200) if notice.kind is NoticeKind.CALENDAR]
    return [notice for notice in recorded if remembered(notice.at, now) is not None and not _unseen(notice)]


def _as_told(item: Reminder, told: list[Notice]) -> Reminder:
    """`item` under the key of the notice that says it already, or will: one still waiting only if it names no other."""
    for notice in told if item.names else ():
        waits = notice.delivered_by is None and notice.key != item.common
        if not waits and _names_all(notice.key, item.names):
            return replace(item, key=notice.key)
    return item


def _around(agenda: "Agenda") -> Around:
    """The meetings of `agenda`; only the ones it names where it does not say all of them."""
    named = [event for event in (agenda.current, agenda.asked, agenda.next) if event is not None]
    beside: Around | None = getattr(agenda, "around", None)  # the class a running rc38 still holds has none
    found = beside or Around(agenda.calendar or "", named)
    return replace(found, events=_meetings(list(found.events)))


def _late(event: Event, provider: str) -> Reminder:
    """That `event` began, without a title: it is said when the lid opens, perhaps in front of others."""
    start = event.start.astimezone(UTC)
    return Reminder(_key(event, "late", provider), "", "late", start, min(event.end.astimezone(UTC), start + LATE))


def agenda_plan(agenda: "Agenda", now: datetime) -> list[Reminder]:
    """Plan only a successfully read, bound calendar; an error never becomes a free calendar."""
    if agenda.problem is not None or agenda.calendar is None:
        return []
    asked = agenda.asked
    if asked is not None and asked.response == "pending":
        title = PRIVATE_TITLE if asked.private else asked.title
        asked = asked.model_copy(update={"title": f"Not answered: {title}", "private": False})
    events = [event for event in (agenda.current, asked, agenda.next) if event is not None]
    around = _around(agenda)
    late = [_late(event, agenda.calendar) for event in around.on(now) if now - event.start < LATE]
    planned = [_planned(item, events, around, agenda.calendar) for item in plan(events, now, provider=agenda.calendar)]
    return [*planned, *late, *_unread(around, now)]


def _unread(around: Around, now: datetime) -> list[Reminder]:
    """That a calendar can't be read for a while; in working hours, and never in a meeting."""
    blind = around.blind
    if blind is None or not blind.working or blind.asked < UNREAD_AFTER:
        return []
    if any(titled(e) and has_others(e) for e in around.on(now)):
        return []
    what = "Your calendar" if blind.every else "One of your calendars"
    since = blind.since.astimezone(UTC)
    key = f"{UNREAD}{int(since.timestamp())}"
    title = f"{what} can't be read since {blind.clock}."
    return [Reminder(key, title, "unread", since + UNREAD_AFTER, since + GOOD_FOR)]


def say_unread(around: Around, notifications: "Notifications", now: datetime) -> None:
    """Say once per outage that a calendar can't be read, where the countdown stands in for the reminders."""
    for reminder in _unread(around, now):
        _say_once(reminder, notifications, now)


def _say_once(reminder: Reminder, notifications: "Notifications", now: datetime) -> None:
    said = [notice for notice in notifications.recent(200) if notice.key.startswith(UNREAD)]
    again = any(notice.key == reminder.key or timedelta(0) <= now - notice.at < UNREAD_REST for notice in said)
    if not again and reminder.due <= now.astimezone(UTC) < reminder.expires:
        notifications.emit_once(
            NoticeKind.CALENDAR,
            reminder.title,
            "I go on with what I know.",
            route="/",
            command="hz org agenda",
            key=reminder.key,
            expires=reminder.expires,
        )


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


def reconcile(
    agenda: "Agenda", notifications: "Notifications", now: datetime, *, where: Literal["here"] | None = None
) -> list[Reminder]:
    """Withdraw obsolete pending reminders and atomically record due ones; with `where` none goes to a phone.

    Call only after the user has enabled calendar reminders. An unavailable provider suppresses pending reminders.
    """
    emit = notifications.emit_once if where is None else partial(notifications.emit_once, where=where)
    told = _told(notifications, now)
    reminders = [_as_told(item, told) for item in agenda_plan(agenda, now)]
    active = {reminder.key for reminder in reminders}
    recorded = [notice for notice in notifications.recent(200) if notice.kind is NoticeKind.CALENDAR]
    for notice in _believed(recorded, notifications, now):
        if notice.delivered_by is None and notice.key not in active:
            notifications.withdraw(notice.key)
    # What was taken back unseen and counts again, as after "on my way" and back, may be recorded once more.
    unseen = {notice.key for notice in recorded if _unseen(notice)} - {notice.key for notice in told}
    if again := unseen & active:
        notifications.forget_completed(again)
    instant = now.astimezone(UTC)
    for reminder in reminders:
        if reminder.kind == "unread":
            _say_once(reminder, notifications, now)
        elif reminder.kind != "late" and reminder.due <= instant < reminder.expires:
            emit(
                NoticeKind.CALENDAR,
                "Meeting starts soon" if reminder.kind == "start" else "Meeting ends soon",
                (" ".join(clean_text(reminder.title).split())[:120] or "(no title)") + reminder.note,
                route="/",
                command="hz org agenda",
                key=reminder.key,
                expires=reminder.expires,
            )
    return reminders


def _say_missed(agenda: "Agenda", notifications: "Notifications", now: datetime, last: Look | None) -> bool:
    """Say once that a meeting began while hz was away; False when it could not be recorded, so it is tried again."""
    around = _around(agenda)
    began = missed(around, now, last)
    if not began:
        return True
    told = _told(notifications, now)
    began = [event for event in began if not any(_says(notice.key, event, around.provider) for notice in told)]
    if not began:
        return True
    late = _late(began[-1], around.provider)
    return notifications.emit_once(
        NoticeKind.CALENDAR,
        _began_words(len(began), int((now - began[0].start).total_seconds() // 60)),
        f"Open Today to see it{around.note(began[-1])}.",
        route="/",
        command="hz org agenda",
        key=late.key,
        expires=late.expires,
    )


def _began_words(count: int, minutes: int) -> str:
    """How many meetings began, the first one `minutes` ago."""
    if count > 1:
        return f"{count} meetings started in the last {f'{minutes} minutes' if minutes > 1 else 'minute'}"
    ago = "just now" if minutes < 1 else "1 minute ago" if minutes == 1 else f"{minutes} minutes ago"
    return f"A meeting started {ago}"


def _look(agenda: "Agenda", now: datetime, reminders: list[Reminder], last: Look | None) -> Look:
    """What to keep of this look, with the meetings whose start it just said."""
    around = _around(agenda)
    due = {item.key for item in reminders if item.kind == "start" and item.due <= now}
    said = [event for event in around.events if any(_says(key, event, around.provider) for key in due)]
    return look(around, now, said, last)


def withdraw_pending(notifications: Notifications) -> None:
    """Suppress outstanding reminders when consent or provider state is unavailable; not that it is unavailable."""
    for notice in notifications.recent(200):
        if notice.kind is NoticeKind.CALENDAR and notice.delivered_by is None and not notice.key.startswith(UNREAD):
            notifications.withdraw(notice.key)


def cycle(  # noqa: PLR0913 - what to read, where to say it, and the seams tests replace
    read: Callable[[], Agenda],
    notifications: Notifications,
    now: datetime,
    *,
    enabled: bool,
    clock: Callable[[], datetime] | None = None,
    looks: Looks | None = None,
    where: Literal["here"] | None = None,
) -> timedelta:
    """Refresh, reconcile and attempt delivery; return the delay until the next refresh or deadline.

    `looks` keeps when hz last looked; without it no start counts as missed. With `where` "here" the reminders before
    a start and an end stay on this computer: the phones are told by the countdown.
    """
    if not enabled:
        withdraw_pending(notifications)
        if looks is not None:
            looks.forget()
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
    reminders = reconcile(agenda, notifications, now, where=where)
    if agenda.problem is None:
        last = None if looks is None else looks.last()
        if looks is not None and agenda.calendar is not None and _say_missed(agenda, notifications, now, last):
            looks.keep(_look(agenda, now, reminders, last))
        notifications.post_native()
    upcoming = [reminder.due - now.astimezone(UTC) for reminder in reminders if reminder.due > now.astimezone(UTC)]
    return min([MAX_POLL, *upcoming])


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._calendar_reminders", alias=True)
