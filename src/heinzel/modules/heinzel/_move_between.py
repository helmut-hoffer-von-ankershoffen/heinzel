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
    "heinzel.modules.heinzel._move_offers",
    "heinzel.modules.heinzel._move_places",
    "heinzel.modules.heinzel._moves",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._this_workspace",
]

import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Final, Protocol, override

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._between_call import NotThereError
from heinzel.modules.heinzel._between_store import FOLDER as BETWEEN
from heinzel.modules.heinzel._between_store import Store
from heinzel.modules.heinzel._move_home import Arriving, Leaving
from heinzel.modules.heinzel._move_marks import MOVED, leaves_by
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_offers import Offers
from heinzel.modules.heinzel._move_places import (
    NAMES,
    POINTS,
    PlacesCame,
    PlacesTold,
    PlacesWord,
    takes,
)
from heinzel.modules.heinzel._move_store import FOLDER, Comes, Leaves, MoveStore
from heinzel.modules.heinzel._moves import ComingIn, Going
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._this_workspace import workspace_name

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.modules.heinzel._between_store import Connection
    from heinzel.modules.heinzel._move_offers import There
    from heinzel.modules.heinzel._move_places import Hand, PlacesAsk

DOOR: Final = "move"
_NOT_WITH: Final = "Only workspaces that share everything let a Heinzel move"


class Moving(Protocol):
    """What the connection asks of the moves."""

    def answer(self, connection: "Connection", asked: MoveAsk) -> MoveWord:
        """One question of the other side."""
        ...

    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord]) -> bool:
        """Go on with every move to or from there; whether the other side should hear of it now."""
        ...

    def places_wait(self, connection: str) -> bool:
        """Whether a Heinzel went there whose places nobody answered for yet."""
        ...

    def offer_places(self, connection: "Connection", there: "There", hand: "Hand") -> None:
        """Give that side the places which the Heinzels need that went there. It fails without a word and no move.

        `there`: what it said of itself just now.
        """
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
        self.going = Going(self.store, Leaving(kernel, folder), clock, departed=self.places_told.departed)
        self._arriving = Arriving(kernel, folder, self.store)
        self.coming = ComingIn(self.store, self._arriving, clock, self._stands)
        self._connections = Store(kernel.settings.state_dir)
        self._offers = Offers(kernel, self.store, self.places_told, self._connections, clock=clock)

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

    def places_wait(self, connection: str) -> bool:
        """Whether a Heinzel went there whose places nobody answered for yet."""
        return bool(self._offers.waiting(connection))

    def offer_places(self, connection: "Connection", there: "There", hand: "Hand") -> None:
        """Offer them after it is written down that the Heinzel lives there."""
        self._offers.offer(connection.id, there, hand)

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
            one, link = self.store.coming(asked.move), self._connections.connection(connection.id)
            if link is None or not self._connections.allows(link, "heinzels"):
                return PlacesWord()
            if one is None or (one.connection, one.heinzel, one.begun) != (link.id, asked.heinzel, True):
                return PlacesWord()
            if not self._arriving.works(asked.heinzel, asked.move):
                return PlacesWord(lives=False)
            return self._while_active(asked)

    def _while_active(self, asked: "PlacesAsk") -> PlacesWord:
        """Hold the same writer as retire and restore until the places have been taken."""
        crud = self._kernel.resolve(SessionCrud)
        with crud.repository.control_writer(asked.heinzel):
            events = crud.repository.control_read(asked.heinzel).events
            last = next((each.data.get("move") for each in reversed(events) if each.kind == MOVED), None)
            if last != asked.move or leaves_by(events) is not None:
                return PlacesWord(lives=False)
            if is_retired(events):
                return PlacesWord(active=False)
            if not asked.places and not asked.names:
                return PlacesWord(active=True, points=takes(self._kernel))
            return self.places_came.take(crud, asked)

    def says_of_places(self, heinzel: str, move: str) -> str:
        """What its person should know now of the places its tasks ask for here; `move`: the one that brought it."""
        here = workspace_name(self._kernel.settings.state_dir)
        return self.places_came.says(self._kernel.resolve(SessionCrud), heinzel, move, here)

    def on_the_way(self, connection: str) -> bool:
        """Whether one is on its way to there or from there."""
        return self.store.begun and bool(
            self.leaving(connection)
            or any(each.connection == connection for each in self.arriving())
            or self._offers.soon(connection)
        )

    def silent(self, connection: "Connection") -> None:
        """The other side is not there at all; what is missing of one that works here already needs it no more."""
        self.coming.go_on()
        for one in self.leaving(connection.id):
            self.going.nobody_there(one.move)
        self._offers.late(connection.id)

    def knows(self, move: str) -> bool:
        """Whether a Heinzel comes or came by this move, or was refused."""
        return self.store.begun and self.store.coming(move) is not None

    def cut(self, connection: str) -> None:
        """Who can still stay stays; who has not come yet never will."""
        self.going.cut(connection)
        self.coming.cut(connection)
        self._offers.cut(connection)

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
    def places_wait(self, connection: str) -> bool:
        return self._moves.places_wait(connection)

    @override
    def offer_places(self, connection: "Connection", there: "There", hand: "Hand") -> None:
        with self._as_owner(connection.id):
            self._moves.offer_places(connection, there, hand)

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


__all__ = ["DOOR", "AsOwner", "Moves", "Moving"]
