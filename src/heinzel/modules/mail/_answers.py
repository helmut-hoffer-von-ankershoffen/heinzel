"""One mail in full, and the answer to it: written by a Heinzel, sent as it stood on its card (ADR 0197).

A mail goes by a short sign hz makes of its id. It is looked up here, among the mails of the last days, so that no word
a Heinzel has read can leave hz in the name of a mail.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.mail._service",
    "heinzel.modules.mail._signs",
]

import re
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, tzinfo
from typing import Final

from heinzel import HeinzelError, Mail, MailContent, MailDraft, MailMessage, Window, clean_text
from heinzel.modules.mail._models import MAX_ADDRESSES, MAX_HOURS, OneMail, SentAnswer, WhomToAnswer
from heinzel.modules.mail._service import AHEAD, INBOX, one_line, who
from heinzel.modules.mail._signs import known_as, sign_of
from heinzel.spec._in_sent import InSent, SentLine
from heinzel.spec._outcomes import UnknownOutcomeError, nobody_knows

_WHOLE: Final = 16_000
"""Characters of one mail a Heinzel gets; its AI is handed 20,000 of one answer."""
_NOBODY: Final = re.compile(r"(?:no|not|do[-_.]?not)[-_.]?reply\b|mailer-daemon\b|postmaster\b", re.IGNORECASE)
"""How an address begins behind which nobody reads."""
_ADDRESS: Final = 400
"""Longer than any address a mail can go to."""
_CLOCKS: Final = timedelta(minutes=5)
"""The mailbox's clock may be behind this computer's."""
SENT: Final = "in:sent"
_BESIDE: Final = "x-request-id"
"""The header beside the Message-ID that has hz's mark, too. Others write one as well, so only its value counts."""
_SEARCHED: Final = 40
"""The mails of a Sent folder that are opened for hz's mark; those to the same addresses first."""
_SHOWN: Final = 10
"""The ones a person is shown when hz did not find it."""


def _id_of(mail: Mail, sign: str, now: datetime) -> str:
    """The id of a mail that came lately.

    Raises:
        HeinzelError: If no such mail came, or the mailbox can't be read.
    """
    if (known := known_as(sign)) is not None:
        return known
    came = mail.messages(INBOX, Window(since=now - timedelta(hours=MAX_HOURS), until=now + AHEAD))
    if found := next((each.id for each in came if sign_of(each.id) == sign), None):
        return found
    msg = f"No mail {clean_text(sign)[:40]} came in the last {MAX_HOURS // 24} days; `hz mail new` lists them"
    raise HeinzelError(msg)


def show_mail(mail: Mail, sign: str, now: datetime, zone: tzinfo | None = None) -> OneMail:
    """The mail behind `sign` with its whole text; its day is on the clock of `zone`, else on this computer's.

    Raises:
        HeinzelError: If there is none, or it can't be read.
    """
    content = mail.read(_id_of(mail, sign, now))
    text = clean_text(content.text).strip()
    return OneMail(
        mail=sign,
        sender=who(content.message),
        subject=one_line(content.message.subject),
        received_at=content.message.received_at.astimezone(zone),
        day=f"{content.message.received_at.astimezone(zone):%A, %d %B}",
        text=text[:_WHOLE],
        cut=len(text) > _WHOLE,
    )


def whom_to_answer(mail: Mail, sign: str, now: datetime, mailboxes: Sequence[str] = ()) -> WhomToAnswer:
    """Whom an answer to the mail behind `sign` goes to, about what, and from which of the person's `mailboxes`.

    Raises:
        HeinzelError: If there is no such mail, or nobody to answer.
    """
    return _whom(mail.read(_id_of(mail, sign, now)).message, mailboxes)


