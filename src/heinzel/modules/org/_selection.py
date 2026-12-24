"""Which calendars you read: one choice, kept on the server, that every calendar surface follows.

The sidebar, the footer, the Mac menu bar, the Today widgets and the meeting countdown all read the agenda or the week
through the `org` operations, and those apply this choice. It lists the calendars you switched OFF, per adapter: every
calendar is read by default, and a calendar that appears later is read until you switch it off.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Annotated

from pydantic import Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import Kernel
from heinzel.services.core._durable_state import load
from heinzel.spec._model import BaseModel

MAX_CALENDARS = 100
MAX_ID = 1024
FILENAME = "calendar-selection.json"


class Excluded(BaseModel):
    """What is stored: the calendar ids switched off, by the adapter that supplied them."""

    adapters: dict[str, list[Annotated[str, Field(min_length=1, max_length=MAX_ID)]]] = Field(default_factory=dict)


class CalendarChosen(BaseModel):
    """The calendars switched off for one adapter, as now kept."""

    adapter: str = Field(description="The adapter whose calendar ids these are.")
    excluded: list[str] = Field(description="Ids of the calendars that are not read; all others are.")


class CalendarChoice:
    """The calendars switched off, in `org/calendar-selection.json` of the state directory."""

    def __init__(self, kernel: Kernel) -> None:
        """Keep the file below the kernel's state directory."""
        self._path = Path(kernel.settings.state_dir).expanduser() / "org" / FILENAME

    def excluded(self, adapter: str) -> list[str]:
        """The ids of `adapter`'s calendars that are switched off; none when nothing was ever chosen."""
        try:
            stored = Excluded.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError):
            return []
        return list(stored.adapters.get(adapter, []))

    def choose(self, adapter: str, excluded: list[str]) -> list[str]:
        """Replace the calendars switched off for `adapter`; an empty list reads them all again.

        Raises:
            HeinzelError: If the choice is too large or the file can't be read or written.
        """
        ids = list(dict.fromkeys(excluded))
        if not adapter or len(ids) > MAX_CALENDARS or any(not i or len(i) > MAX_ID for i in ids):
            msg = "The calendar selection is invalid."
            raise HeinzelError(msg)
        stored = load(self._path, "The calendar selection", Excluded.model_validate_json, Excluded)
        if ids:
            stored.adapters[adapter] = ids
        else:
            stored.adapters.pop(adapter, None)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            handle, name = tempfile.mkstemp(dir=self._path.parent, prefix=".calendar-selection-")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    json.dump(stored.model_dump(), out)
                Path(name).replace(self._path)
            except BaseException:
                with contextlib.suppress(OSError):
                    Path(name).unlink()
                raise
        except OSError as exc:
            msg = f"The calendar selection could not be saved: {exc.strerror or type(exc).__name__}."
            raise HeinzelError(msg) from None
        return ids
