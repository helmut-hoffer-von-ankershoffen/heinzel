"""The meeting you have not answered yet, for the agenda and the menu bar title.

A file of its own, so that the agenda does not depend on the whole countdown planning; no published hz has loaded it
(ADR 0180).
"""

from datetime import datetime, timedelta

from heinzel.services.core._meeting_events import is_meeting, titled
from heinzel.spec._calendar import Event

MISSED = timedelta(minutes=5)
"""How long after its start a meeting nobody joined counts as just begun."""


def unsettled(events: list[Event], now: datetime, before: datetime | None = None) -> Event | None:
    """The first meeting you have not answered or said maybe to, coming up or just begun, starting by `before`.

    Raises:
        ValueError: If now is not timezone-aware.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        msg = "now must have a timezone"
        raise ValueError(msg)
    found = [
        event
        for event in events
        if is_meeting(event)
        and not titled(event)
        and event.start > now - MISSED
        and event.end > now
        and (before is None or event.start <= before)
    ]
    return min(found, key=lambda event: (event.start, event.end, event.id), default=None)
