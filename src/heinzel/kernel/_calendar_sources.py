"""The optional source-aware extension to the calendar adapter contract (published path).

The classes live in `heinzel.spec._calendar_sources` and keep this module as their `__module__`.
"""

from typing import Protocol

from pydantic import Field

from heinzel.kernel._protocols import Event, Window
from heinzel.spec._calendar_sources import CalendarSource, CalendarSources
from heinzel.spec._model import BaseModel

__all__ = ["BaseModel", "CalendarSource", "CalendarSources", "Event", "Field", "Protocol", "Window"]
