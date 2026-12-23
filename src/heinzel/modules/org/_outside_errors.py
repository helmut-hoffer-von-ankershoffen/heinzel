"""What hz says and logs when the mail, the chat or the calendar refuses, breaks or does not answer.

Two things are told apart. Before a message was handed over it certainly did not go out: "Not done", and it can be sent
again. From then on nobody knows what an error means: it may have gone out, so the card says where to look, and the
message does not come back to be sent by one more click.

An error's own words may hold an address, a title or a whole answer of the vendor. A log gets its kind and where
(`broke`); the person gets a sentence of hz's own, and the connector's warning to look first, if it gave one (ADR 0191).
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from heinzel import HeinzelError, Mail, MailDraft, NotSupportedError
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._text import clean_text

Service = Literal["Slack", "your mail", "your calendar"]
"""Who was asked, as the person knows it."""

MAYBE: dict[Service, str] = {
    "Slack": "It may have been sent. Look in Slack before you send it again.",
    "your mail": "It may have been sent. Look in Sent before you send it again.",
    "your calendar": "Your answer may have gone out. Look in your calendar before you answer again.",
}
NOT_KEPT = "Not done: hz could not save it, and nothing was sent. Try again in a moment."
_WARNS = re.compile(r"\b(may have|look in|look before)\b", re.IGNORECASE)
_PRIVATE = re.compile(r"[@\"“”„()<>]|://|(?<!\w)'|'(?!\w)")
"""What a sentence of hz's or a connector's own never needs, and a title, an address or a quoted answer brings along."""
_LONGEST = 160

_EVENTS = get_logger("heinzel.org.countdown")


class NotSentError(HeinzelError):
    """It failed before anything was handed over: nothing went out."""


class UnsureError(HeinzelError):
    """It was handed over, and nobody knows whether it went out."""

    code = "unsure"


def posted(mail: Mail, to: list[str], subject: str, text: str) -> str:
    """Send one message; the sent message's id.

    Raises:
        NotSentError: If it failed before it was handed over; any other error may come after that.
    """
    if not to:
        raise NotSentError
    try:
        drafted = mail.create_draft(MailDraft(to=to, subject=subject, text=text))
    except Exception as exc:
        raise NotSentError from exc
    return mail.send_draft(drafted.id, drafted.content.message.id).id


def certain(error: Exception) -> bool:
    """Whether nothing went out for certain; whatever isn't known to be that is not."""
    return isinstance(error, NotSentError | NotSupportedError)


def warning(error: Exception) -> str:
    """The connector's own warning that it may have happened, sentence by sentence; nothing else of what it says."""
    if not isinstance(error, HeinzelError):
        return ""
    parts = re.split(r"(?<=[.!?;])\s+", " ".join(clean_text(str(error)).split()))
    kept = [part for part in parts if _WARNS.search(part) and not _PRIVATE.search(part) and len(part) <= _LONGEST]
    return " ".join(part[0].upper() + part[1:] for part in kept)


def maybe(service: Service, error: Exception | None = None) -> str:
    """What the person reads when nobody knows whether it went out."""
    return " ".join(filter(None, (MAYBE[service], "" if error is None else warning(error))))


@dataclass(frozen=True)
class Outcome:
    """What became of a write."""

    done: bool | None
    """Whether it was confirmed; None when nobody knows."""
    said: str = ""
    """What the person reads when it was not."""


def tried(service: Service, write: Callable[[], bool]) -> Outcome:
    """Run `write`, which says whether the service confirmed it. Never raises; the log gets the kind of error."""
    try:
        return Outcome(done=True) if write() else Outcome(None, maybe(service))
    except Exception as exc:  # noqa: BLE001 - a write that broke off holds back no second one
        name = "org.countdown.write"
        log_event(_EVENTS, name, level=logging.WARNING, outcome="failed", to=service, problem=broke(exc))
        if certain(exc):
            said = f"Not done: {service} could not take it. Check its connection, then try again."
            return Outcome(done=False, said=said)
        return Outcome(None, maybe(service, exc))
