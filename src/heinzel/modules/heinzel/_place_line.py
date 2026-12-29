"""What a Heinzel hears of the places its person named: near which one they are, or how far from the nearest (ADR 0264).

It goes out with one question like the line of the two places, and is kept nowhere. It names one or two of them, never
all, and holds no point. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._place_undo",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._two_places",
]

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._place_undo import known_places, remember
from heinzel.modules.heinzel._rule_words import place_words
from heinzel.modules.heinzel._two_places import clock_of, theirs
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.spec._named_places import NamedPlace, Whereabouts

logger = logging.getLogger(__name__)
_NEAR_KM: Final = 2.0
"""Nearer than this hz says “about 1 km”, for it knows points only so exactly."""
_MOST: Final = 2


def named_line(kernel: "Kernel | None") -> str:
    """The sentence, with a space in front; empty while no place is named, or for whoever may not hear it."""
    remember(kernel)
    if (places := known_places()) is None:
        return ""
    try:
        if not (named := places.all()):
            return ""
        return f" {line_of(places.whereabouts(), named, datetime.now(UTC))}"
    except NotImplementedError:
        return ""
    except Exception as exc:  # noqa: BLE001 - it then knows less of its surroundings; the talk goes on
        log_event(logger, "heinzel.places.unnamed", level=logging.WARNING, error=broke(exc))
        return ""


def line_of(where: "Whereabouts", named: "list[NamedPlace]", now: datetime) -> str:
    """One sentence about the person and their places."""
    if where.at:
        there = " and ".join(f"{_at(place)}{_since(since, now)}" for place, since in where.at[:_MOST])
        if where.told is not None:
            return f"They were {there} when their {where.on} last told, {_ago(where.told, now)} ago."
        return f"They are {there}."
    if where.away:
        far = " and ".join(f"{_km(km)} from {_from(place)}" for place, km in where.away[:_MOST])
        if where.told is not None:
            return f"They were {far} when their {where.on} last told, {_ago(where.told, now)} ago."
        return f"They are {far}."
    return f"hz doesn't know how far they are from {_from(named[0])}."


def _at(place: "NamedPlace") -> str:
    return place_words(place.id, {place.id: place.name}, "en")


def _from(place: "NamedPlace") -> str:
    return _at(place).removeprefix("at ")


def _km(km: float) -> str:
    return "about 1 km" if km < _NEAR_KM else f"about {km:.0f} km"


def _since(since: datetime | None, now: datetime) -> str:
    if since is None:
        return ""
    day = "" if theirs(since).date() == theirs(now).date() else f" on {theirs(since):%A, %Y-%m-%d}"
    return f", since {clock_of(since)}{day}"


def _ago(told: datetime, now: datetime) -> str:
    minutes = max(1, round((now - told).total_seconds() / 60))
    hours = round(minutes / 60)
    if minutes < 60:  # noqa: PLR2004 - an hour
        return f"{minutes} minutes"
    return f"{hours} hour{'' if hours == 1 else 's'}"


__all__ = ["line_of", "named_line"]
