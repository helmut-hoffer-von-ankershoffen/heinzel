"""The optional source-aware extension to the calendar adapter contract.

The declarations of `heinzel.kernel._calendar_sources`, which stays their published path: both classes keep it as
their `__module__`, and a process that holds them there (0.9.57) keeps its own classes after a wheel swap.
"""

import sys
from typing import Protocol, cast

from pydantic import BaseModel, Field

from heinzel.spec._calendar import Event
from heinzel.spec._window import Window

_PUBLISHED_MODULE = "heinzel.kernel._calendar_sources"


def _published[T](contract: type[T]) -> type[T]:
    """Keep a resident class authoritative: a process holding the published path keeps one identity."""
    contract.__module__ = _PUBLISHED_MODULE
    resident = sys.modules.get(_PUBLISHED_MODULE)
    if resident is not None and contract.__name__ in vars(resident):
        return cast("type[T]", vars(resident)[contract.__name__])
    return contract


@_published
class CalendarSource(BaseModel):
    """A readable calendar exposed by a calendar adapter."""

    id: str = Field(min_length=1, max_length=1024, description="Stable opaque source id, suitable for events_for.")
    title: str = Field(min_length=1, max_length=256, description="Name of the calendar shown to its owner.")
    primary: bool = Field(default=False, description="Whether this is the owner's primary calendar.")


@_published
class CalendarSources(Protocol):
    """Optional source-aware reads alongside the calendar provider contract."""

    def calendars(self) -> list[CalendarSource]:
        """List readable calendars with stable ids. Mode: read."""
        ...

    def events_for(self, calendar: str, window: Window) -> list[Event]:
        """Read occurrences from the exact calendar id returned by calendars. Mode: read.

        hz calls it from several threads at once, one calendar each: guard a cache the calendars share.
        """
        ...


__all__ = ["CalendarSource", "CalendarSources"]
