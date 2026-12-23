"""What is known of the calendars for the reminders and the cards: the countdown's own read, old parts included."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_old",
]

import socket
from datetime import UTC, datetime, timedelta

from heinzel.modules.org._attention_old import read_at, read_since
from heinzel.modules.org._reminder_looks import Outages
from heinzel.modules.org._steady import LastGood
from heinzel.services.core._attention import CalendarEvents
from heinzel.services.core._meeting_events import is_meeting
from heinzel.services.core._reminder_look import Around, Blind

FRIDAY = 4


def online() -> bool:
    """Whether this computer has a way out to the internet; asks its own routes only and sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way:
            way.connect(("192.0.2.1", 9))  # an address for documentation: nobody has it
    except OSError:
        return False
    return True


def around(found: CalendarEvents, last: LastGood, now: datetime, hours: tuple[int, int], outages: Outages) -> Around:
    """`found` as the reminders take it; `now` in the person's zone and their working `hours` say whether they work."""
    since, clock, unread = read_since(found), read_at(found), found.unread
    blind = None
    if unread is None or since is None or clock is None:  # all can be read, or nothing is known of the others any more
        outages.over()
    else:
        outage = outages.in_vain(datetime.fromtimestamp(since, UTC), now, online=online())
        working = now.weekday() <= FRIDAY and hours[0] <= now.hour < hours[1]
        asked = timedelta(seconds=outage.asked)
        blind = Blind(outage.since, clock, every=unread.every, working=working, asked=asked)
    return Around(
        found.provider or "",
        [event for event in found.events if is_meeting(event)],
        last.sources(),
        complete=found.complete,
        old=found.kept,
        blind=blind,
        unread=None if unread is None else (unread.since, unread.every),
        everything=found.events,
    )
