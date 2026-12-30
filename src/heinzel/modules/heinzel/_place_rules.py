"""Which lines around which places the rules need, so that a phone watches these circles and no others (ADR 0264).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_places",
    "heinzel.modules.heinzel._rules",
]

import contextlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError, Notifications
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_models import comparisons
from heinzel.modules.heinzel._rule_places import lines, places_of
from heinzel.modules.heinzel._rules import ruled
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)
_ON_A_LINE = frozenset({"near", "distance"})


@dataclass(slots=True)
class Needed:
    """What the rules that don't rest ask of the person's places."""

    lines: dict[str, list[float]] = field(default_factory=dict[str, list[float]])
    """The distances in kilometres, by the id of the place."""
    tasks: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    """What the tasks are called, by the id of the place."""


def needed(kernel: "Kernel", crud: "SessionCrud", sessions: Iterable[str], now: datetime) -> Needed:
    """What the rules of these Heinzels need."""
    found = Needed()
    if places_of(kernel) is None:
        return found
    for session in sessions:
        if not (named := by_id(kernel, session)):
            continue
        with contextlib.suppress(HeinzelError, OSError):
            for each in ruled(crud, session, now):
                for part in comparisons(each.rule.tree) if not each.rests else ():
                    if (place := named.get(part.at or "")) is None:
                        continue
                    titles = found.tasks.setdefault(place.id, [])
                    titles += [each.title] if each.title not in titles else []
                    if part.of in _ON_A_LINE:
                        found.lines.setdefault(place.id, []).extend(lines(part, place))
    return found


def tell_needed(kernel: "Kernel", its: Needed, heard: datetime | None) -> None:
    """Say it to the places, and wake the devices when they have to ask anew. It never stops a look.

    `heard`: every rule has seen what a device told before this moment.
    """
    try:
        if (places := places_of(kernel)) is None:
            return
        if places.needs(its.lines, its.tasks, heard) and kernel.provides(Notifications):
            kernel.resolve(Notifications).wake_apps()
    except NotImplementedError:
        return
    except Exception as exc:  # noqa: BLE001 - the rules are looked at all the same
        log_event(logger, "heinzel.places.not_needed", level=logging.WARNING, error=broke(exc))


__all__ = ["Needed", "needed", "tell_needed"]
