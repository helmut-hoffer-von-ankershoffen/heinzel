"""What a person does with a Heinzel that moves to another of their workspaces (ADR 0225).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_operations",
    "heinzel.modules.heinzel._move_between",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._move_views",
]

from typing import TYPE_CHECKING, Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_operations import only_yours, pressed
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_marks import leaves_by
from heinzel.modules.heinzel._move_views import HeinzelMove, Home, give_again, moved_in
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import SessionId

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._move_store import Leaves

Identity = Annotated[SessionId, Field(description="The Heinzel.")]
Which = Annotated[str, Field(pattern=r"^ws-[0-9a-f]{32}$", description="The connection to the other workspace.")]
_RECENT: Final = 86_400.0
"""So many seconds the page says why a move came to nothing."""
_TOLD_FOR: Final = 7 * _RECENT
"""So many seconds the old home names the places that did not go along: it never hears when they are named there."""


class Removals:
    """The moves of this workspace, for its person and for a Heinzel that was told to move."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, between: Between, moves: Moves) -> None:
        """Nothing is read yet."""
        self._kernel, self._crud, self._between, self._moves = kernel, crud, between, moves

    def homes(self) -> list[Home]:
        """The other workspaces, each with what is in the way."""
        return [
            Home(connection=each.id, name=each.name, problem=self._problem(each.id))
            for each in self._between.store.connections()
            if each.joined
        ]

    def _problem(self, connection: str) -> str:
        one = self._between.store.connection(connection)
        if one is None or not one.joined:
            return "These two workspaces are not connected"
        if one.shares != "everything":
            return f"You and {one.name} share only what is handed over, so no Heinzel moves there"
        if not self._between.lets_move(one):
            return f"You switched off that Heinzels move to {one.name}: Settings, Workspaces"
        if not one.there:
            return f"{one.name} is not there now"
        return (
            ""
            if self._between.can_move_to(connection)
            else f"{one.name} takes no Heinzels: update hz there, or switch it on there in Settings, Workspaces"
        )

    def start(self, heinzel: str, connection: str) -> str:
        """Let it move as soon as it has answered; the name of the workspace it goes to.

        Raises:
            HeinzelError: If it can't go there now, is retired, or lives elsewhere already.
        """
        events = self._crud.repository.control_read(heinzel).events
        if leaves_by(events) is not None or is_retired(events):
            msg = "This Heinzel doesn't work here, so it can't move from here"
            raise HeinzelError(msg)
        if problem := self._problem(connection):
            raise HeinzelError(problem)
        one = self._between.store.connection(connection)
        name = one.name if one is not None else ""
        self._moves.going.begin(heinzel, connection, self._crud.snapshot(heinzel, limit=1).name, name)
        self._between.rounds.nudge()
        return name

    def named(self, name: str) -> str:
        """The connection to the workspace that is called so.

        Raises:
            HeinzelError: If there is none; it names those there are.
        """
        homes = self.homes()
        found = [each for each in homes if each.name.casefold() == name.strip().casefold()]
        if len(found) != 1:
            there = ", ".join(each.name for each in homes)
            msg = f"There is no workspace called {name.strip()}. " + (
                f"You can move to: {there}" if there else "This workspace is connected to no other one"
            )
            raise HeinzelError(msg)
        return found[0].connection

    def stay(self, heinzel: str) -> None:
        """Stop its move, if this side still can; otherwise the other one says how it ended."""
        self._moves.going.stay(self._moves.one_of(heinzel).move)
        self._between.rounds.nudge()

    def take_back(self, heinzel: str) -> None:
        """The person knows that it does not live there; nobody else can tell, for the connection is cut.

        Raises:
            HeinzelError: If the connection stands: then that workspace says it itself.
        """
        one = self._moves.one_of(heinzel)
        if self._joined(one.connection):
            msg = f"{one.home} still has to say whether this Heinzel lives there; hz asks again and again"
            raise HeinzelError(msg)
        self._moves.going.take_back(one.move)

    def _joined(self, connection: str) -> bool:
        one = self._between.store.connection(connection)
        return one is not None and one.joined

    def _there(self, connection: str) -> bool:
        one = self._between.store.connection(connection)
        return one is not None and one.there

    def view(self, heinzel: str) -> HeinzelMove:
        """Where it lives and how far it is."""
        events = self._crud.repository.control_read(heinzel).events
        own = [each for each in self._moves.store.all_leaving() if each.heinzel == heinzel]
        last = max(own, key=lambda each: each.began, default=None)
        away = leaves_by(events)
        if last is None or (last.over and away is None):
            return self._at_home(heinzel, events, last)
        joined = self._joined(last.connection)
        way = {"asked": "waits", "packed": "packs", "settling": "asks"}.get(last.state, "elsewhere")
        return HeinzelMove.model_validate(
            {
                "way": way,
                "to": last.home,
                "connection": last.connection if joined else "",
                "can_stay": way in {"waits", "packs"} and not last.back,
                "can_take_back": way == "asks" and not joined,
                "says": _together(
                    _says(last, way, joined=joined, there=self._there(last.connection)),
                    self._moves.places_told.of(last.move)
                    if way == "elsewhere" and self._moves.now() - last.changed < _TOLD_FOR
                    else "",
                ),
                "homes": [],
                "moved_in": None,
            }
        )

    def _at_home(self, heinzel: str, events: "list[SessionEvent]", last: "Leaves | None") -> HeinzelMove:
        fresh = last is not None and last.state == "stays" and self._moves.now() - last.changed < _RECENT
        came = max(
            (each for each in self._moves.store.all_coming() if each.here == heinzel and each.begun),
            key=lambda each: each.began,
            default=None,
        )
        new = came.move if came is not None and self._moves.now() - came.changed < _RECENT else ""
        return HeinzelMove(
            way="here",
            to="",
            connection="",
            can_stay=False,
            can_take_back=False,
            says=_together(
                f"It did not move to {last.home}: {last.why}" if fresh and last is not None and last.why else "",
                self._moves.says_of_places(heinzel, new) if came is not None else "",
            ),
            homes=[] if is_retired(events) else self.homes(),
            moved_in=moved_in(self._kernel, self._crud, heinzel, events),
        )


