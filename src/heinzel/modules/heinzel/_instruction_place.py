"""A place in a folder of the person's that a tool of a Heinzel has to do with (`_instruction_turn`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pathlib import Path
from typing import NamedTuple


class Place(NamedTuple):
    """Something a call has to do with."""

    at: Path
    """A file or folder of the person's, by its whole path."""
    copy: Path | None = None
    """The same in the Heinzel's own copy of a code folder, if the call is about that."""


__all__ = ["Place"]
