"""What extending a running meeting also does for others, each behind its own switch in `[org.countdown]` (ADR 0185).

When the person extends meeting X through the countdown (any head: web, app, notification action), and

- `extend_notify_slack` is on, and the new end makes them late for their next meeting Y, hz sends one Slack direct
  message, exactly "I'm running N min late for Y.", to Y's organizer, or, when they organize Y, to Y's first
  guest who accepted and isn't them. N is the minutes past Y's start, rounded up; nothing is sent when N <= 0.
- `extend_updates_calendar` is on, hz moves X's end to the new end when they organize X, and Y's start to the new end
  when the extension runs into Y and they organize Y; Y's end stays, and Y is left alone when no time would be left.
  Only that occurrence changes, through `Calendar.update_event`; a meeting they don't organize is never touched.

Everything runs in one background thread after the extend was answered, each call waited for at most `WAIT` seconds,
so it never holds up or fails the extend. Every outcome, sent, skipped with its reason or failed, is one structured
event; a failure is also a notice. No titles reach the log, only outcomes and reasons; of an adapter's error only its
kind, since its words may hold an address or a title.
"""

__lazy_modules__ = [
    "heinzel.modules.org._outside_errors",
]

import hashlib
import logging
import math
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from heinzel import Event, EventChange, NoticeKind, Notifications
from heinzel.kernel import Kernel
from heinzel.modules.org._outside_errors import certain, maybe
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._text import clean_text

WAIT = 15.0
"""Longest hz waits for one Slack message or one calendar change, in seconds."""
TITLE_LIMIT = 80
"""Longest meeting title a message names."""

_EVENTS = get_logger("heinzel.org.countdown")


@dataclass(frozen=True)
class Extension:
    """One extend the person made: the running meeting, its new end and the calendar around now."""

    running: Event
    until: datetime
    events: list[Event]
    item: str = ""
    """The countdown object it was made on, whose display says which way the message went."""
    notify: bool = False
    """Whether a message goes out, and whether own meetings move: decided once, when the person clicked."""
    move: bool = False
    me: str = ""
    following: Event | None = None
    """The one meeting it makes the person late for, as the countdown has it; none: nobody is told."""
    left: frozenset[str] = frozenset()
    """Ids of the meetings that stay as they are, since their calendar can't be read."""


@dataclass(frozen=True)
class LateNotice:
    """The Slack message to send: to whom (an address, never logged) and the exact text."""

    to: str
    text: str


@dataclass(frozen=True)
class Move:
    """One calendar change: which occurrence (`Event.id`), what changes, and which meeting it is for the log."""

    event: str
    change: EventChange
    which: str


@dataclass(frozen=True)
class Plan:
    """What an extension leads to: a message or why none, and the calendar moves with why others were skipped."""

    notice: LateNotice | None = None
    notice_skipped: str | None = None
    moves: list[Move] = field(default_factory=list[Move])
    moves_skipped: list[str] = field(default_factory=list[str])


def late_minutes(extension: Extension, upcoming: Event) -> int:
    """Whole minutes, rounded up, by which the new end runs past `upcoming`'s start; zero or less when it doesn't."""
    return math.ceil((extension.until - upcoming.start).total_seconds() / 60)


def _title(event: Event) -> str:
    return " ".join(clean_text(event.title).split())[:TITLE_LIMIT].strip() or "(no title)"


def selves(events: Iterable[Event], email: str | None) -> frozenset[str]:
    """The person's own addresses, case-folded: their profile's work email and the organizer of what they organize."""
    found = {email.strip().casefold()} if email and email.strip() else set[str]()
    for event in events:
        if event.organized_by_user and event.organizer is not None and event.organizer.email:
            found.add(event.organizer.email.strip().casefold())
    return frozenset(found)


