"""The steps of a chat's record by their key and by their turn, found once for a whole look at the talk.

What a turn hears of the talk asks for each earlier message whether it has an answer, was set aside or belongs to a
job's run. To read the record from its start for each of them took seconds in a chat with thousands of messages.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence

from heinzel import SessionEvent

_NONE: Sequence[SessionEvent] = ()


class RecordIndex:
    """The same steps as in `events`, in their order."""

    def __init__(self, events: Iterable[SessionEvent]) -> None:
        """Look at each step once."""
        self._keys: defaultdict[str, list[SessionEvent]] = defaultdict(list)
        self._turns: defaultdict[str, list[SessionEvent]] = defaultdict(list)
        for event in events:
            if event.key is not None:
                self._keys[event.key].append(event)
            if event.turn is not None:
                self._turns[event.turn].append(event)

    def keyed(self, key: str | None) -> Sequence[SessionEvent]:
        """The steps with this key; none without one."""
        return self._keys.get(key, _NONE) if key is not None else _NONE

    def of_turn(self, turn: str | None) -> Sequence[SessionEvent]:
        """The steps of this turn; none without one."""
        return self._turns.get(turn, _NONE) if turn is not None else _NONE


__all__ = ["RecordIndex"]
