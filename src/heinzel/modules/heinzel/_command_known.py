"""A command as it stands (ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from heinzel.modules.heinzel._command_models import Command, Ended

KEPT: Final = 7 * 86_400.0
"""Seconds the output of a command stays."""


@dataclass(frozen=True, slots=True)
class Known:
    """One command as it stands now."""

    about: Command
    ended: Ended | None
    later: bool
    """Whether it runs in the background."""

    def is_old(self) -> bool:
        """Whether it ended more than a week ago; its output is packed then, and no list names it."""
        return self.ended is not None and datetime.now(UTC).timestamp() - self.ended.at > KEPT


__all__ = ["KEPT", "Known"]
