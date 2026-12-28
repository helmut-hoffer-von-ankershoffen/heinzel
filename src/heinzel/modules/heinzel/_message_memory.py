"""What the records of the messages say, remembered from one question to the next (ADR 0217).

One message between two Heinzels asks some sixty times what the records say. Going through all of them each time costs
more the more was ever said. Here only what was written since the last time is gone through, as sure as before:
`_spine_tail` hands out what comes behind the very bytes that were read.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from collections import OrderedDict
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.services.session._spine_tail import BEGIN, At, More, further

if TYPE_CHECKING:
    from heinzel.modules.heinzel._message_journal import MessageFacts
    from heinzel.services.session._session_store import SessionStore

_OWNERS: Final = 8
"""The months at hand and all there are, for a few who are signed in."""


class Growing:
    """The ids of messages, in the order they came. One more is no copy of the others, and changes nobody else's."""

    __slots__ = ("_all", "_many")

    def __init__(self, all_: list[str] | None = None, many: int = 0) -> None:
        """The first `many` of all there are by now."""
        self._all, self._many = all_ if all_ is not None else [], many

    def __len__(self) -> int:
        """How many there were."""
        return self._many

    def with_(self, key: str) -> "Growing":
        """These and one more; only for the last of all that were made."""
        self._all.append(key)
        return Growing(self._all, self._many + 1)

    def those(self) -> list[str]:
        """All of them, the oldest first."""
        return self._all[: self._many]


class _Kept:
    """What some journals say, and how far each was gone through."""

    def __init__(self, facts: "MessageFacts") -> None:
        self.lock = threading.Lock()
        self.begin(facts)

    def begin(self, facts: "MessageFacts") -> None:
        """Know nothing yet."""
        self.facts, self.at = facts, dict[str, At]()
        self.told: MessageFacts | None = None
        """What was handed out last; nobody changes it any more."""


class MessageMemory:
    """What this process knows of the messages."""

    def __init__(self) -> None:
        """Remember nothing yet."""
        self._kept: OrderedDict[tuple[str, ...], _Kept] = OrderedDict()
        self._guard = threading.Lock()

    def facts(self, store: "SessionStore", journals: Sequence[str], empty: "type[MessageFacts]") -> "MessageFacts":
        """What these journals say, the oldest first, as they are now. It stays as it is while more is written.

        Raises:
            HeinzelError: If one of them is damaged.
        """
        there = [each for each in journals if (store.root / each / "session.jsonl").is_file()]
        key = str(store.root), *there
        with self._guard:
            if (kept := self._kept.get(key)) is None:
                kept = self._kept[key] = _Kept(empty())
            self._kept.move_to_end(key)
            while len(self._kept) > _OWNERS:
                self._kept.popitem(last=False)
        with kept.lock:
            try:
                if not self._goes_on(store, there, kept):
                    kept.begin(empty())
                    self._goes_on(store, there, kept)
            except BaseException:
                kept.begin(empty())
                raise
            if kept.told is None:
                kept.told = kept.facts.as_now()
            return kept.told

    @staticmethod
    def _goes_on(store: "SessionStore", there: Sequence[str], kept: _Kept) -> bool:
        """Let what is new count; False when it does not come after everything that counts already."""
        for journal in there:
            at = kept.at.get(journal)
            more = _more(store, journal, at or BEGIN)
            later = at is None or journal == there[-1]
            if at is not None and (more.anew or (more.events and not later)):
                return False
            for event in more.events:
                kept.facts.apply(event, journal)
                kept.told = None
            kept.at[journal] = more.at
        return True


def _more(store: "SessionStore", journal: str, at: At) -> More:
    try:
        more = further(store, journal, at)
    except FileNotFoundError:
        return More([], at)
    if more.problem:
        msg = f"The messages can't be read: their journal {journal} is damaged"
        raise HeinzelError(msg)
    return more


class Bell:
    """Rings for whoever waits in this process when something was written; what another one writes nobody hears."""

    def __init__(self) -> None:
        """It has not rung yet."""
        self._rung, self._changed = 0, threading.Condition()

    def __len__(self) -> int:
        """How often it has rung: asked before one looks, for `wait`."""
        return self._rung

    def ring(self) -> None:
        """Something is different now."""
        with self._changed:
            self._rung += 1
            self._changed.notify_all()

    def wait(self, heard: int, seconds: float) -> None:
        """Until it has rung again since it had rung `heard` times, or for so long."""
        with self._changed:
            self._changed.wait_for(lambda: self._rung != heard, seconds)


MEMORY: Final = MessageMemory()
BELL: Final = Bell()

__all__ = ["BELL", "MEMORY", "Bell", "Growing", "MessageMemory"]
