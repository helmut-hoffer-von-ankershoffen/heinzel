"""What is known of the calendars for the reminders and the cards: the countdown's own read, old parts included."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_old",
]

from datetime import UTC, datetime

from heinzel.modules.org._attention_old import read_at
from heinzel.modules.org._steady import LastGood
from heinzel.services.core._attention import CalendarEvents
from heinzel.services.core._meeting_events import is_meeting
from heinzel.services.core._reminder_look import Around, Blind

FRIDAY = 4


def around(found: CalendarEvents, last: LastGood, now: datetime, hours: tuple[int, int]) -> Around:
    """`found` as the reminders take it; `now` in the person's zone and their working `hours` say whether they work."""
    clock = read_at(found)
    blind = None
    if found.unread is not None and found.unread.since is not None and clock is not None:
        since = datetime.fromtimestamp(found.unread.since, UTC)
        working = now.weekday() <= FRIDAY and hours[0] <= now.hour < hours[1]
        blind = Blind(since, clock, every=found.unread.every, working=working)
    return Around(
        found.provider or "",
        [event for event in found.events if is_meeting(event)],
        last.sources(),
        complete=found.complete,
        old=found.kept,
        blind=blind,
        everything=found.events,
    )
