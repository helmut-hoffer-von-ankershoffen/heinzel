"""When the first word of an answer was on its person's screen: they wait for that one, not for the last (ADR 0242).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Final

from heinzel import SessionEvent
from heinzel.kernel import Emit

_SEEN: Final = dict[str, datetime]()
"""The turns this process is answering whose first word is out, until the answer is written down."""


def hears_first_word(turn: str, emit: Emit | None) -> Emit | None:
    """`emit`, which also remembers when the first word of this turn was shown; None where nobody reads along."""
    if emit is None:
        return None

    def told(kind: str, data: Mapping[str, object]) -> None:
        if kind == "text" and data.get("text"):
            _SEEN.setdefault(turn, datetime.now(UTC))
        emit(kind, data)

    return told


def first_word_after(events: Iterable[SessionEvent], turn: str) -> float | None:
    """How many seconds the turn worked until then, once; None when nobody can say."""
    first = _SEEN.pop(turn, None)
    began = next((event.ts for event in events if event.kind == "interactive.started" and event.key == turn), None)
    return round(max(0.0, (first - began).total_seconds()), 1) if first is not None and began is not None else None


__all__ = ["first_word_after", "hears_first_word"]
