"""Read the inbox once, through whatever provides the mail, and keep what a person would skim."""

from datetime import datetime, timedelta

from heinzel import HeinzelError, Mail, MailContent, MailMessage, Window, clean_text
from heinzel.modules.mail._models import BEGINNING, LISTED, OPENED, MailLine, NewMail

INBOX = "label:INBOX"
AHEAD = timedelta(minutes=5)
"""The mailbox's clock may be ahead of this computer's: what just came is in the list too."""
SHORTER = 4
"""A mailbox that refuses the whole time because it holds too much is asked once more for the newest part of it."""


def _one_line(text: str) -> str:
    return " ".join(clean_text(text).split())


def _who(message: MailMessage) -> str:
    """The sender's name, or the part of the address behind the @: an address never reaches a prompt."""
    name = _one_line(message.sender.name or "")
    if name and "@" not in name:
        return name
    _, at, place = _one_line(message.sender.email or name).rpartition("@")
    return f"somebody at {place}" if at and place else "somebody"


def _beginning(content: MailContent) -> str:
    """The first words people wrote, without the lines they quote."""
    own = (line for line in clean_text(content.text).splitlines() if not line.lstrip().startswith(">"))
    text = " ".join(" ".join(own).split())
    return text if len(text) <= BEGINNING else f"{text[: BEGINNING - 2].rstrip()} …"


def _is_unread(message: MailMessage) -> bool:
    return "unread" in {label.casefold() for label in message.labels}


def _found(mail: Mail, hours: int, now: datetime) -> tuple[list[MailMessage], datetime, str | None]:
    """The mails, since when, and what is missing.

    Raises:
        HeinzelError: If the mailbox can't be read, not even the newest part.
    """
    since = now - timedelta(hours=hours)
    try:
        return mail.messages(INBOX, Window(since=since, until=now + AHEAD)), since, None
    except HeinzelError as exc:
        newest = now - timedelta(hours=hours) / SHORTER
        try:
            found = mail.messages(INBOX, Window(since=newest, until=now + AHEAD))
        except HeinzelError:
            raise exc from None
        return found, newest, f"Only the newest part of the {hours} hours was read: {_one_line(str(exc))}"


def read_new(mail: Mail, hours: int, now: datetime) -> NewMail:
    """What came into the inbox within `hours`: every mail counted, the newest listed, the first of these opened.

    Raises:
        HeinzelError: If the mailbox can't be read.
    """
    found, since, problem = _found(mail, hours, now)
    found.sort(key=lambda message: message.received_at, reverse=True)
    shown = found[:LISTED]
    # What the person has not seen says more to them than what they have; within both the newest first.
    to_open = {message.id for message in sorted(shown, key=lambda message: not _is_unread(message))[:OPENED]}
    lines: list[MailLine] = []
    closed = 0
    for message in shown:
        content = None
        if message.id in to_open:
            try:
                content = mail.read(message.id)
            except HeinzelError:
                closed += 1  # too large, or moved meanwhile: its sender and subject are there all the same
        lines.append(
            MailLine(
                sender=_who(message),
                subject=_one_line(message.subject),
                received_at=message.received_at,
                unread=_is_unread(message),
                others=max(0, len(message.recipients) - 1),
                mailing_list=content is not None and "list-id" in content.headers,
                beginning=_beginning(content) if content is not None else None,
                url=message.url,
            )
        )
    if closed:
        said = "1 mail could not be opened" if closed == 1 else f"{closed} mails could not be opened"
        problem = (
            f"{problem} {said}; sender and subject are listed."
            if problem
            else f"{said}; sender and subject are listed."
        )
    return NewMail(
        mails=lines,
        since=since,
        left_out=len(found) - len(shown),
        unread=sum(_is_unread(message) for message in found),
        problem=problem,
    )
