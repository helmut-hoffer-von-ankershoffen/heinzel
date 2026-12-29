"""The reads of one round of the meetings answer: the agenda, the week and the countdown's events, over one connector.

The three run side by side and need what one connector gives. It is asked once for all of them, and only in this round.
A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._calendar_round",
    "heinzel.modules.org._speaker",
]

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from heinzel import Calendar, Kernel
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import Agenda, agenda_window, read_week, reading, week_window
from heinzel.modules.org._attention_service import countdown_soon
from heinzel.modules.org._calendar_round import CalendarRound
from heinzel.modules.org._meetings_cache import Loaders
from heinzel.modules.org._selection import CalendarChoice
from heinzel.modules.org._speaker import speaker
from heinzel.services.core._attention import CalendarEvents


@dataclass(frozen=True)
class Asks:
    """The operations of one round, called with its connector."""

    agenda: Callable[..., Agenda]
    events: Callable[..., CalendarEvents] | None
    """The countdown's own read, with your zone and address: else a card's revision is not the one an act needs. None
    while the countdown is off."""
    around: bool
    """Whether the agenda is taken from the countdown's events, not from a read of its own."""


def one_round(  # noqa: PLR0913, PLR0917 - the injected lets of the answer, its clock and its operations
    kernel: Kernel,
    calendar: Calendar,
    view: CapabilityView,
    choice: CalendarChoice,
    now: Callable[[], datetime],
    asks: Asks,
) -> Loaders:
    """The loaders of one round; they share one read of each calendar, over the smallest windows that serve them."""
    planned, events = now(), asks.events
    beside = countdown_soon() if asks.around else agenda_window(planned)
    once = cast("Calendar", CalendarRound(calendar, [week_window(planned), beside], reading))
    return Loaders(
        agenda=lambda: kernel.call(asks.agenda, calendar=once),
        week=lambda: read_week(once, view, now(), 0, None, choice),
        events=None if events is None else lambda: kernel.call(events, calendar=once),
        speaker=lambda: speaker(kernel),
    )


__all__ = ["Asks", "one_round"]
