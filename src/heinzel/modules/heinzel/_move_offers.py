"""The old home offers the places its triggers use to the new home of a Heinzel, after the move is over (ADR 0267).

That can last a day, and meanwhile its person may change their mind. So there is one gate, `_may`, right before the
point of a place is read: all that let the Heinzel move has to hold at that very moment.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_store",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._move_places",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final, Literal

from heinzel import HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import NotThereError
from heinzel.modules.heinzel._between_store import Store
from heinzel.modules.heinzel._move_marks import leaves_by
from heinzel.modules.heinzel._move_places import (
    NAMES,
    OFFERS_FOR,
    POINTS,
    TOLD_FOR,
    UNKNOWN,
    NotNowError,
    PlacesAsk,
    hand_over,
    stayed,
    takes,
    too_old,
)
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel.modules.heinzel._move_places import Hand, PlacesTold
    from heinzel.modules.heinzel._move_store import Leaves, MoveStore

_EVENTS: Final = get_logger("heinzel.moves")
_AT_ONCE: Final = 60.0
"""So many seconds of these hz looks every few seconds whether they can go."""

type _May = Literal["go", "confirm", "later", "too old", "no", "gone"]
"""With `confirm`, ask about this one without any places. With `later`, say nothing for now. With `too old`, wait
for an update. With `no`, tell the person what stayed. With `gone`, it no longer lives there or is here again."""


@dataclass(frozen=True, slots=True)
class There:
    """What the other workspace said of itself in its last greeting."""

    takes: str = ""
    """What it takes of places: `POINTS`, `NAMES`, or nothing for an older hz."""
    moves: bool = True
    """Whether Heinzels may move there, by its own switch."""
    people: frozenset[str] = frozenset()
    """Who lives there, also those whose names it does not tell."""
    whole: bool = False
    """Whether that is all of them: a long list ends somewhere, and says nothing of who is missing."""

    def lacks(self, heinzel: str) -> bool:
        """Whether this one surely doesn't live there."""
        return self.whole and heinzel not in self.people


