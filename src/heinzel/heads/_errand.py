"""The name under which the web head tells the API head which connection a request from another computer came through.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

ERRAND: Final = "heinzel.errand"
"""Where the scope of a request names the connection of another workspace it is done for (ADR 0243)."""

__all__ = ["ERRAND"]
