"""What a card says when a helper asked for what stands on it (ADR 0228).

A helper runs beside its Heinzel's turn, in a thread of its own; this is set there, and whoever writes a card down
reads it. A file of its own, which no published hz has loaded (ADR 0180).
"""

from contextvars import ContextVar
from typing import Final

ASKED_BY: Final[ContextVar[str]] = ContextVar("hz_helper_task", default="")
"""One line of hz's own that names the helper's task; empty outside a helper."""

__all__ = ["ASKED_BY"]
