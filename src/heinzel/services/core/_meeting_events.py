"""What an event of the calendar is for the meeting display: a meeting, a plan of mine, a block without others."""

import re
from datetime import timedelta

from heinzel.spec._calendar import Event
from heinzel.spec._text import clean_text

TEXT_LIMIT = 120

AS_OF = " \u00b7 as of "
"""Between a title and the time its calendar was read, while that can't be read; the apps know it too."""
_AGE = re.compile(r"as of (?:\w+ )?\d\d:\d\d")

PRIVATE_TITLE = "Private meeting"
"""What a notification calls a meeting the calendar marks private: it stands on a locked or shared screen."""

COUNTED_KINDS = frozenset({"default", "from_gmail"})
"""Event kinds that are meetings; focus time, out of office, working location, tasks and birthdays are not."""

DAY = timedelta(days=1)
"""An entry this long or longer is a day block (time off, a hackathon week), never a meeting."""


def is_meeting(event: Event) -> bool:
    """Whether an event is a meeting the countdown, the agenda and the meeting cards count.

    Not an all-day entry or one that lasts a whole day or longer (a 00:00 to 00:00 block), not a kind that is no
    meeting, not cancelled or declined, not shown as free, and not someone else's entry the user isn't invited to (an
    organizer who is not the user, and no answer of the user's: a colleague's shared calendar or a synced block).
    """
    span = event.end - event.start
    foreign = event.response is None and not event.organized_by_user and event.organizer is not None
    return (
        not event.all_day
        and event.kind in COUNTED_KINDS
        and event.status.casefold() not in {"cancelled", "canceled"}
        and event.response != "declined"
        and not event.free
        and not foreign
        and timedelta(0) < span < DAY
    )


def titled(event: Event) -> bool:
    """Whether an event may be the Mac menu bar title's meeting: a meeting the user said yes to or holds himself.

    `is_meeting`, and neither tentative nor still unanswered.
    """
    return is_meeting(event) and event.response not in {"tentative", "pending"}


def unanswered(event: Event | None) -> bool:
    return event is not None and event.response == "pending"


def has_others(event: Event | None) -> bool:
    """Whether someone besides the user takes part: an organizer who is not the user, or another attendee.

    A connector may list the organizer apart from the attendees (Google does when the organizer is no guest), so an
    invitation whose only listed guest is the user still has its organizer waiting. `response` is set exactly when
    the user is one of the attendees.
    """
    if event is None:
        return False
    if event.organizer is not None and not event.organized_by_user:
        return True
    return len(event.attendees) > (event.response is not None)


def line(text: str) -> str:
    return " ".join(clean_text(text).split())[:TEXT_LIMIT]


def title_of(event: Event) -> str:
    return line(event.title) or "(no title)"


def age_in(line: str | None) -> str | None:
    """The "as of 09:40" a title ends with or a place line begins with; a title that says "as of March" has none."""
    parts = (line or "").split(" \u00b7 ")
    return next((part for part in (parts[0], parts[-1]) if _AGE.fullmatch(part)), None)


def without_age(title: str) -> str:
    """The title as the calendar has it."""
    age = age_in(title)
    return title if age is None else title.removesuffix(f" \u00b7 {age}")


def link_of(event: Event) -> str | None:
    url = event.conference_url
    return url if url and url.startswith("https://") else None


def people(event: Event | None) -> int:
    """How many others take part, as far as the calendar says: not the person, nobody who declined."""
    if event is None or not has_others(event):
        return 0
    coming = [guest for guest in event.attendees if guest.response != "declined"]
    me = event.response is not None or (event.organized_by_user and _lists_me(event))
    return max(1, len(coming) - me)


def _lists_me(event: Event) -> bool:
    mine = ((event.organizer.email if event.organizer else None) or "").casefold()
    return bool(mine) and any((guest.email or "").casefold() == mine for guest in event.attendees)


def meetings(events: list[Event]) -> list[Event]:
    """The events that count as meetings, by start: no all-day, declined or cancelled ones, no focus time or tasks."""
    return sorted((event for event in events if is_meeting(event)), key=lambda event: (event.start, event.id))
