"""Read a named time on the person's clock for a Heinzel's schedule."""

__lazy_modules__ = ["heinzel.modules.heinzel._two_places"]

import re
from datetime import datetime, time, timedelta
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._two_places import on_the_clock, person_zone

_CLOCK: Final = re.compile(r"(\d{1,2}):(\d{2})")
_DAY_ONLY: Final = 10
"""How long a day without a time is, like 2026-12-28."""


def moment(said: str, now: datetime, *, end: bool = False) -> datetime:
    """A moment somebody names: a day and a time, a time alone (the next one), or with `end` a whole day.

    Without a zone it is on the person's clock (`_two_places`).

    Raises:
        HeinzelError: If it is none, or has passed.
    """
    zone = person_zone()
    said, here = said.strip().removeprefix("until ").strip(), now.astimezone(zone)
    if (clock := _CLOCK.fullmatch(said)) is not None and int(clock[1]) < 24 and int(clock[2]) < 60:  # noqa: PLR2004
        named = on_the_clock(datetime.combine(here.date(), time(int(clock[1]), int(clock[2]))), zone)
        return named if named > here else on_the_clock(named.replace(tzinfo=None) + timedelta(days=1), zone)
    try:
        named = datetime.fromisoformat(said)
    except ValueError:
        msg = f"“{said}” is no moment; write it like {here + timedelta(days=1):%Y-%m-%dT%H:%M}"
        raise HeinzelError(msg) from None
    if len(said) == _DAY_ONLY:
        named = named.replace(hour=23, minute=59) if end else named
    named = (named.astimezone(zone) if named.tzinfo else on_the_clock(named, zone)).replace(second=0, microsecond=0)
    if named <= here:
        msg = f"{named:%Y-%m-%dT%H:%M} has passed; it is {here:%Y-%m-%dT%H:%M} now"
        raise HeinzelError(msg)
    return named
