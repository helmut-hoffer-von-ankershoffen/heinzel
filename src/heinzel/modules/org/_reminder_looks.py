"""Where the reminders keep their last look at the calendar: `last-look.json` in the reminder profile's store."""

import contextlib
import os
import secrets
from pathlib import Path

from heinzel.services.core._durable_state import StateUnreadableError, load, refused_once
from heinzel.services.core._reminder_look import Look


def _replace(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_name(f".{path.stem}.{secrets.token_hex(6)}")
    with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(text)
    partial.replace(path)


class LastLook:
    """The last look, kept across restarts; lost or unreadable, no meeting is said late once."""

    def __init__(self, state: Path) -> None:
        """Keep it below the state directory `state`."""
        self.path = state / "calendar-reminders" / "last-look.json"

    def last(self) -> Look | None:
        """The last look; None before the first one, and once reminders were off."""
        try:
            return load(self.path, "The last look at the calendar", Look.model_validate_json, lambda: None)
        except StateUnreadableError as refused:
            refused_once(refused, self.path)
            return None

    def keep(self, look: Look) -> None:
        """Remember `look`; a disk that is full costs only a late word."""
        with contextlib.suppress(OSError):
            _replace(self.path, look.model_dump_json(exclude_defaults=True))

    def forget(self) -> None:
        """Reminders are off: whoever switches them on in a meeting is told nothing about it."""
        with contextlib.suppress(OSError):
            self.path.unlink(missing_ok=True)
