"""How a Heinzel hears who wrote a note, when, and how far it holds (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._okf_head",
]

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue

from heinzel.modules.heinzel._note_models import YOU
from heinzel.modules.heinzel._okf_head import moment_of

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.modules.heinzel._note_index import Indexed


def who(notes: "Iterable[Indexed]") -> list[str]:
    """Who wrote these notes last, each once."""
    return list(dict.fromkeys(note.by.name or YOU for note in notes))


def holds(note: "Indexed", instead: "Indexed | None" = None) -> dict[str, JsonValue]:
    """What a Heinzel hears of how far a note holds; nothing while there is nothing to say."""
    standing, said = note.standing, dict[str, JsonValue]()
    if standing.status:
        said["status"] = standing.status[:60]
    if instead is not None:
        said["instead"] = f"a marked note ({instead.note})" if instead.mark else f"{instead.title} ({instead.note})"
    until = moment_of(standing.stale_after)
    if standing.stale_after and until is None:
        said["look_again"] = "on a day that can't be read, so don't take it for fresh"
    elif until is not None and until <= datetime.now(UTC):
        said["look_again"] = f"since {day(until)}: ask whether it still holds"
    return said


def day(at: datetime) -> str:
    """The day something was written."""
    return f"{at.astimezone():%Y-%m-%d}"
