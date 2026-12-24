"""How long one chat turn may work: requests, time and the conversation the model sees, as the person set them.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._models"]

from dataclasses import dataclass

from heinzel.modules.heinzel._models import HeinzelSettings

CALLS_PER_REQUEST = 4
"""How many tool calls a turn may make for each model request it may make."""
SPARE_REQUESTS = 4
"""Requests the subscription admits beyond the turn's own: a summary of the older conversation (`_turn_summary.py`), and
one refused for its size is sent once more, shorter."""


@dataclass(frozen=True, slots=True)
class TurnPace:
    """The bounds of a person's own chat turn; a schedule and a draft keep the ones they were approved with."""

    requests: int = 40
    """Model requests in all; the last one may only write the closing answer."""
    seconds: float = 600.0
    history_bytes: int = 48_000
    closing_seconds: float = 60.0
    """The end of `seconds` that is kept for the closing answer."""
    request_seconds: float = 240.0
    """The longest one model request may take: a hung one must not use up the turn."""
    write_seconds: float = 60.0
    """How long a turn that ends waits for a change that has begun, before it says that it doesn't know."""
    leaving_seconds: float = 2.0
    """The same when the process itself ends: a server that quits is gone after five seconds, whatever still runs
    (`heads/web/_shutdown.py`), and by then the answer must be written down."""

    @property
    def calls(self) -> int:
        """Tool calls in all."""
        return self.requests * CALLS_PER_REQUEST

    @property
    def work_seconds(self) -> float:
        """The time for the work itself, before the closing answer."""
        return self.seconds - self.closing_seconds


def chat_pace(settings: HeinzelSettings) -> TurnPace:
    """The pace `[heinzel]` sets; the defaults for settings an older, still running hz loaded without these."""
    return TurnPace(
        requests=getattr(settings, "chat_requests", 40),
        seconds=getattr(settings, "chat_minutes", 10) * 60.0,
        history_bytes=getattr(settings, "chat_history_kb", 48) * 1000,
    )
