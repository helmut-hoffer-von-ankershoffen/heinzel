"""Each calendar entry once, however many of the selected calendars hold a copy of it.

Google returns a meeting once for every calendar it is on: the user's own, a team calendar, a colleague's calendar
shared with them. Every surface (the week, Today, the menu bar, Next, the countdown, conflicts) reads through
`merge_copies`, so they all show it once.

Two copies are one entry when they share the iCalendar UID and the occurrence's start (the series' own start for an
occurrence of a recurring entry, else its start); without a UID, when they share the connector's id and that start.
Two entries that only share a title and a time stay two. The copy from the user's own calendar wins, then one they are
invited to; fields it lacks come from the other copies. A working location says where someone works: only the one in
the user's own calendar is theirs, so one from another person's calendar is left out.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from heinzel import Event

_FILLED = (
    "organizer",
    "attendees",
    "conference_id",
    "conference_url",
    "url",
    "location",
    "response",
    "rooms",
    "description",
    "working_location",
    "color",
    "color_label",
)
"""Fields the kept copy takes from another copy when it has none."""

type Copy = tuple[str | None, bool, Event]
"""One copy of an entry: the calendar it came from (none for a single-calendar read), whether that calendar is the
user's own (primary) one, and the entry."""


def copy_key(event: Event) -> tuple[str, str, datetime]:
    """What names one occurrence in every calendar: its UID, else its id, and the occurrence's start in UTC."""
    when = (event.original_start or event.start).astimezone(UTC)
    return ("uid", event.ical_uid, when) if event.ical_uid else ("id", event.id, when)


def _rank(copy: Copy, order: int) -> tuple[bool, bool, bool, int]:
    """Lower is better: the user's own calendar, then a copy they are invited to or organize, then the first read."""
    _, primary, event = copy
    return (not primary, event.response is None, not event.organized_by_user, order)


def _combined(copies: list[Copy]) -> Copy:
    """The best copy, with what it lacks from the others; private if any copy is."""
    ranked = [copy for _, copy in sorted(enumerate(copies), key=lambda pair: _rank(pair[1], pair[0]))]
    source, primary, best = ranked[0]
    others = [event for _, _, event in ranked[1:]]
    if not others:
        return ranked[0]
    update: dict[str, Any] = {}
    for field in _FILLED:
        if getattr(best, field):
            continue
        found = next((getattr(other, field) for other in others if getattr(other, field)), None)
        if found:
            update[field] = found
    if best.kind == "default":
        kind = next((other.kind for other in others if other.kind != "default"), None)
        if kind is not None:
            update["kind"] = kind
    if not best.private and any(other.private for other in others):
        update["private"] = True
    if not update:
        return ranked[0]
    data = best.model_dump() | update | {"ical_uid": best.ical_uid, "original_start": best.original_start}
    return source, primary, Event.model_validate(data)


def merge_copies(copies: Iterable[Copy], *, own: bool | None = None) -> list[tuple[str | None, Event]]:
    """Each entry once with the calendar its kept copy came from, in the order first read.

    `own` says whether the connector names the user's own calendar (also when it is switched off); by default,
    whether a copy comes from it. A working location from any other calendar is then dropped.
    """
    read = list(copies)
    if own is None:
        own = any(primary for _, primary, _ in read)
    groups: dict[tuple[str, str, datetime], list[Copy]] = {}
    for copy in read:
        _, primary, event = copy
        if own and not primary and event.kind == "working_location":
            continue
        groups.setdefault(copy_key(event), []).append(copy)
    merged = (_combined(group) for group in groups.values())
    return [(source, event) for source, _, event in merged]


__all__ = ["Copy", "copy_key", "merge_copies"]
