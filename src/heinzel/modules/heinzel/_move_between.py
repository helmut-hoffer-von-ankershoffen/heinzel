"""Heinzels that move between this workspace and the connected ones: the door, the visits and the cut (ADR 0225).

Only between two workspaces that share everything. The side it leaves asks, and decides nothing after the point
where the other one may have said its last word; the side it comes to fetches the things and says that word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_store",
    "heinzel.modules.heinzel._move_home",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._move_places",
    "heinzel.modules.heinzel._moves",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._this_workspace",
]

import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Final, Protocol, override

from heinzel import HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import NotThereError
from heinzel.modules.heinzel._between_store import FOLDER as BETWEEN
from heinzel.modules.heinzel._between_store import Store
from heinzel.modules.heinzel._move_home import Arriving, Leaving
from heinzel.modules.heinzel._move_marks import MOVED, leaves_by
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_places import (
    NAMES,
    POINTS,
    UNKNOWN,
    PlacesCame,
    PlacesTold,
    PlacesWord,
    hand_over,
    takes,
)
from heinzel.modules.heinzel._move_store import FOLDER, Comes, Leaves, MoveStore
from heinzel.modules.heinzel._moves import ComingIn, Going
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._this_workspace import workspace_name

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.modules.heinzel._between_store import Connection
    from heinzel.modules.heinzel._move_places import Hand, PlacesAsk

DOOR: Final = "move"
_EVENTS: Final = get_logger("heinzel.moves")
_OFFERS_FOR: Final = 86_400.0
"""So many seconds after a Heinzel has gone its places are offered to its new home. Nothing waits for that."""
_AT_ONCE: Final = 60.0
"""So many seconds of these hz looks every few seconds whether they can go."""
TOLD_FOR: Final = 7 * _OFFERS_FOR
"""So many seconds the old home names what did not go along: it never hears when that is named there."""
_NOT_WITH: Final = "Only workspaces that share everything let a Heinzel move"


class Moving(Protocol):
    """What the connection asks of the moves."""

    def answer(self, connection: "Connection", asked: MoveAsk) -> MoveWord:
        """One question of the other side."""
        ...

    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord]) -> bool:
        """Go on with every move to or from there; whether the other side should hear of it now."""
        ...

    def offer_places(self, connection: "Connection", hand: "Hand") -> None:
        """Give that side the places which the Heinzels need that went there. It fails without a word and no move."""
        ...

    def takes_places(self) -> str:
        """What can come with a Heinzel of the places its triggers use: `POINTS` or `NAMES`."""
        ...

    def take_places(self, connection: "Connection", asked: "PlacesAsk") -> PlacesWord:
        """Take the places of one that has come from there."""
        ...

    def on_the_way(self, connection: str) -> bool:
        """Whether one is on its way to there or from there."""
        ...

    def silent(self, connection: "Connection") -> None:
        """The other side is not there."""
        ...

    def knows(self, move: str) -> bool:
        """Whether this side has heard of a Heinzel that comes by this move."""
        ...

    def cut(self, connection: str) -> None:
        """The connection is gone."""
        ...


class Moves(Moving):
    """The moves of this workspace, with its real Heinzels."""

    def __init__(self, kernel: Kernel, clock: Callable[[], float] = time.time) -> None:
        """Nothing is read before somebody moves."""
        folder: Path = kernel.settings.state_dir.expanduser().absolute() / BETWEEN.parent / FOLDER
        self.store, self.now = MoveStore(folder), clock
        self._kernel, self.places_told, self.places_came = kernel, PlacesTold(folder), PlacesCame(kernel, folder)
        self._settled = set[str]()
        """The moves whose places are answered for, also when that could not be written down."""
        self.going = Going(self.store, Leaving(kernel, folder), clock)
        self._arriving = Arriving(kernel, folder, self.store)
        self.coming = ComingIn(self.store, self._arriving, clock, self._stands)
        self._connections = Store(kernel.settings.state_dir)

    def _stands(self, connection: str) -> bool:
        """Whether nobody has cut this connection, as far as this side has heard."""
        now = self._connections.connection(connection)
        return now is not None and now.joined

    def answer(self, connection: "Connection", asked: MoveAsk) -> MoveWord:
        """What the other side hears; the caller has checked who asks."""
        if connection.shares != "everything":
            return MoveWord(word="never", why=_NOT_WITH)
        side = self.going.bring if asked.step == "bring" else self.coming.answer
        return side(connection.id, asked)

    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord]) -> bool:
        """Go on with each move, the one after the other; the caller acts as the owner.

        Raises:
            NotThereError: If the other side does not answer.
        """
        if connection.shares != "everything":
            return False
        self.coming.go_on()
        changed = False
        for one in self.leaving(connection.id):
            try:
                now = self.going.step(one.move, ask)
            except NotThereError:
                self.going.nobody_there(one.move)
                raise
            changed |= now is not None and now.over
        return self.coming.fetch(connection.id, ask) or changed

    def offer_places(self, connection: "Connection", hand: "Hand") -> None:
        """Offer them after it is written down that the Heinzel lives there: whatever comes of it, that stands."""
        for one in self._waiting(connection.id):
            self._offer(one, hand if connection.shares == "everything" and self._age(one) < _OFFERS_FOR else None)

    def _age(self, one: Leaves) -> float:
        return self.now() - one.changed

    def _waiting(self, connection: str) -> list[Leaves]:
        """Who went there not long ago and has places nobody answered for; one without a name was deleted for good."""
        return [
            each
            for each in self.store.all_leaving()
            if (each.connection, each.state) == (connection, "gone")
            and each.name
            and self._age(each) < TOLD_FOR
            and each.move not in self._settled
            and not self.places_told.done(each.move)
        ]

    def _offer(self, one: Leaves, hand: "Hand | None") -> None:
        """Hand its places over, or without `hand` only say what did not go along. What fails is tried again."""
        try:
            with self.store.alone(one.move):
                try:
                    said = self._handed(one, hand)
                except (NotThereError, HeinzelError, OSError) as exc:
                    log_event(_EVENTS, "move.places.failed", level=logging.WARNING, problem=type(exc).__name__)
                    if hand is not None:
                        return
                    said = UNKNOWN
                self._settled.add(one.move)
                self.places_told.keep(one.move, said)
        except (HeinzelError, OSError) as exc:
            log_event(_EVENTS, "move.places.untold", level=logging.WARNING, problem=type(exc).__name__)

    def _handed(self, one: Leaves, hand: "Hand | None") -> str:
        crud = self._kernel.resolve(SessionCrud)
        if leaves_by(crud.repository.control_read(one.heinzel).events) != one.move:
            return ""  # it is back, or went on from here by another move
        came_from_there = any(
            (each.connection, each.here) == (one.connection, one.heinzel) for each in self.store.all_coming()
        )
        return hand_over(self._kernel, crud, one, hand or (lambda _: None), back=came_from_there)

    def takes_places(self) -> str:
        """Points while the person has “Places you name” on here, else what the places are called."""
        return POINTS if takes(self._kernel) else NAMES

    def take_places(self, connection: "Connection", asked: "PlacesAsk") -> PlacesWord:
        """Take the places its triggers use, if it came from there by this very move and lives here.

        Raises:
            HeinzelError: If they can't be written now, also when the disk is full: that is a word, not a silence.
        """
        try:
            return self._take(connection, asked)
        except OSError as exc:
            msg = f"The places can't be written now: {type(exc).__name__}"
            raise HeinzelError(msg) from exc

    def _take(self, connection: "Connection", asked: "PlacesAsk") -> PlacesWord:
        with self.store.alone(asked.move):
            one = self.store.coming(asked.move)
            if (
                connection.shares != "everything"
                or one is None
                or (one.connection, one.heinzel, one.begun) != (connection.id, asked.heinzel, True)
                or not self._arriving.works(asked.heinzel, asked.move)
                or self._came_by(asked.heinzel) != asked.move
            ):
                return PlacesWord()
            return self.places_came.take(self._kernel.resolve(SessionCrud), asked)

    def _came_by(self, heinzel: str) -> str | None:
        """The last move that brought it: an earlier one says nothing any more about who may ask."""
        events = self._kernel.resolve(SessionCrud).repository.control_read(heinzel).events
        last = next((each.data.get("move") for each in reversed(events) if each.kind == MOVED), None)
        return last if isinstance(last, str) else None

    def says_of_places(self, heinzel: str, move: str) -> str:
        """What its person should know now of the places its tasks ask for here; `move`: the one that brought it."""
        here = workspace_name(self._kernel.settings.state_dir)
        return self.places_came.says(self._kernel.resolve(SessionCrud), heinzel, move, here)

    def on_the_way(self, connection: str) -> bool:
        """Whether one is on its way to there or from there."""
        return self.store.begun and bool(
            self.leaving(connection)
            or any(each.connection == connection for each in self.arriving())
            or any(self._age(each) < _AT_ONCE for each in self._waiting(connection))
        )

    def silent(self, connection: "Connection") -> None:
        """The other side is not there at all; what is missing of one that works here already needs it no more."""
        self.coming.go_on()
        for one in self.leaving(connection.id):
            self.going.nobody_there(one.move)
        for one in self._waiting(connection.id):
            if self._age(one) >= _OFFERS_FOR:
                self._offer(one, None)

    def knows(self, move: str) -> bool:
        """Whether a Heinzel comes or came by this move, or was refused."""
        return self.store.begun and self.store.coming(move) is not None

    def cut(self, connection: str) -> None:
        """Who can still stay stays; who has not come yet never will."""
        self.going.cut(connection)
        self.coming.cut(connection)
        for one in self._waiting(connection):
            self._offer(one, None)

    # What the person sees ---------------------------------------------------------------------------------------------

    def leaving(self, connection: str | None = None) -> list[Leaves]:
        """Who is on the way to there, or anywhere."""
        return [each for each in self.store.all_leaving() if not each.over and connection in {None, each.connection}]

    def arriving(self) -> list[Comes]:
        """Who is on the way here, or decided and not begun."""
        return [each for each in self.store.all_coming() if each.state != "never" and not each.begun]

    def home_of(self, heinzel: str) -> Leaves | None:
        """The move by which a Heinzel that lived here lives elsewhere now; None for any other."""
        last = max(
            (each for each in self.store.all_leaving() if each.heinzel == heinzel),
            key=lambda each: each.began,
            default=None,
        )
        back = max(
            (each.changed for each in self.store.all_coming() if each.heinzel == heinzel and each.state == "here"),
            default=0.0,
        )
        return last if last is not None and last.state == "gone" and last.changed > back else None

    def one_of(self, heinzel: str) -> Leaves:
        """Its move that is not over.

        Raises:
            HeinzelError: If there is none.
        """
        found = next((each for each in self.leaving() if each.heinzel == heinzel), None)
        if found is None:
            msg = "This Heinzel is not on its way"
            raise HeinzelError(msg)
        return found


class AsOwner(Moving):
    """The moves, with the rights of the owner who made the connection."""

    def __init__(self, moves: Moving, as_owner: Callable[[str], AbstractContextManager[None]]) -> None:
        """`as_owner`: a visit is no call of the owner, but what moves is theirs."""
        self._moves, self._as_owner = moves, as_owner

    @override
    def answer(self, connection: "Connection", asked: MoveAsk) -> MoveWord:
        with self._as_owner(connection.id):
            return self._moves.answer(connection, asked)

    @override
    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord]) -> bool:
        with self._as_owner(connection.id):
            return self._moves.visit(connection, ask)

    @override
    def offer_places(self, connection: "Connection", hand: "Hand") -> None:
        with self._as_owner(connection.id):
            self._moves.offer_places(connection, hand)

    @override
    def takes_places(self) -> str:
        with self._as_owner("places"):
            return self._moves.takes_places()

    @override
    def take_places(self, connection: "Connection", asked: "PlacesAsk") -> PlacesWord:
        with self._as_owner(connection.id):
            return self._moves.take_places(connection, asked)

    @override
    def on_the_way(self, connection: str) -> bool:
        return self._moves.on_the_way(connection)

    @override
    def silent(self, connection: "Connection") -> None:
        with self._as_owner(connection.id):
            self._moves.silent(connection)

    @override
    def knows(self, move: str) -> bool:
        return self._moves.knows(move)

    @override
    def cut(self, connection: str) -> None:
        with self._as_owner(connection):
            self._moves.cut(connection)


__all__ = ["DOOR", "TOLD_FOR", "AsOwner", "Moves", "Moving"]