def recipient(upcoming: Event, me: frozenset[str]) -> tuple[str | None, str]:
    """Whom to tell about `upcoming` and why: its organizer, or the first accepted guest who isn't the person."""
    if not upcoming.organized_by_user:
        address = upcoming.organizer.email.strip() if upcoming.organizer and upcoming.organizer.email else ""
        if not address:
            return None, "the next meeting's organizer has no address"
        if address.casefold() in me:
            return None, "the next meeting's organizer is you"
        return address, "organizer"
    own = me | {upcoming.organizer.email.strip().casefold()} if upcoming.organizer and upcoming.organizer.email else me
    for guest in upcoming.attendees:
        address = (guest.email or "").strip()
        if guest.response == "accepted" and address and address.casefold() not in own:
            return address, "first accepted guest"
    return None, "nobody else accepted the next meeting you organize"


def plan(extension: Extension, *, notify: bool, move: bool, me: frozenset[str]) -> Plan:
    """What `extension` leads to under the two switches; pure, no adapter is asked."""
    upcoming = extension.following
    notice: LateNotice | None = None
    skipped: str | None = None
    if notify:
        notice, skipped = _notice(extension, upcoming, me)
    moves: list[Move] = []
    why: list[str] = []
    if move:
        moves, why = _moves(extension, upcoming)
    return Plan(notice=notice, notice_skipped=skipped, moves=moves, moves_skipped=why)


def _notice(extension: Extension, upcoming: Event | None, me: frozenset[str]) -> tuple[LateNotice | None, str | None]:
    if upcoming is None:
        return None, "no next meeting"
    late = late_minutes(extension, upcoming)
    if late <= 0:
        return None, "not late for the next meeting"
    to, why = recipient(upcoming, me)
    if to is None:
        return None, why
    # Never the running meeting's title, guests or room: who gets this need not know of it.
    text = f"I'm running {late} min late for {_title(upcoming)}."
    return LateNotice(to=to, text=text), None


def _moves(extension: Extension, upcoming: Event | None) -> tuple[list[Move], list[str]]:
    running, until = extension.running, extension.until
    moves: list[Move] = []
    why: list[str] = []
    if running.id in extension.left:
        why.append("the running meeting's calendar can't be read")
    elif not running.organized_by_user:
        why.append("you don't organize the running meeting")
    elif until <= running.end:
        why.append("the running meeting already ends at or after the new end")
    else:
        moves.append(Move(event=running.id, change=EventChange(end=until), which="running"))
    if upcoming is None or until <= upcoming.start:
        return moves, why
    if not upcoming.organized_by_user:
        why.append("you don't organize the next meeting")
    elif until >= upcoming.end:
        why.append("the next meeting would have no time left")
    else:
        moves.append(Move(event=upcoming.id, change=EventChange(start=until, end=upcoming.end), which="next"))
    return moves, why


Way = Literal["slack", "mail", "none"]
"""How the message reached the person: one way at most."""
Mail = Callable[[LateNotice], bool]
"""Send the message as a mail instead; whether it went out. Raises when it can't."""
Send = Callable[[str, str], bool | None]
"""Send `text` to the person at an address; True sent, None nobody has that address. Raises when it can't."""
Update = Callable[[str, EventChange], object]
"""Change one occurrence; raises when the calendar refuses."""
Tell = Callable[[str, str], None]
"""Show the person a notice: its title and one line."""


def carry_out(work: Plan, send: Send | None, update: Update | None, tell: Tell, mail: Mail | None = None) -> Way:
    """Do what `work` says, logging each outcome; a failure is a notice too. Never raises.

    Returns:
        Which way the message went. Slack first, and a mail only to someone Slack does not know: never both.
    """
    if work.notice_skipped is not None:
        log_event(_EVENTS, "org.countdown.extend.slack", outcome="skipped", reason=work.notice_skipped)
    way: Way = "none" if work.notice is None else _send(work.notice, send, tell, mail)
    for reason in work.moves_skipped:
        log_event(_EVENTS, "org.countdown.extend.calendar", outcome="skipped", reason=reason)
    for move in work.moves:
        _move(move, update, tell)
    return way


