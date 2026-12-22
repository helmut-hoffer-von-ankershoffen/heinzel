"""Where a meeting is, as one short line: the one formatter behind the Mac's notices, its menu bar and the web's Next.

Pure: no provider access, storage or clock reads. Clients only display the line; they truncate it to their width and
keep the full location for a tooltip and the accessibility label.
"""

import re
from collections.abc import Iterable
from datetime import datetime
from urllib.parse import urlsplit

from heinzel.spec._calendar import Event
from heinzel.spec._text import clean_text

PLACE_LIMIT = 120
"""The longest line served; a client cuts it further to its own width."""

_SUFFIX = re.compile(r"\s*(?:\[[^\[\]]*\]|\(\s*\d+\s*\))\s*$")
"""A trailing resource tag such as `[ZOOM Room]` or a capacity such as `(7)`."""

_WORD = re.compile(r"[^\W_]+")

_GENERIC = frozenset({"office", "home", "room", "building", "floor", "the", "and", "hq", "remote", "campus"})
"""Words of a working location's label that name no place."""

_SERVICES = (
    (("zoom.us", "zoom.com", "zoomgov.com"), "Zoom"),
    (("meet.google.com",), "Meet"),
    (("teams.microsoft.com", "teams.live.com", "teams.cloud.microsoft"), "Teams"),
    (("webex.com",), "Webex"),
)


def meeting_place(event: Event, near: Iterable[str] = ()) -> str | None:
    """`event`'s location as one short line, or its video service when it has no room; None when neither is known.

    A comma-separated list of rooms becomes the room in or nearest one of the places in `near` (the day's working
    location, then the configured city), tidied of tags and capacities, with "+N" counting the others. Any other
    location (a plain address) is kept as written.
    """
    return place_line(event.location, event.conference_url, near)


def place_line(location: str | None, video: str | None = None, near: Iterable[str] = ()) -> str | None:
    """The line for a raw `location` and a video link; see `meeting_place`."""
    text = " ".join(clean_text(location or "").split())
    if text and not _service(text):
        rooms = [part.strip() for part in text.split(",") if part.strip()]
        if len(rooms) > 1 and all(_SUFFIX.search(room) for room in rooms):
            chosen = _nearest(rooms, list(near))
            line = _tidy(rooms[chosen]) or rooms[chosen]
            extra = len(rooms) - 1
            return _cut(f"{line} +{extra}") if extra else _cut(line)
        return _cut(_tidy(text) or text)
    return _service(text) or (_service(video or "") if video else None) or ("Video call" if video else None)


def street_address(location: str | None) -> str | None:
    """`location` when it names a place one travels to, for directions; None for a link, a video service or rooms.

    A location whose every comma-separated part ends in a resource tag or a capacity (`Room-X (7) [ZOOM Room]`) is a
    booked room, not an address.
    """
    text = " ".join(clean_text(location or "").split())
    if not text or _service(text) or "://" in text or (" " not in text and "/" in text):
        return None
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if all(_SUFFIX.search(part) for part in parts):
        return None
    return _cut(text)


def is_somewhere(event: Event) -> bool:
    """Whether one goes somewhere for `event`: a booked room or any written place, not a link or a video service."""
    if event.rooms:
        return True
    text = " ".join(clean_text(event.location or "").split())
    return bool(text) and _service(text) is None and "://" not in text and not (" " not in text and "/" in text)


def near_places(events: Iterable[Event], at: datetime, home_zone: str | None = None) -> list[str]:
    """Where the user is at an aware instant: the working location's label covering it, then the city of `home_zone`.

    `home_zone` is an IANA name such as `Europe/Berlin`; its last part names the city.
    """
    found = [
        event.working_location.label
        for event in events
        if event.kind == "working_location"
        and event.working_location is not None
        and event.working_location.label
        and event.start <= at < event.end
    ]
    city = home_zone.rsplit("/", 1)[-1].replace("_", " ") if home_zone and "/" in home_zone else None
    return [*found, *([city] if city else [])]


def _tidy(room: str) -> str:
    """A room without its trailing tags and capacity: `Room-X (7) [ZOOM Room]` is `Room-X`."""
    while (stripped := _SUFFIX.sub("", room)) != room:
        room = stripped
    return room.strip(" -\u2013,")


def _words(text: str) -> list[str]:
    return [word.casefold() for word in _WORD.findall(text)]


def _nearest(rooms: list[str], near: list[str]) -> int:
    """The index of the first room that names one of `near`, in `near`'s order; the first room when none does.

    A room names a place when one of its words is a word of the place, or a short code (three letters or more) that
    starts one, as `BER` starts Berlin.
    """
    for place in near:
        wanted = [word for word in _words(place) if len(word) >= 3 and word not in _GENERIC]  # noqa: PLR2004
        for index, room in enumerate(rooms):
            words = _words(_tidy(room))
            if any(
                word == want or (len(word) >= 3 and word.isalpha() and want.startswith(word))  # noqa: PLR2004
                for word in words
                for want in wanted
            ):
                return index
    return 0


def _service(text: str) -> str | None:
    """The video service a link or a bare link-like location names, if any."""
    candidate = text.strip()
    if " " in candidate or "." not in candidate:
        return None
    host = (urlsplit(candidate if "//" in candidate else f"https://{candidate}").hostname or "").casefold()
    for domains, name in _SERVICES:
        if any(host == domain or host.endswith(f".{domain}") for domain in domains):
            return name
    return "Video call" if candidate.startswith(("https://", "http://")) else None


def _cut(line: str) -> str:
    return line if len(line) <= PLACE_LIMIT else line[: PLACE_LIMIT - 1].rstrip() + "…"
