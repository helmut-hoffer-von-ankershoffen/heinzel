"""The proof an update still owes: its files are in place and run, but could not be compared (ADR 0108).

The note names the version and when to try again. It is made up for by the later proof of the tool from its own
records (`_startup_adoption.adopt`), which the web server's automatic check asks for.
"""

import contextlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from heinzel.kernel import private_write
from heinzel.services.core._remembered import remembered

NAME = "update-unproven.json"
RETRY = timedelta(hours=1)
RARELY = timedelta(hours=24)
TRIES = 5
"""After so many tries it is asked for once a day."""


@dataclass(frozen=True, slots=True)
class LeftProof:
    """What is owed: for which version, how often it was tried, and when it is due."""

    version: str
    tries: int = 0
    due: datetime | None = None

    def open(self, now: datetime) -> bool:
        """Whether to try now; a time a wrong clock wrote holds nothing."""
        due = remembered(self.due, now, RARELY)
        return due is None or now >= due

    def later(self, now: datetime) -> "LeftProof":
        """After a try that didn't work."""
        tries = self.tries + 1
        return LeftProof(self.version, tries, now + (RETRY if tries < TRIES else RARELY))


def left_proof(state: Path) -> LeftProof | None:
    """What an update still owes in the state folder `state`; None when nothing is."""
    try:
        data: object = json.loads((state / NAME).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return LeftProof("")
        due = data.get("due")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType] - checked below
        return LeftProof(
            str(data.get("version") or ""),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            int(data.get("tries") or 0),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            datetime.fromisoformat(due) if isinstance(due, str) else None,
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        return LeftProof("")  # unreadable: tried, and written afresh


def write_left_proof(state: Path, owed: LeftProof | None) -> None:
    """Keep what is owed, or forget it; an older note goes first, for one that is not private is never written over."""
    with contextlib.suppress(FileNotFoundError):
        (state / NAME).unlink()
    if owed is None:
        return
    due = None if owed.due is None else owed.due.isoformat()
    private_write(state / NAME, json.dumps({"version": owed.version, "tries": owed.tries, "due": due}) + "\n")
