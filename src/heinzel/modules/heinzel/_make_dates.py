"""A calendar file, as every calendar takes it (ADR 0236).

A time is written as the moment it is (UTC), worked out in the person's time zone for that day: so 19:30 stays 19:30
across the change of summer time, and no calendar has to know the zone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._make_words",
]

import hashlib
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Final

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._make_words import clean
from heinzel.spec._model import BaseModel

MOST: Final = 200
_LINE: Final = 74


class Event(BaseModel):
    """One date."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    start: str = Field(max_length=40)
    end: str = Field(default="", max_length=40)
    place: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=4000)


def calendar_file(events: Sequence[Event], zone: tzinfo | None = None) -> tuple[bytes, list[str]]:
    """The file, and each date as it is in it, with its day of the week, for the Heinzel to compare.

    `zone`: where its times are meant, so the person's; that of this Mac if nothing is said.

    Raises:
        HeinzelError: If a time can't be read, or none is given.
    """
    if not 0 < len(events) <= MOST:
        msg = f"A calendar file needs 1 to {MOST} `events`"
        raise HeinzelError(msg)
    lines, told = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//hz//Calendar//EN", "CALSCALE:GREGORIAN"], list[str]()
    for number, event in enumerate(events):
        start, whole = _moment(event.start, zone)
        if event.end:
            end, end_whole = _moment(event.end, zone)
        else:
            end, end_whole = start + (timedelta(0) if whole else timedelta(hours=1)), whole
        if whole != end_whole or end < start:
            msg = f"“{event.title}”: its end does not fit its start"
            raise HeinzelError(msg)
        said = f"{event.title}\0{event.start}\0{event.end}\0{event.place}\0{number}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{hashlib.sha256(said.encode()).hexdigest()[:32]}@hz",
            "DTSTAMP:20260101T000000Z",
            f"SUMMARY:{_text(event.title)}",
        ]
        if whole:
            lines += [
                f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
                f"DTEND;VALUE=DATE:{end + timedelta(days=1):%Y%m%d}",
            ]
            told.append(
                f"{event.title}: {start:%A %Y-%m-%d}{f' to {end:%A %Y-%m-%d}' if end != start else ''}, all day"
            )
        else:
            lines += [
                f"{name}:{when.astimezone(UTC):%Y%m%dT%H%M%SZ}" for name, when in (("DTSTART", start), ("DTEND", end))
            ]
            told.append(f"{event.title}: {start:%A %Y-%m-%d %H:%M} to {end:%H:%M} ({start:%Z})")
        lines += [f"LOCATION:{_text(event.place)}"] if event.place else []
        lines += [f"DESCRIPTION:{_text(event.note)}"] if event.note else []
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return ("\r\n".join(_folded(line) for line in lines) + "\r\n").encode(), told


def _moment(said: str, zone: tzinfo | None) -> tuple[datetime, bool]:
    """The moment in that zone, and whether it is a whole day.

    Raises:
        HeinzelError: If it is none.
    """
    said = said.strip()
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", said):
            day = date.fromisoformat(said)
            return datetime(day.year, day.month, day.day, tzinfo=UTC), True
        when = datetime.fromisoformat(said)
    except ValueError:
        msg = f"“{said}” is no time; write it like 2027-03-26T19:30, or 2027-03-26 for a whole day"
        raise HeinzelError(msg) from None
    if when.tzinfo is not None:
        return when.astimezone(zone), False
    placed = when.replace(tzinfo=zone) if zone else when.astimezone()
    if placed.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != when:
        msg = f"There is no {when:%H:%M} on {when:%Y-%m-%d}: the clocks go forward then"
        raise HeinzelError(msg)
    return placed, False


def _text(said: str) -> str:
    said = clean(said).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return said.replace("\n", "\\n")


def _folded(line: str) -> str:
    """A line in pieces of at most 75 bytes, as the format asks, never within a letter."""
    out, piece = list[str](), ""
    for letter in line:
        if len((piece + letter).encode()) > _LINE:
            out.append(piece)
            piece = " "
        piece += letter
    return "\r\n".join([*out, piece])


__all__ = ["Event", "calendar_file"]