def _send(notice: LateNotice, send: Send | None, tell: Tell, mail: Mail | None) -> Way:
    if send is None:
        log_event(
            _EVENTS, "org.countdown.extend.slack", outcome="skipped", reason="no Slack connector can message people"
        )
        return _mail(notice, tell, mail)
    try:
        sent = send(notice.to, notice.text)
    except Exception as exc:  # noqa: BLE001 - a message never fails the extend
        log_event(_EVENTS, "org.countdown.extend.slack", level=logging.WARNING, outcome="failed", problem=broke(exc))
        # Slack may have it all the same: no mail beside it, so that nobody gets it twice.
        if certain(exc):
            _tell(tell, "Slack message not sent", "Your next meeting wasn't told you're late: Slack can't do that.")
        else:
            _tell(tell, "Slack message not confirmed", f"To your next meeting, that you're late. {maybe('Slack', exc)}")
        return "none"
    if sent is None:
        log_event(_EVENTS, "org.countdown.extend.slack", outcome="skipped", reason="the person isn't found in Slack")
        return _mail(notice, tell, mail)
    log_event(_EVENTS, "org.countdown.extend.slack", outcome="sent" if sent else "unconfirmed")
    return "slack"


def _mail(notice: LateNotice, tell: Tell, mail: Mail | None) -> Way:
    """The message as a mail, to someone Slack does not reach."""
    problem, unsure = "no mail connector can send", ""
    if mail is not None:
        try:
            if mail(notice):
                log_event(_EVENTS, "org.countdown.extend.mail", outcome="sent")
                return "mail"
            problem, unsure = "the mail wasn't confirmed", maybe("your mail")
        except Exception as exc:  # noqa: BLE001 - a message never fails the extend
            problem, unsure = broke(exc), "" if certain(exc) else maybe("your mail", exc)
    log_event(_EVENTS, "org.countdown.extend.mail", level=logging.WARNING, outcome="failed", problem=problem)
    if unsure:
        _tell(tell, "Message not confirmed", f"To your next meeting, that you're late. {unsure}")
    else:
        said = "not found in Slack, and your mail could not take it"
        _tell(tell, "Message not sent", f"Your next meeting wasn't told you're late: {said}.")
    return "none"


def _move(move: Move, update: Update | None, tell: Tell) -> None:
    if update is None:
        log_event(_EVENTS, "org.countdown.extend.calendar", outcome="skipped", reason="the calendar can't be written")
        return
    try:
        update(move.event, move.change)
    except Exception as exc:  # noqa: BLE001 - a calendar change never fails the extend
        log_event(
            _EVENTS,
            "org.countdown.extend.calendar",
            level=logging.WARNING,
            outcome="failed",
            meeting=move.which,
            problem=broke(exc),
        )
        what = "end" if move.which == "running" else "next meeting's start"
        _tell(tell, "Calendar not updated", f"The {what} may not have moved. Look in your calendar.")
        return
    log_event(_EVENTS, "org.countdown.extend.calendar", outcome="moved", meeting=move.which)


def _tell(tell: Tell, title: str, line: str) -> None:
    try:
        tell(title, line)
    except Exception:  # noqa: BLE001 - a lost notice never fails anything
        log_event(_EVENTS, "org.countdown.extend.notice", level=logging.WARNING, outcome="error")


def in_background(work: Callable[[], object]) -> threading.Thread:
    """Run `work` in a daemon thread and return it; the caller's answer never waits for it."""
    thread = threading.Thread(target=work, name="hz-meeting-extend", daemon=True)
    thread.start()
    return thread


def sender(kernel: Kernel) -> Callable[[str, str], bool | None] | None:
    """Send one line to a person through the bound chat adapter's `message_person`; None when it has none."""
    channel = kernel.self_chat()
    if channel is None or not channel.people:
        return None

    def send(to: str, text: str) -> bool | None:
        return None if channel.message_person(to, text, wait=WAIT) is None else True

    return send


def teller(kernel: Kernel) -> Callable[[str, str], None]:
    """Show a failed follow-up as a calendar notice."""

    def tell(title: str, line: str) -> None:
        if not kernel.provides(Notifications):
            return
        kernel.resolve(Notifications).emit(
            NoticeKind.CALENDAR,
            title,
            line,
            route="/",
            command="hz system config show",
            key=f"meetings-extend:{hashlib.sha256(f'{title}{line}'.encode()).hexdigest()[:16]}",
        )

    return tell