def _whom(message: MailMessage, mailboxes: Sequence[str]) -> WhomToAnswer:
    """The same for a mail that is read.

    Raises:
        HeinzelError: If nobody can be answered.
    """
    named = getattr(message, "answers_to", None) or [message.sender]
    to = list(dict.fromkeys(each.email.strip() for each in named if each.email and each.email.strip()))
    if not to:
        msg = "This mail names no address, so nobody can be answered"
        raise HeinzelError(msg)
    if len(to) > MAX_ADDRESSES:
        msg = f"This mail asks for an answer to more than {MAX_ADDRESSES} addresses, so hz writes none"
        raise HeinzelError(msg)
    if any(_NOBODY.match(each) for each in to):
        msg = "This mail came from an address nobody reads, so an answer would reach nobody"
        raise HeinzelError(msg)
    try:
        MailDraft(to=to, text="?", reply_to=message.id)
    except ValueError:  # its words hold the address
        msg = "This mail names an address hz can't write to, so nobody can be answered"
        raise HeinzelError(msg) from None
    head, colon, _ = message.id.partition(":")
    return WhomToAnswer(
        message=message.id,
        to=to,
        subject=_answered(message),
        note=_elsewhere(message, to),
        mailbox=head if colon and head in mailboxes else next(iter(mailboxes), ""),
        account=next(iter(_accounts(message)), ""),
    )


def _accounts(message: MailMessage) -> list[str]:
    """What the mailbox a mail is in is called: its address, then the name its person gave it."""
    own = getattr(message, "mailbox", None)
    named = (own.email if own is not None else None, getattr(message, "account", None))
    return [one_line(each, _ADDRESS) for each in named if each and each.strip()]


def _elsewhere(message: MailMessage, to: list[str]) -> str:
    """What is said of the addresses: that an answer goes to others than the sender, and letters that may mislead.

    Whoever wrote the mail chose all of it, so a name stands in quotes and is never taken for an address.
    """
    address, name = (
        one_line(message.sender.email or "", _ADDRESS),
        one_line(message.sender.name or "").replace("”", "'"),
    )
    others = [each for each in to if each.lower() != address.lower()]
    said = list[str]()
    if others and len(others) < len(to):
        said.append(f"Goes to {' and '.join(others)} too, not to the sender alone. The mail asks for it.")
    elif others:
        sender = f" {address}" if address else f", who gives no address and the name “{name}”" if name else ""
        said.append(f"Goes to {' and '.join(others)}, not to the sender{sender}. The mail asks for it.")
    named = [*to, address] if others else to
    odd = [each for each in dict.fromkeys(named) if not each.isascii()]
    if odd:
        said.append(f"Look closely, these letters can look like others: {', '.join(map(_spelt, odd))}.")
    return " ".join(said)


def _spelt(address: str) -> str:
    """An address with every letter outside ASCII named by its number."""
    return "".join(each if each.isascii() else f"⟨U+{ord(each):04X}⟩" for each in address)


def _answered(message: MailMessage) -> str:
    subject = one_line(message.subject)
    return subject if subject.casefold().startswith(("re:", "aw:")) else f"Re: {subject}".strip()


def _same(text: str) -> str:
    """A text as a mailbox gives it back: line ends and the last empty lines are its own."""
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def _addresses(named: Iterable[str]) -> list[str]:
    return sorted(each.strip().lower() for each in named)


