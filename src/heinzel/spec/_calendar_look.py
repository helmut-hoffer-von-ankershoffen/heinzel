"""How a module asks for its person's calendar as they chose to see it: their clock, and the calendars they left on.

The org module keeps those choices and serves this; other modules ask for `CalendarLook` by type and import no org.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import TYPE_CHECKING, Protocol

from heinzel.spec._calendar import Calendar, Event
from heinzel.spec._capability_types import Requirement
from heinzel.spec._window import Window

if TYPE_CHECKING:
    from heinzel.spec._calendar_sources import CalendarSource


class Served(Protocol):
    """What a look needs to know of what is connected; `heinzel.kernel.CapabilityView` is one."""

    def serves(self, requirement: Requirement) -> tuple[str | None, str | None]:
        """The adapter that would serve `requirement` and why it can't, if it can't."""
        ...

    def fix(self, capability: str) -> str:
        """What to do so that `capability` is served, ending with the command line that does it."""
        ...


class CalendarLook:
    """The calendar as its person sees it; the org module serves it."""

    def now(self) -> datetime:
        """Now, in the person's time zone."""
        raise NotImplementedError

    def read(
        self, calendar: Calendar, served: Served, window: Window
    ) -> "tuple[list[tuple[Event, str | None]], list[CalendarSource] | None, list[str]]":
        """Each entry in `window` with the id of its calendar, the calendars there are, and what could not be read.

        Raises:
            HeinzelError: If no calendar is connected.
        """
        raise NotImplementedError

    def takes_time(self, event: Event) -> bool:
        """Whether somebody with `event` in the calendar is busy then."""
        raise NotImplementedError


__all__ = ["CalendarLook", "Served"]
