"""Read the inbox once, through whatever provides the mail, and keep what a person would skim."""

__lazy_modules__ = [
    "heinzel.modules.mail._signs",
]

import json
import time
from collections.abc import Sequence
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, cast

from heinzel import HeinzelError, Mail, MailContent, MailMessage, NotSupportedError, Window, clean_text
from heinzel.modules.mail._models import BEGINNING, LISTED, OPENED, OPENING_SECONDS, ROOM, MailLine, NewMail
from heinzel.modules.mail._signs import sign_of
from heinzel.spec._looked_at import known_as
from heinzel.spec._text import redact_emails

if TYPE_CHECKING:
    from heinzel.spec._mail_sources import SeveralMails

INBOX = "label:INBOX"
AHEAD = timedelta(minutes=5)
"""The mailbox's clock may be ahead of this computer's: what just came is in the list too."""
SHORTER = 4
"""A mailbox that refuses the whole time because it holds too much is asked once more for the newest part of it."""


_SUBJECT = 160
_NAME = 60
_PLACE = 60
_ADDRESS = 300
_FEW = 60
"""Fewer first words than this many characters say nothing."""


def _one_line(text: str, room: int = _SUBJECT) -> str:
    """One line of it, cut: a stranger chose how long it is, and it must not take the room of the other mails."""
    text = " ".join(clean_text(text).split())
    return text if len(text) <= room else f"{text[: room - 1].rstrip()}…"


def _who(message: MailMessage) -> str:
    """The sender's name with the part of the address behind the @; an address never reaches a prompt.

    Whoever writes chooses the name, so “Your bank” stands with the place it comes from.
    """
    name = _one_line(message.sender.name or "", _NAME)
    _, at, place = clean_text(message.sender.email or message.sender.name or "").strip().rpartition("@")
    place = _one_line(place, _PLACE) if at else ""
    if name and "@" not in name:
        return f"{name} ({place})" if place else name
    return f"somebody at {place}" if place else "somebody"


one_line, who = _one_line, _who
"""For the file beside this one that opens a single mail."""


def _beginning(content: MailContent) -> str:
    """The first words people wrote, without the lines they quote."""
    own = (line for line in clean_text(content.text).splitlines() if not line.lstrip().startswith(">"))
    return _cut(" ".join(" ".join(own).split()), BEGINNING)


def _cut(text: str, room: int) -> str:
    return text if len(text) <= room else f"{text[: room - 2].rstrip()} …"


def _size(value: object) -> int:
    """The characters `value` takes in the answer an AI gets."""
    return len(redact_emails(json.dumps(value, ensure_ascii=False)))


