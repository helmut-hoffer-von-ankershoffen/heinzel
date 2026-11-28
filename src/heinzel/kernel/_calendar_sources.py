"""The optional source-aware extension to the calendar adapter contract (published path).

The classes live in `heinzel.spec._calendar_sources` and keep this module as their `__module__`.
"""

from typing import Protocol

from pydantic import BaseModel, Field

from heinzel.kernel._protocols import Event, Window
from heinzel.spec._calendar_sources import CalendarSource, CalendarSources

__all__ = ["BaseModel", "CalendarSource", "CalendarSources", "Event", "Field", "Protocol", "Window"]