def _together(*says: str) -> str:
    return ". ".join(filter(None, says))


def _says(one: "Leaves", way: str, *, joined: bool, there: bool) -> str:
    if way == "waits" and not there:
        return f"It moves to {one.home} once {one.home} is there again, and works here until then"
    if way == "waits":
        return f"It moves to {one.home} as soon as it has answered and nothing else of it goes on"
    if way == "packs":
        return f"It is on its way to {one.home} and does nothing until it is there"
    if way == "asks" and joined:
        return f"{one.home} has all its things and says next that it lives there; until then it does nothing here"
    if way == "asks":
        return (
            f"The connection to {one.home} was cut before it said whether this Heinzel lives there. Look there: only "
            "if it doesn't, take it back here"
        )
    return f"It lives on {one.home} now" + (f". {one.why}" if one.why else "")


def register_move_operations(module: Module) -> None:
    """Declare what a person does with a Heinzel that moves."""
    module.service(Removals, Removals)

    @module.operation(private=True, heads={"web"}, audience="everyday")
    def heinzel_move(service: Removals, current: CurrentUser, heinzel: Identity) -> HeinzelMove:
        """Show where a Heinzel lives and how far its move is.

        Raises:
            HeinzelError: If it isn't you.
        """
        only_yours(current)
        return service.view(heinzel)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def heinzel_move_start(
        service: Removals, current: CurrentUser, heinzel: Identity, connection: Which
    ) -> HeinzelMove:
        """Let a Heinzel move to another of your workspaces, with its chats, jobs and notes.

        Raises:
            HeinzelError: If it isn't your press, or it can't move there now.
        """
        pressed(current)
        service.start(heinzel, connection)
        return service.view(heinzel)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def heinzel_move_stop(service: Removals, current: CurrentUser, heinzel: Identity) -> HeinzelMove:
        """Let a Heinzel stay that is on its way, if the other workspace has not taken it in yet.

        Raises:
            HeinzelError: If it isn't your press, or it is not on its way.
        """
        pressed(current)
        service.stay(heinzel)
        return service.view(heinzel)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def heinzel_move_take_back(service: Removals, current: CurrentUser, heinzel: Identity) -> HeinzelMove:
        """Say that a Heinzel does not live in the other workspace, after the connection was cut half way.

        Raises:
            HeinzelError: If it isn't your press, or the other workspace can still say it.
        """
        pressed(current)
        service.take_back(heinzel)
        return service.view(heinzel)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def heinzel_move_allow(  # noqa: PLR0913, PLR0917 - who, which list, and the word
        service: Removals,
        sessions: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        heinzel: Identity,
        shown: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$", description="`shown` of the list you saw.")],
        yes: Annotated[bool, Field(description="false: leave all of it out.")] = True,
    ) -> HeinzelMove:
        """Give a Heinzel that moved here again what it was allowed where it lived before.

        Raises:
            HeinzelError: If it isn't your press, or the list is another one by now.
        """
        pressed(current)
        give_again(kernel, sessions, heinzel, shown, yes=yes)
        return service.view(heinzel)


__all__ = ["Removals", "register_move_operations"]
