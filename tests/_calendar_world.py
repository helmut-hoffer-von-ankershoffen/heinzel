"""A calendar that behaves like a real one, with a full week in it: what is put there stays until it is cancelled."""

import itertools
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from heinzel import (
    CalendarSource,
    Event,
    EventCancellation,
    EventChange,
    EventDraft,
    HeinzelError,
    Invitee,
    Module,
    Window,
)
from heinzel.modules.org._agenda import local_now

ZONE = "Europe/Berlin"
BERLIN = ZoneInfo(ZONE)
ME = "ada@example.com"


def next_monday() -> date:
    """The Monday after today: far enough for the past to be no matter, near enough to be found."""
    today = local_now(ZONE).date()
    return today + timedelta(days=7 - today.weekday())


def at(day: int, clock: str) -> datetime:
    """A time of next week: day 0 is its Monday."""
    hour, minute = map(int, clock.split(":"))
    return datetime.combine(next_monday() + timedelta(days=day), time(hour, minute), tzinfo=BERLIN)


class CalendarWorld:
    """Two calendars of one person. `mails` holds who would have got one; `away` makes it unreachable."""

    def __init__(self) -> None:
        self.held: dict[str, tuple[str, Event]] = {}
        self.cancelled: dict[str, tuple[str, Event]] = {}
        self.mails: list[tuple[str, str]] = []
        self.away: set[str] = set()
        self.notes: dict[str, str] = {}
        """Notes that hold more than an `Event` shows, by the entry's id."""
        self.calls: list[str] = []
        self._ids = itertools.count(1)
        for day in range(5):
            self.add("Stand-up", at(day, "09:00"), 30, guests=["nele@example.com"], series="standup")
        self.add("Dentist", at(1, "10:00"), 60, location="Birch Street 4")
        self.add("Budget review", at(0, "10:00"), 120, guests=["nele@example.com", "helmi@example.com"])
        self.add("Interview", at(0, "13:00"), 180, mine=False, guests=["helmi@example.com"])
        self.add("Larch project", at(1, "13:00"), 240)
        self.add("Workshop", at(2, "10:00"), 420, mine=False, guests=["helmi@example.com"])
        self.add("Planning", at(3, "09:30"), 150)
        self.add("Lunch with Nele", at(3, "12:30"), 60, guests=["nele@example.com"], location="Café Larch")
        self.add("Birch review", at(4, "10:00"), 60)
        self.add("Larch review", at(4, "11:30"), 60)
        self.add("School play", at(3, "15:00"), 120, calendar="family")
        self.add("Football", at(4, "14:00"), 90, calendar="family", location="Larch Field")
        midnight = at(0, "00:00")
        self.keep("main", Event(id="week", title="Week 1", start=midnight, end=at(5, "00:00"), all_day=True, free=True))

    def add(  # noqa: PLR0913 - one entry
        self,
        title: str,
        start: datetime,
        minutes: int,
        *,
        calendar: str = "main",
        guests: list[str] | None = None,
        mine: bool = True,
        series: str | None = None,
        location: str | None = None,
    ) -> Event:
        invited = [Invitee(email=each, response="accepted") for each in guests or []]
        event = Event(
            id=f"e{next(self._ids)}",
            title=title,
            start=start,
            end=start + timedelta(minutes=minutes),
            attendees=invited,
            organized_by_user=mine,
            series=series,
            location=location,
            timezone=ZONE,
        )
        return self.keep(calendar, event)

    def keep(self, calendar: str, event: Event) -> Event:
        self.held[event.id] = (calendar, event)
        return event

    def titled(self, title: str) -> list[Event]:
        return sorted((e for _, e in self.held.values() if e.title == title), key=lambda e: e.start)

    # The capability ---------------------------------------------------------------------------------------------------

    def _here(self, calendar: str = "main") -> None:
        if calendar in self.away or "all" in self.away:
            msg = "Google Calendar could not be reached. Try again in a minute"
            raise HeinzelError(msg)

    def calendars(self) -> list[CalendarSource]:
        self._here("list")
        return [CalendarSource(id="main", title="Ada", primary=True), CalendarSource(id="family", title="Family")]

    def events_for(self, calendar: str, window: Window) -> list[Event]:
        self._here(calendar)
        there = [e for c, e in self.held.values() if c == calendar and e.start < window.until and e.end > window.since]
        return sorted(there, key=lambda e: e.start)

    def events(self, window: Window) -> list[Event]:
        return self.events_for("main", window)

    def event(self, event: str) -> Event | None:
        self._here()
        return self.held[event][1] if event in self.held and self.held[event][0] == "main" else None

    def free_busy(self, people: str, window: Window) -> list[Any]:
        return []

    def respond(self, event: str, response: str) -> Event:
        raise NotImplementedError

    def _mail(self, event: Event, what: str) -> None:
        self.mails += [(what, each.email or "") for each in event.attendees]

    def create_event(self, event: EventDraft, *, repeat: str | None = None) -> Event:
        self._here()
        if repeat and not event.all_day and not getattr(event.start.tzinfo, "key", None):
            msg = "A series needs a time zone with a name, such as Europe/Berlin, so that it survives summer time."
            raise HeinzelError(msg)  # as Google's adapter says it
        self.calls.append("create")
        guests = [Invitee(email=each, response="pending") for each in event.attendees]
        made = Event(
            id=f"e{next(self._ids)}",
            title=event.title,
            start=event.start,
            end=event.end,
            all_day=event.all_day,
            attendees=guests,
            organized_by_user=True,
            location=event.location,
            description=event.description,
            series=repeat and f"series-{next(self._ids)}",
            timezone=ZONE,
        )
        if event.notify:
            self._mail(made, "invited")
        return self.keep("main", made)

    def _new_notes(self, event: Event, said: str, instead: str | None) -> str:
        there = self.notes.get(event.id, event.description or "")
        if instead is None:
            return said
        if not there.endswith(instead):
            msg = "The notes do not end so"
            raise HeinzelError(msg)
        before = there[: len(there) - len(instead)]
        return f"{before}\n{said}" if before and not instead else (before + said).removesuffix("\n")

    def update_event(
        self,
        event: str,
        change: EventChange,
        *,
        series: bool = False,
        all_day: bool | None = None,
        notes_end: str | None = None,
    ) -> Event:
        self._here()
        self.calls.append("update-series" if series else "update")
        calendar, was = self.held[event]
        if calendar != "main":
            msg = f"Google Calendar has no event {event}"
            raise HeinzelError(msg)
        new = {
            name: getattr(change, name)
            for name in ("title", "start", "end", "location", "description")
            if getattr(change, name) is not None
        }
        if change.start is not None and change.end is None:
            length = was.end.astimezone(UTC) - was.start.astimezone(UTC)
            new["end"] = (change.start.astimezone(UTC) + length).astimezone(BERLIN)
        if change.attendees is not None:
            new["attendees"] = [Invitee(email=each) for each in change.attendees]
        if all_day is not None:
            new["all_day"] = all_day
        if change.description is not None:
            now_there = self._new_notes(was, change.description, notes_end)
            if was.id in self.notes:
                self.notes[was.id] = now_there
            new["description"] = None if was.private else now_there[:2000] or None
        now = was.model_copy(update=new)
        if change.notify:
            self._mail(now, "told")
        return self.keep(calendar, now)

    def cancel_event(self, event: str, notify: bool, *, series: bool = False) -> EventCancellation:
        self._here()
        self.calls.append("cancel-series" if series else "cancel")
        self.cancelled[event] = self.held.pop(event)
        if notify:
            self._mail(self.cancelled[event][1], "off")
        return EventCancellation(id=event, notified=notify)

    def restore_event(self, event: str) -> Event:
        self._here()
        self.calls.append("restore")
        calendar, was = self.cancelled.pop(event)
        return self.keep(calendar, was)


def calendar_module(world: CalendarWorld) -> Module:
    """A plugin module that serves `world` as the calendar."""
    module = Module("world", "A stand-in calendar")

    class Adapter(CalendarWorld):
        def __init__(self) -> None:
            self.__dict__ = world.__dict__

    module.provides("calendar", modes={"read", "write"}, name="world", hosts=["world.invalid"])(Adapter)
    return module
