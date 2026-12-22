"""What hz logs and says when the mail, the chat or the calendar refuses or breaks: never the error's own words.

Such an error can hold an address, a title or a whole answer of the vendor. A log gets its kind, the person a
sentence of hz's own (ADR 0191).
"""

import logging
from typing import Literal

from heinzel import HeinzelError
from heinzel.services.core._logging import get_logger, log_event

Service = Literal["Slack", "your mail", "your calendar"]
"""Who was asked, as the person knows it."""

_EVENTS = get_logger("heinzel.org.countdown")


def kind(error: Exception) -> str:
    """The kind of error, for a log."""
    return type(error).__name__


def why(service: Service, error: Exception) -> str:
    """What happened, for the end of a sentence in a notice."""
    return f"{service} {'refused it or did not answer' if isinstance(error, HeinzelError) else 'broke off'}"


def not_done(service: Service, error: Exception) -> str:
    """What the card says when `service` did not do what the person approved or answered; the log gets the kind."""
    log_event(_EVENTS, "org.countdown.write", level=logging.WARNING, outcome="failed", to=service, problem=kind(error))
    said = why(service, error)
    if isinstance(error, HeinzelError):
        return f"Not done: {said}. Check its connection, then try again."
    return f"Not confirmed: {said}. Look whether it went out before you try again."