class Offers:
    """The places of those who went from here."""

    def __init__(  # noqa: PLR0913 - the lists, the links and two clocks
        self,
        kernel: Kernel,
        store: "MoveStore",
        told: "PlacesTold",
        links: Store,
        *,
        clock: Callable[[], float],
        steady: Callable[[], float] = time.monotonic,
    ) -> None:
        """`steady`: a clock nobody sets, for how long hz looks every few seconds."""
        self._kernel, self._store, self._told, self._links = kernel, store, told, links
        self._now, self._steady = clock, steady
        self._started = clock()
        self._settled = set[str]()
        """The moves whose places are answered for, also when that could not be written down."""
        self._unwritten = set[str]()
        """Offers that expired while the disk was unavailable. Retry the mark, never the transfer."""
        self._seen = dict[str, float]()
        """When this process first saw that the places of a move wait."""
        self._there = dict[str, There]()

    def waiting(self, connection: str) -> "list[Leaves]":
        """Who went there not long ago and has places nobody answered for; one without a name was deleted for good."""
        if not self._store.begun:
            return []
        return [
            each
            for each in self._store.all_leaving()
            if (each.connection, each.state) == (connection, "gone")
            and each.name
            and each.move not in self._settled
            and not self._told.done(each.move)
            and self._age(each) < TOLD_FOR
        ]

    def _age(self, one: "Leaves") -> float:
        """Once the day ends, the offer stays at least a day old, even if only the notice still waits."""
        age = self._now() - one.changed
        if not -_AT_ONCE <= age < OFFERS_FOR or one.move in self._unwritten:
            self._expire(one.move)
            return max(OFFERS_FOR, age)
        return OFFERS_FOR if self._told.expired(one.move) else age

    def _expire(self, move: str) -> None:
        self._unwritten.add(move)
        try:
            self._told.expire(move)
        except OSError as exc:
            log_event(_EVENTS, "move.places.untold", level=logging.WARNING, problem=type(exc).__name__)
        else:
            self._unwritten.discard(move)

    def soon(self, connection: str) -> bool:
        """Whether hz should look again in a few seconds."""
        waits = [each for each in self.waiting(connection) if self._age(each) < _AT_ONCE]
        return any(self._steady() - self._seen.setdefault(each.move, self._steady()) < _AT_ONCE for each in waits)

    def _in_time(self, one: "Leaves") -> bool:
        """Within its day; a clock that was set far back would make that day a long one."""
        return self._age(one) < OFFERS_FOR

    def offer(self, connection: str, there: There, hand: "Hand") -> None:
        """Offer them after it is written down that the Heinzel lives there: whatever comes of it, that stands."""
        self._there[connection] = there
        for one in self.waiting(connection):
            if not self._one(one, there, hand):
                return  # nobody answers: the others would wait for nothing, too

    def late(self, connection: str) -> None:
        """That workspace is not there: say what did not go along where the day is over."""
        there = self._there.get(connection, There())
        for one in self.waiting(connection):
            if there.lacks(one.heinzel):
                self._hush(one)
            elif not self._in_time(one):
                self._one(one, there, None)

    def cut(self, connection: str) -> None:
        """Nothing goes there any more."""
        for one in self.waiting(connection):
            self._one(one, self._there.get(connection, There()), None)

    def _hush(self, one: "Leaves") -> None:
        """Ask nobody to hurry any more for one that isn't named there, once the day is over.

        It is retired there, deleted or gone on. Only of the first something is missing, and of that hz hears when it is
        restored: then it is named again, and its places are answered for.
        """
        if not self._in_time(one):
            with contextlib.suppress(HeinzelError, OSError):  # the next visit tries again
                self._told.wait(one.move, "")

    def _may(self, one: "Leaves", there: There, hand: "Hand | None") -> _May:
        """The one gate: whatever let this Heinzel move and its places go along has to hold now.

        That is: it left by this move and is not back, it lives there, the link shares everything, both sides let
        Heinzels move, “Places you name” is on here, and the day is not over. Which places its triggers use, and where
        these are, is read after this, and once more at the other side's door.
        """
        events = self._kernel.resolve(SessionCrud).repository.control_read(one.heinzel).events
        if leaves_by(events) != one.move:
            return "gone"
        # A sender service rebuilt in the first minute may have to wait one more minute for its next visit.
        recent = (
            0 <= self._started - one.changed <= _AT_ONCE and self._started <= self._now() <= one.changed + 2 * _AT_ONCE
        )
        steady = self._steady()
        retry = (steady - _AT_ONCE, steady) if recent else None
        open_still = hand is not None and self._in_time(one) and self._told.begin(one.move, retry)
        if there.lacks(one.heinzel):
            return "later" if hand is not None else "gone"  # it may be retired, and be restored
        link = self._links.connection(one.connection)
        if not open_still or link is None or not self._links.allows(link, "heinzels"):
            return "no"
        if there.moves is not True or takes(self._kernel) is not True:  # whatever else is no yes
            return "no"
        if there.takes not in (POINTS, NAMES):
            return "too old"
        return "go" if one.heinzel in there.people else "confirm"

    def _one(self, one: "Leaves", there: There, hand: "Hand | None") -> bool:
        """Go on with one of them; whether the other side is there. What fails is tried again until its day is over."""
        try:
            with self._store.alone(one.move):
                if one.move in self._settled or self._told.done(one.move):
                    return True  # another visit may have settled this while we waited
                try:
                    said = self._said(one, there, hand)
                except (HeinzelError, OSError) as exc:
                    log_event(_EVENTS, "move.places.failed", level=logging.WARNING, problem=type(exc).__name__)
                    said = None if hand is not None and self._in_time(one) else UNKNOWN
                    if said is None and isinstance(exc, NotNowError) and self._age(one) < _AT_ONCE:
                        self._told.retry(one.move, self._steady())
                if said is not None:
                    self._settled.add(one.move)
                    self._told.keep(one.move, said)
        except NotThereError:
            return False
        except (HeinzelError, OSError) as exc:
            log_event(_EVENTS, "move.places.untold", level=logging.WARNING, problem=type(exc).__name__)
        return True

    def _said(self, one: "Leaves", there: There, hand: "Hand | None") -> str | None:
        """What its person should know once this is settled; None while it is not."""
        crud, may = self._kernel.resolve(SessionCrud), self._may(one, there, hand)
        if may == "confirm" and hand is not None:
            word = hand(PlacesAsk(move=one.move, heinzel=one.heinzel))
            if word is None or word.active is not True or not word.lives:
                return None
            # A switch may have changed, or the day ended, while that signed answer came back.
            there = replace(there, people=frozenset({one.heinzel}), takes=there.takes if word.points else NAMES)
            may = self._may(one, there, hand)
        if may == "gone":
            return ""
        if may == "later":
            self._hush(one)
        if may == "no":
            return stayed(self._kernel, crud, one)
        if may == "too old":
            self._told.wait(one.move, too_old(self._kernel, crud, one))
        if may != "go" or hand is None:
            return None
        back = any((each.connection, each.here) == (one.connection, one.heinzel) for each in self._store.all_coming())
        return hand_over(self._kernel, crud, one, hand, points=there.takes == POINTS, back=back)


__all__ = ["OFFERS_FOR", "TOLD_FOR", "Offers", "There"]
