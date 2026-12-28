"""Whose the sums beside a table are: hz's own, or the file's last row (ADR 0214).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Sequence
from typing import Final

OWN_SUMS: Final = (
    "These sums are hz's and stand nowhere in the file: use them, but never say that the file has totals or that "
    "anything matches them."
)
"""Told only what the columns come to, Haiku said “the totals match the file” of one without any."""
_TOTAL: Final = re.compile(
    r"(?:grand |sub-?)?totals?|sums?|summe|gesamt(?:summe|betrag)?|insgesamt|zwischensumme", re.IGNORECASE
)


def own_total(rows: Sequence[list[str]]) -> str:
    """What the last row calls itself when it is the file's own total and no row like the others; else empty."""
    first = next((cell for cell in rows[-1] if cell), "") if rows else ""
    return first if _TOTAL.fullmatch(first.rstrip(": ")) else ""


def whose_sums(rows: Sequence[list[str]]) -> str:
    """What to say behind the sums of these rows: that the file has none, unless its last row is one."""
    return "" if own_total(rows) else OWN_SUMS


__all__ = ["OWN_SUMS", "own_total", "whose_sums"]
