"""The personal Heinzel that keeps the owner's calendar: the one the owner chose, else the first one created.

Every surface that shows the countdown (the window, the push, the Live Activity, the menu bar) speaks as this Heinzel.
With none to pick, there is none: clients draw no head rather than a stranger's.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import override

from pydantic import ValidationError

from heinzel import CalendarHeinzel, CalendarSpeaker, HeinzelError
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.core._heinzel_news import tell
from heinzel.spec._model import BaseModel

FILENAME = "calendar-heinzel.json"


class _Chosen(BaseModel):
    session: str


class ChosenCalendarHeinzel(CalendarHeinzel):
    """The choice kept in `heinzel/calendar-heinzel.json` of the state directory, applied over the roster."""

    def __init__(self, kernel: Kernel, sessions: SessionCrud) -> None:
        """Keep the choice below the kernel's state directory; read the roster through `sessions`."""
        self._path = Path(kernel.settings.state_dir).expanduser() / "heinzel" / FILENAME
        self._sessions = sessions

    def _chosen(self) -> str | None:
        try:
            return _Chosen.model_validate_json(self._path.read_text(encoding="utf-8")).session
        except (OSError, ValidationError, ValueError):
            return None

    @override
    def speaker(self) -> CalendarSpeaker | None:
        """The chosen Heinzel while it exists; else the first created, one with a schedule before a proposed one.

        A new Heinzel without a schedule is "proposed", so a roster of only those still speaks with its first one.
        A retired Heinzel never speaks.
        """
        usable = sorted(
            (item for item in self._sessions.listing().sessions if item.state != "retired"),
            key=lambda item: item.session_id,
        )
        chosen = self._chosen()
        found = next((item for item in usable if item.session_id == chosen), None)
        if found is None:
            found = next((item for item in usable if item.state != "proposed"), usable[0] if usable else None)
        if found is None:
            return None
        return CalendarSpeaker(session=found.session_id, name=found.name, hat=found.appearance.hat)

    def choose(self, session_id: str | None) -> CalendarSpeaker | None:
        """Keep `session_id` as the calendar's Heinzel (None clears the choice); the speaker now in effect.

        Raises:
            HeinzelError: If the Heinzel is not one that can speak, or the choice can't be saved.
        """
        if session_id is not None and not any(
            item.session_id == session_id and item.state != "retired" for item in self._sessions.listing().sessions
        ):
            msg = "That Heinzel doesn't exist or is retired."
            raise HeinzelError(msg)
        try:
            if session_id is None:
                self._path.unlink(missing_ok=True)
            else:
                self._write(session_id)
        except OSError as exc:
            msg = f"The calendar Heinzel could not be saved: {exc.strerror or type(exc).__name__}."
            raise HeinzelError(msg) from None
        tell(Path(self._sessions.repository.search_storage_id), session_id or "", "calendar")
        return self.speaker()

    def _write(self, session_id: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, name = tempfile.mkstemp(dir=self._path.parent, prefix=".calendar-heinzel-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump({"session": session_id}, out)
            Path(name).replace(self._path)
        except BaseException:
            with contextlib.suppress(OSError):
                Path(name).unlink()
            raise