def sent_answer(mail: Mail, wanted: WhomToAnswer, text: str, mark: str, mailboxes: Sequence[str]) -> SentAnswer:
    """Send exactly this text as the answer that was `wanted`: to its addresses, from its mailbox.

    The mailbox keeps it as a draft first. Only when that holds what the person saw, it is sent. By its `mark` hz finds
    it again.

    Raises:
        HeinzelError: If the mail or the mailbox is another one now, or the mailbox made something else of it or
            refuses; then nothing was sent.
        UnknownOutcomeError: If the mailbox had it to send and did not say what became of it.
    """
    answered = mail.read(wanted.message).message
    found = _whom(answered, mailboxes)
    if found.mailbox != wanted.mailbox or (wanted.account and wanted.account not in _accounts(answered)):
        msg = "Your mail is read from another mailbox now than the one on this card, so nothing was sent"
        raise HeinzelError(msg)
    if _addresses(found.to) != _addresses(wanted.to) or found.subject != wanted.subject:
        msg = "hz finds another mail now than the one this answers, so nothing was sent"
        raise HeinzelError(msg)
    draft = MailDraft(to=wanted.to, subject=wanted.subject, text=text, reply_to=wanted.message, mark=mark)
    drafted = mail.create_draft(draft)
    held = drafted.content
    if not _is_it(held, wanted.to, wanted.subject, text):
        msg = "Your mailbox made something else of this answer, so nothing was sent. It lies among your drafts there"
        raise HeinzelError(msg)
    try:
        url = getattr(mail.send_draft(drafted.id, held.message.id), "url", None)
    except Exception as exc:
        # From here on it may be on its way, whatever went wrong. Only a draft that still lies there was not sent, and
        # not even that is sure when the mailbox itself says that it may have happened.
        if nobody_knows(exc) or not _still_a_draft(mail, drafted.id):
            msg = "Your mailbox did not say whether this answer was sent"
            raise UnknownOutcomeError(msg) from exc
        msg = "Your mailbox did not send this answer. It lies among your drafts there"
        raise HeinzelError(msg) from exc
    return SentAnswer(to=wanted.to, subject=wanted.subject, url=url)


def _is_it(content: MailContent, to: list[str], subject: str, text: str) -> bool:
    """Whether a mail in the mailbox is this answer."""
    message = content.message
    goes_to = _addresses(each.email or "" for each in message.recipients)
    return goes_to == _addresses(to) and message.subject == subject and _same(content.text) == _same(text)


def _still_a_draft(mail: Mail, draft: str) -> bool:
    try:
        return mail.draft(draft).id == draft
    except Exception:  # noqa: BLE001 - who can't look does not know
        return False


def look_in_sent(mail: Mail, wanted: WhomToAnswer, mark: str, pressed: datetime, now: datetime) -> InSent:
    """Look whether an answer lies in the folder the mail service itself marks as Sent, by hz's own `mark` alone.

    Nothing else is a proof: when it is not there, the person gets what went out since it was pressed.

    Raises:
        HeinzelError: If the mailbox, or one of several, can't be read.
    """
    listed = mail.messages(SENT, Window(since=pressed - _CLOCKS, until=now + AHEAD))
    sent = [each for each in listed if getattr(each, "sent", None) is True]
    to = _addresses(wanted.to)
    likely = sorted(sent, key=lambda each: _addresses(whom.email or "" for whom in each.recipients) != to)
    if any(_has(mail.read(each.id), mark) for each in likely[:_SEARCHED]):
        return InSent(found=True, sees=True)
    if failures := getattr(listed, "failures", []):
        msg = f"{one_line(failures[0].source)} could not be read now, so hz can't tell what was sent"
        raise HeinzelError(msg)
    since = sorted(likely[:_SHOWN], key=lambda each: each.received_at)
    return InSent(
        sees=bool(sent) or _knows_sent(mail, wanted.message), since=[*map(_line, since)], more=len(sent) - len(since)
    )


def _has(content: MailContent, mark: str) -> bool:
    """Whether hz put its mark on this mail: in the Message-ID, or in a header beside it where a server changed that."""
    return content.headers.get(_BESIDE) == mark or content.headers.get("message-id", "").strip().startswith(f"<{mark}@")


def _knows_sent(mail: Mail, message: str) -> bool:
    """Whether the mailbox tells of a mail if it was sent; one that can't says so of every mail."""
    try:
        return getattr(mail.read(message).message, "sent", None) is not None
    except HeinzelError:  # the mail that was answered is gone; nothing can be said without it
        return False


def _line(message: MailMessage) -> SentLine:
    whom = [one_line(each.name or each.email or "", _ADDRESS) for each in message.recipients[:MAX_ADDRESSES]]
    return SentLine(whom=[each for each in whom if each], subject=one_line(message.subject), at=message.received_at)


__all__ = ["look_in_sent", "sent_answer", "show_mail", "whom_to_answer"]