def _that_fit(lines: list[MailLine]) -> list[MailLine]:
    """The newest of the lines that have room together, and of the first words of each what is left for them.

    Who wrote about what comes first: a mail that is only counted can't be told.
    """
    room, bare = ROOM, list[MailLine]()
    for line in lines:
        room -= _size(line.model_dump(mode="json") | {"beginning": None}) + 2
        if room < 0:
            break
        bare.append(line)
    share = min(BEGINNING, max(0, room) // max(1, sum(line.beginning is not None for line in bare)))
    return [line.model_copy(update={"beginning": _in_room(line.beginning, share)}) for line in bare]


def _in_room(text: str | None, room: int) -> str | None:
    """As much of `text` as takes no more than `room` in the answer, where a quotation mark counts twice."""
    if text is None or room < _FEW:
        return None
    kept = _cut(text, room)
    while _size(kept) - 2 > room:
        kept = _cut(text, len(kept) - max(1, _size(kept) - 2 - room))
        if len(kept) < _FEW:
            return None
    return kept


def _is_unread(message: MailMessage) -> bool:
    return "unread" in {label.casefold() for label in message.labels}


def _unread_mailboxes(found: list[MailMessage]) -> list[str]:
    """A sentence for each of several mailboxes that could not be read, while others were (`Gathered.failures`)."""
    failures = getattr(found, "failures", [])
    return [f"{_one_line(each.source)} could not be read: {_one_line(each.reason)}" for each in failures]


def _found(mail: Mail, hours: int, now: datetime) -> tuple[list[MailMessage], datetime, list[str]]:
    """The mails, since when, and what is missing.

    Raises:
        HeinzelError: If the mailbox can't be read, not even the newest part.
    """
    since = now - timedelta(hours=hours)
    try:
        found = mail.messages(INBOX, Window(since=since, until=now + AHEAD))
        return found, since, _unread_mailboxes(found)
    except HeinzelError as exc:
        newest = now - timedelta(hours=hours) / SHORTER
        try:
            found = mail.messages(INBOX, Window(since=newest, until=now + AHEAD))
        except HeinzelError:
            raise exc from None
        part = f"Only the newest part of the {hours} hours was read: {_one_line(str(exc), BEGINNING)}"
        return found, newest, [part, *_unread_mailboxes(found)]


def _opened(mail: Mail, shown: list[MailMessage]) -> tuple[dict[str, MailContent], int]:
    """Up to `OPENED` of the mails with their text, by id, and how many of these could not be opened.

    What the person has not seen says more to them than what they have; within both the newest first.
    """
    wanted = [message.id for message in sorted(shown, key=lambda message: not _is_unread(message))[:OPENED]]
    try:
        found = cast("SeveralMails", mail).read_several(wanted, OPENING_SECONDS) if wanted else []
        opened = {content.message.id: content for content in found}
    except (NotSupportedError, AttributeError):  # this mailbox, or an hz still in memory, knows only one at a time
        opened = _one_by_one(mail, wanted)
    except HeinzelError:
        opened = {}
    return opened, sum(message not in opened for message in wanted)


def _one_by_one(mail: Mail, wanted: Sequence[str]) -> dict[str, MailContent]:
    opened: dict[str, MailContent] = {}
    end = time.monotonic() + OPENING_SECONDS
    for message in wanted:
        if time.monotonic() > end:
            break
        try:
            opened[message] = mail.read(message)
        except HeinzelError:
            continue  # too large, or moved meanwhile
    return opened


def read_new(mail: Mail, hours: int, now: datetime, zone: tzinfo | None = None) -> NewMail:
    """What came into the inbox within `hours`: every mail counted, the newest listed, the first of these opened.

    `zone`: of the person's clock (ADR 0251); None for that of this computer.

    Raises:
        HeinzelError: If the mailbox can't be read.
    """
    found, since, warnings = _found(mail, hours, now)
    found.sort(key=lambda message: message.received_at, reverse=True)
    shown = found[:LISTED]
    opened, closed = _opened(mail, shown)
    if closed:
        said = "1 mail was" if closed == 1 else f"{closed} mails were"
        warnings.append(f"{said} not opened; sender and subject are listed.")
    lines = [
        MailLine(
            mail=sign_of(message.id),
            sender=_who(message),
            subject=_one_line(message.subject),
            received_at=message.received_at.astimezone(zone),
            day=f"{message.received_at.astimezone(zone):%A, %d %B}",
            unread=_is_unread(message),
            others=max(0, len(message.recipients) - 1),
            mailing_list=(content := opened.get(message.id)) is not None and "list-id" in content.headers,
            beginning=_beginning(content) if content is not None else None,
            url=message.url if message.url is None or len(message.url) <= _ADDRESS else None,
            account=getattr(message, "account", None),  # none of an hz that updates itself and still has the old one
        )
        for message in shown
    ]
    for line, message in zip(lines, shown, strict=True):
        known_as(line, message.id)
    lines = _that_fit(lines)
    return NewMail(
        warnings=warnings,
        since=since.astimezone(zone),
        covers=(
            f"Your inbox from {since.astimezone(zone):%A, %d %B, %H:%M} to now, {now.astimezone(zone):%A, %H:%M}. "
            "Whether mail came before is not known."
        ),
        left_out=len(found) - len(lines),
        unread=sum(_is_unread(message) for message in found),
        mails=lines,
    )
