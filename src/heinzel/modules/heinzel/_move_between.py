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

import contextlib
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
from heinzel.modules.heinzel._move_marks import MOVED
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
_ASKS_FOR: Final = 60.0
"""So many seconds the places are offered again to a workspace that can't take them now. Until then the old home does
not write down that the Heinzel lives there, so this is short."""
_NOT_WITH: Final = "Only workspaces that share everything let a Heinzel move"


class Moving(Protocol):
    """What the connection asks of the moves."""

    def answer(self, connection: "Connection", asked: MoveAsk) -> MoveWord:
        """One question of the other side."""
        ...

    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord], hand: "Hand | None" = None) -> bool:
        """Go on with every move to or from there; whether the other side should hear of it now.

        `hand`: gives the other side the places that the triggers of one use; without it they stay here.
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
        self._no_since = dict[str, float]()
        """Since when a workspace can't take the places of a move."""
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

    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord], hand: "Hand | None" = None) -> bool:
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
                now = self.going.step(one.move, self._with_its_places(one, ask, hand))
            except NotThereError:
                self.going.nobody_there(one.move)
                raise
            changed |= now is not None and now.over
        return self.coming.fetch(connection.id, ask) or changed

    def _with_its_places(
        self, one: Leaves, ask: Callable[[MoveAsk], MoveWord], hand: "Hand | None"
    ) -> Callable[[MoveAsk], MoveWord]:
        """Ask, and hand its places over as soon as the answer is that it lives there, before that is written down here.

        So a word that is lost right then is asked for again, and the places go once more with it. Once they are
        answered for, they go no more. The Heinzel may work there already, so hz does not wait for them for long.
        """

        def asks(asked: MoveAsk) -> MoveWord:
            word = ask(asked)
            if (word.word, word.heinzel) != ("here", one.heinzel) or asked.step not in {"settle", "end"}:
                return word
            if self.places_told.done(one.move):
                return word
            crud = self._kernel.resolve(SessionCrud)
            try:
                said = hand_over(self._kernel, crud, one.move, one.heinzel, one.home, hand or (lambda _: None))
            except (HeinzelError, OSError) as exc:
                log_event(_EVENTS, "move.places.failed", level=logging.WARNING, problem=type(exc).__name__)
                if self.now() - self._no_since.setdefault(one.move, self.now()) < _ASKS_FOR:
                    return MoveWord(word="wait")
                said = UNKNOWN  # it lives there all the same
            with contextlib.suppress(HeinzelError, OSError):
                self.places_told.keep(one.move, said)
            self._no_since.pop(one.move, None)
            return word

        return asks

    def takes_places(self) -> str:
        """Points while the person has “Places you name” on here, else what the places are called."""
        return POINTS if takes(self._kernel) else NAMES

    def take_places(self, connection: "Connection", asked: "PlacesAsk") -> PlacesWord:
        """Take the places its triggers use, if it came from there by this very move and lives here."""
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
            self.leaving(connection) or any(each.connection == connection for each in self.arriving())
        )

    def silent(self, connection: "Connection") -> None:
        """The other side is not there at all; what is missing of one that works here already needs it no more."""
        self.coming.go_on()
        for one in self.leaving(connection.id):
            self.going.nobody_there(one.move)

    def knows(self, move: str) -> bool:
        """Whether a Heinzel comes or came by this move, or was refused."""
        return self.store.begun and self.store.coming(move) is not None

    def cut(self, connection: str) -> None:
        """Who can still stay stays; who has not come yet never will."""
        self.going.cut(connection)
        self.coming.cut(connection)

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
    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord], hand: "Hand | None" = None) -> bool:
        with self._as_owner(connection.id):
            return self._moves.visit(connection, ask, hand)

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
