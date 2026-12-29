"""Heinzels that move between this workspace and the connected ones: the door, the visits and the cut (ADR 0225).

Only between two workspaces that share everything. The side it leaves asks, and decides nothing after the point
where the other one may have said its last word; the side it comes to fetches the things and says that word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_store",
    "heinzel.modules.heinzel._move_home",
    "heinzel.modules.heinzel._moves",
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
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_store import FOLDER, Comes, Leaves, MoveStore
from heinzel.modules.heinzel._moves import ComingIn, Going

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.modules.heinzel._between_store import Connection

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
        self.going = Going(self.store, Leaving(kernel, folder), clock)
        self.coming = ComingIn(self.store, Arriving(kernel, folder, self.store), clock, self._stands)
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
    def visit(self, connection: "Connection", ask: Callable[[MoveAsk], MoveWord]) -> bool:
        with self._as_owner(connection.id):
            return self._moves.visit(connection, ask)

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
