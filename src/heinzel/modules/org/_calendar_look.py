"""Serves the calendar as its person chose to see it, to modules that import no org (`heinzel.spec._calendar_look`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._free_time",
]

from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import Calendar, Event, HeinzelError, Window
from heinzel.modules.org._agenda import CALENDAR, effective_selection, local_now, week_sources
from heinzel.modules.org._free_time import takes_time
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._selection import CalendarChoice
from heinzel.spec._calendar_look import CalendarLook, Served

if TYPE_CHECKING:
    from heinzel import CalendarSource


class ChosenCalendars(CalendarLook):
    """The person's clock and the calendars they left on."""

    def __init__(self, settings: OrgSettings, choice: CalendarChoice) -> None:
        """`settings` has the time zone, `choice` the calendars that are switched off."""
        self._settings, self._choice = settings, choice

    def now(self) -> datetime:
        """Now, in the person's time zone."""
        return local_now(self._settings.timezone)

    def read(
        self, calendar: Calendar, served: Served, window: Window
    ) -> "tuple[list[tuple[Event, str | None]], list[CalendarSource] | None, list[str]]":
        """Each entry in `window` with the id of its calendar, the calendars there are, and what could not be read.

        Raises:
            HeinzelError: If no calendar is connected.
        """
        adapter, problem = served.serves(CALENDAR)
        if adapter is None or problem is not None:
            msg = f"Nothing was done: no calendar is connected. {served.fix(CALENDAR.capability)}"
            raise HeinzelError(msg)
        chosen = effective_selection(adapter, None, self._choice)
        events, sources, warnings = week_sources(calendar, window, adapter, chosen)
        return [(each, each.calendar_id) for each in events], sources, warnings

    def takes_time(self, event: Event) -> bool:
        """Whether somebody with `event` in the calendar is busy then."""
        return takes_time(event)


__all__ = ["ChosenCalendars"]
