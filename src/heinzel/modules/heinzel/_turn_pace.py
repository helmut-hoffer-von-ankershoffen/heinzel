"""How long one chat turn may work: requests, time and the conversation the model sees, as the person set them.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._models"]

from dataclasses import dataclass, replace
from typing import Final

from heinzel.modules.heinzel._models import HeinzelSettings

CALLS_PER_REQUEST = 4
"""How many tool calls a turn may make for each model request it may make."""
SPARE_REQUESTS = 4
"""Requests the subscription admits beyond the turn's own: a summary of the older conversation (`_turn_summary.py`), and
one refused for its size is sent once more, shorter."""
TALK_ANYWHERE: Final = 48_000
"""So much of the talk goes to every model, in bytes; more of it only where it surely fits."""
WORK_ANYWHERE: Final = 160_000
"""So much may one answer read with every model before its older results are shortened, in bytes."""
WORK: Final = 400_000
"""The same where the model surely holds it: read again it costs a tenth, shortened it is gone."""
FILES: Final = 64_000
"""The most characters of the files in a chat that go along with one message."""
_FILES_ANYWHERE: Final = 8_000
"""So much of them goes to every model; the rest it reads with `file_read`, and hz can shorten that."""
_BESIDE: Final = 40_000
"""What hz's rules, its tools, their results and the answer take of a model's room, in tokens."""
_BYTES: Final = 3
"""A token is at least so many bytes of a talk in most languages."""


@dataclass(frozen=True, slots=True)
class TurnPace:
    """The bounds of a person's own chat turn; a schedule and a draft keep the ones they were approved with."""

    requests: int = 40
    """Model requests in all; the last one may only write the closing answer."""
    seconds: float = 600.0
    history_bytes: int = 48_000
    files_bytes: int = FILES
    """How much of the files in the chat goes along word for word (`_thing_tools.py`)."""
    work_bytes: int = WORK_ANYWHERE
    """What one answer may read of its tools before the older results are shortened (`_turn_bounds.py`)."""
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


def fitting(pace: TurnPace, window: int | None) -> TurnPace:
    """`pace` with as long a talk and as much work as a model holds of `window` tokens; None: nobody knows its room."""
    room = ((window or 0) - _BESIDE) * _BYTES
    talk = min(pace.history_bytes, max(TALK_ANYWHERE, room))
    files = files_for(window, talk)
    return replace(pace, history_bytes=talk, files_bytes=files, work_bytes=max(WORK_ANYWHERE, min(WORK, room - talk)))


def files_for(window: int | None, talk: int = TALK_ANYWHERE) -> int:
    """How much of the files goes along beside so long a `talk`; all of it when nobody knows the room of the model."""
    if window is None:
        return FILES
    return max(_FILES_ANYWHERE, min(FILES, (window - _BESIDE) * _BYTES - talk))
