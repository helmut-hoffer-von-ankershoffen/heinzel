"""Short-lived, supervisor-managed calendar reminder worker."""

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from heinzel import NoticeKind, Notifications
from heinzel.kernel._calendar_reminders import MAX_POLL, Agenda, cycle
from heinzel.services.core._calendar_reminders import Looks

LIFETIME = 300.0
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerReads:
    read: Callable[[], Agenda]
    guard: Callable[[], AbstractContextManager[None]]
    replaced: Callable[[], bool] = lambda: False
    """While true the meeting countdown stands in: no calendar notice is recorded or kept pending."""
    countdown: Callable[[], timedelta] | None = None
    """Push the countdown's due step; answers when to ask again. None: nothing pushes it."""
    looks: Looks | None = None
    """Where the last look at the calendar is kept."""


def _countdown(push: Callable[[], timedelta]) -> timedelta:
    try:
        return push()
    except Exception:  # noqa: BLE001 - a failed countdown push never stops the reminders
        logger.warning("meeting countdown push unavailable")
        return MAX_POLL


def run(
    read: Callable[[], Agenda] | WorkerReads,
    notifications: Notifications,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> None:
    """Read only with current consent, refresh at deadlines and exit periodically to pick up updates."""
    source = read if isinstance(read, WorkerReads) else WorkerReads(read, nullcontext)
    end = monotonic() + LIFETIME
    while end - monotonic() > 0:
        began = monotonic()
        with source.guard():
            delay = cycle(
                source.read,
                notifications,
                clock(),
                enabled=not source.replaced() and notifications.enabled(NoticeKind.CALENDAR),
                clock=clock,
                looks=source.looks,
            )
            if source.countdown is not None:
                delay = min(delay, _countdown(source.countdown))
        sleep(max(0.01, min(delay.total_seconds() - (monotonic() - began), end - monotonic())))
