"""Carry out what an extend also does for others, off the caller's thread (ADR 0185)."""

__lazy_modules__ = [
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._extend_settings",
]

import logging
from collections.abc import Callable
from dataclasses import dataclass

from heinzel import EventChange, Kernel
from heinzel.modules.org._attention_service import went
from heinzel.modules.org._extend_followup import (
    WAIT,
    Extension,
    LateNotice,
    Update,
    carry_out,
    plan,
    selves,
    sender,
    teller,
)
from heinzel.modules.org._extend_settings import meeting_settings
from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.session._self_chat import bounded

_EVENTS = get_logger("heinzel.org.countdown")


@dataclass(frozen=True)
class Ways:
    """The writes the connected adapters serve: a mail to one person, and one changed occurrence."""

    mail: Callable[[LateNotice], bool] | None
    move: Callable[[str, EventChange], object] | None


def follow(kernel: Kernel, extension: Extension, ways: Ways) -> None:
    """Do what the switches say for `extension` and note which way its message went. Never raises."""
    try:
        settings, email = meeting_settings()
        if not (settings.extend_notify_slack or settings.extend_updates_calendar):
            return
        work = plan(
            extension,
            notify=settings.extend_notify_slack,
            move=settings.extend_updates_calendar,
            me=selves(extension.events, email),
        )
        send = sender(kernel) if work.notice else None
        went(extension.item, carry_out(work, send, _in_time(ways.move), teller(kernel), ways.mail))
    except Exception:  # noqa: BLE001 - a follow-up never fails the extend, and it runs where nobody waits for it
        log_event(_EVENTS, "org.countdown.extend.failed", level=logging.ERROR, exc_info=True)


def _in_time(move: Update | None) -> Update | None:
    """`move`, waited for at most `WAIT` seconds."""
    if move is None:
        return None

    def update(event: str, change: EventChange) -> object:
        return bounded(lambda: move(event, change), WAIT, "calendar")

    return update
