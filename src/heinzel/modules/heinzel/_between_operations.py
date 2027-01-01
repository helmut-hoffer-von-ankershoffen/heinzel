"""What a person sees of their other workspaces and decides about them (ADR 0219).

Every change is a press in the signed-in app and comes from nowhere else: not from the command line, MCP or a token, and
never from an agent. So no Heinzel connects workspaces, widens what they share or can ask for it. Looking is the
person's as well: a Heinzel gets the Heinzels of the others from its own tools.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between",
    "heinzel.modules.heinzel._between_crew",
    "heinzel.modules.heinzel._between_erased",
    "heinzel.modules.heinzel._between_keys",
    "heinzel.modules.heinzel._between_messages",
    "heinzel.modules.heinzel._between_reach",
    "heinzel.modules.heinzel._message_road",
    "heinzel.modules.heinzel._message_wakes",
    "heinzel.modules.heinzel._move_between",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._skill_between",
    "heinzel.modules.heinzel._workspace_here",
]

import contextlib
from typing import Annotated, Final

from pydantic import Field

from heinzel import Credentials, CurrentUser, HeinzelError, Kernel, Module, NoticeKind, Notifications
from heinzel.kernel import PRIVATE_WRITE, LocalWebRuntime, McpChatSessions
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_crew import NotesCrew
from heinzel.modules.heinzel._between_erased import NotesErasing
from heinzel.modules.heinzel._between_keys import Keys, in_folder
from heinzel.modules.heinzel._between_messages import BetweenRoad, MessageCargo, cancel_delivery
from heinzel.modules.heinzel._between_models import (
    ConnectionId,
    Handed,
    Invitation,
    KeptMessages,
    Neighbours,
    Offer,
    Shares,
    Together,
    Workspaces,
    WorkspaceView,
)
from heinzel.modules.heinzel._between_reach import Here
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._shared_space import NOTES, shared_folder
from heinzel.modules.heinzel._skill_between import SkillsBetween
from heinzel.modules.heinzel._workspace_here import OwnFacts
from heinzel.spec._between import WorkspaceDoors
from heinzel.spec._between_chats import AUDIENCE, WorkspaceChats

_SETTINGS: Final = "/?settings=workspaces"
AT_THE_APP: Final = frozenset({"web-session", "web-device"})
"""Where a press comes from: the app, signed in on this computer or on a paired device."""
Which = Annotated[ConnectionId, Field(description="The connection, as `workspaces` names it.")]
Share = Annotated[
    Shares,
    Field(description="`everything`: messages, the list and all notes; `handed-over`: only what you hand over."),
]
CodeText = Annotated[str, Field(min_length=1, max_length=2_000, description="The code the other workspace shows.")]
OnOrOff = Annotated[bool, Field(description="true: from now on; false: that ends at once.")]
Lives = Annotated[SessionId, Field(description="The Heinzel over there.")]


def _yours(current: CurrentUser) -> str:
    """The way the owner themselves asks; no agent, and nobody else.

    Raises:
        HeinzelError: If the caller is not the owner, or is an agent.
    """
    context, caller = current.context(), caller_or_none()
    if (
        context.principal != current.owner()
        or PRIVATE_WRITE not in context.permissions
        or (caller is not None and caller.kind != "person")
    ):
        msg = "Only you decide which of your workspaces are connected, and no agent does it for you"
        raise HeinzelError(msg)
    return context.authentication


def _pressed(current: CurrentUser) -> None:
    """Hold a change to a press in the signed-in app.

    Raises:
        HeinzelError: If it comes from anywhere else, also from a chat that is open here from another workspace.
    """
    if _yours(current) not in AT_THE_APP or current.context().audience == AUDIENCE:
        msg = "Workspaces are connected in the app; only a press there counts"
        raise HeinzelError(msg)


only_yours, pressed = _yours, _pressed
"""The same two checks, for the operations beside these."""


def _web_of(kernel: Kernel) -> LocalWebRuntime | None:
    return kernel.resolve(LocalWebRuntime) if kernel.provides(LocalWebRuntime) else None


def _here(kernel: Kernel) -> Here:
    """What a press from another workspace is checked against."""

    def cards(heinzel: str) -> dict[str, str]:
        if not kernel.provides(McpChatSessions):
            return {}
        return {each.card: each.module for each in kernel.resolve(McpChatSessions).cards(heinzel)}

    return Here(cards)


def _tell(kernel: Kernel, title: str, text: str, key: str) -> None:
    """One line for the person; a lost one holds up nothing."""
    with contextlib.suppress(HeinzelError, NotImplementedError):
        notices = kernel.resolve(Notifications)
        notices.emit_once(NoticeKind.HEINZEL, title, text, route=_SETTINGS, command="hz system notify list", key=key)


def register_between_operations(module: Module) -> None:
    """Declare the connections of this workspace and what a person does with them."""
    # Not required: without a connection there is no key, and nobody types one. A throwaway hz doesn't declare it:
    # hz's health check looks for every declared one in the keychain of the Mac it runs on.
    let = (
        None
        if in_folder()
        else module.credential(
            "workspace-connections",
            purpose="The keys of the connections to your other workspaces; hz makes them when you connect two.",
            required=False,
        )
    )

    def between(kernel: Kernel, sessions: SessionCrud, user: CurrentUser, credentials: Credentials) -> Between:
        state_dir = kernel.settings.state_dir
        return Between(
            state_dir,
            sessions,
            user,
            lambda folder: Keys(folder, credentials, let),
            lambda service: MessageCargo(service, lambda: kernel.resolve(MessageWakes)),
            notes=lambda: shared_folder(kernel.settings) / NOTES,
            web=lambda: _web_of(kernel),
            crew=NotesCrew(kernel),
            here=_here(kernel),
            moves=kernel.resolve(Moves),
            skills=lambda: SkillsBetween(kernel),
            tell=lambda title, text, key: _tell(kernel, title, text, key),
            erasing=NotesErasing(kernel),
            own=OwnFacts(kernel, sessions, user),
        )

    def doors(service: Between) -> WorkspaceDoors:
        return service

    def chats(service: Between) -> WorkspaceChats:
        return service.chats

    def road(service: Between) -> MessageRoad:
        return BetweenRoad(service)

    module.service(Moves, Moves)
    module.service(Between, between)
    module.service(WorkspaceDoors, doors)
    module.service(WorkspaceChats, chats)
    module.service(MessageRoad, road)
    _connecting(module)
    _connected(module)
    _chatting(module)


def _connecting(module: Module) -> None:
    """How two workspaces become connected: a code here, a look and a press there, a press here."""

    @module.operation(private=True, heads={"web"}, audience="everyday")
    def workspaces(service: Between, current: CurrentUser) -> Workspaces:
        """Show this workspace and the ones it is connected to.

        Raises:
            HeinzelError: If it isn't you.
        """
        _yours(current)
        return service.view()

    @module.operation(private=True, heads={"web"}, audience="everyday")
    def neighbours(service: Between, current: CurrentUser) -> Neighbours:
        """Show the Heinzels that live in your other workspaces, as each was heard of last.

        Raises:
            HeinzelError: If it isn't you.
        """
        _yours(current)
        return Neighbours(heinzels=service.neighbours())

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_rename(
        service: Between,
        current: CurrentUser,
        name: Annotated[str, Field(min_length=1, max_length=64, description="What to call this workspace.")],
    ) -> Workspaces:
        """Call this workspace something else, as long as it is connected to none.

        Raises:
            HeinzelError: If it isn't your press, or the name can't be used.
        """
        _pressed(current)
        service.rename(name)
        return service.view()

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_invite(service: Between, current: CurrentUser, shares: Share = "everything") -> Invitation:
        """Make a code to put into another of your workspaces; it works once, for ten minutes.

        Raises:
            HeinzelError: If it isn't your press, or no connection can be made here.
        """
        _pressed(current)
        return service.invite(shares)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_code_read(service: Between, current: CurrentUser, code: CodeText) -> Offer:
        """Show which workspace made a code and what it wants to share; nothing is sent.

        Raises:
            HeinzelError: If it isn't your press, or this is no code.
        """
        _pressed(current)
        return service.look(code)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_join(
        service: Between, current: CurrentUser, code: CodeText, shares: Share = "everything"
    ) -> WorkspaceView:
        """Connect to the workspace that made this code; it still needs your press there.

        Raises:
            HeinzelError: If it isn't your press, or that workspace does not take it.
        """
        _pressed(current)
        return service.join(code, shares)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_accept(
        service: Between,
        current: CurrentUser,
        connection: Which,
        shown: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$", description="`shown` of what you saw.")],
    ) -> WorkspaceView:
        """Say yes to the workspace that used your code.

        Raises:
            HeinzelError: If it isn't your press, or it is not what you were shown.
        """
        _pressed(current)
        return service.accept(connection, shown)


def _connected(module: Module) -> None:
    """What a person does with a connection that is there."""

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def message_cancel(
        service: Between,
        current: CurrentUser,
        connection: Which,
        message: Annotated[RequestId, Field(description="The message waiting for that workspace.")],
    ) -> Workspaces:
        """Stop further attempts to deliver a message waiting for a Mac.

        Raises:
            HeinzelError: If it isn't your press, the message has left or a transfer is in progress.
        """
        _pressed(current)
        cancel_delivery(service, connection, message)
        return service.view()

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_cut(service: Between, current: CurrentUser, connection: Which) -> Workspaces:
        """End a connection: nothing goes over from then on, and the copies of notes that are here stay.

        Raises:
            HeinzelError: If it isn't your press, or there is no such connection.
        """
        _pressed(current)
        service.cut(connection)
        return service.view()

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_hand_over(  # noqa: PLR0913, PLR0917 - what, to whom, on or off
        service: Between,
        current: CurrentUser,
        connection: Which,
        kind: Annotated[Handed, Field(description="A note, or a Heinzel that can then be written to from there.")],
        what: Annotated[str, Field(min_length=1, max_length=400, description="The note's file, or the Heinzel.")],
        on: Annotated[bool, Field(description="false: stop handing it over.")] = True,
    ) -> None:
        """Hand a note or a Heinzel over to a workspace that gets only what you hand over.

        Raises:
            HeinzelError: If it isn't your press, or there is no such note or Heinzel.
        """
        _pressed(current)
        service.hand_over(connection, kind, what, on=on)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_allow(
        service: Between,
        current: CurrentUser,
        connection: Which,
        what: Annotated[Together, Field(description="The same skills on both, or Heinzels that move.")],
        on: Annotated[bool, Field(description="false: stop it; what has arrived there stays there.")],
    ) -> WorkspaceView:
        """Switch on or off that a workspace has the same skills as this one, or that Heinzels move there.

        Raises:
            HeinzelError: If it isn't your press, or that workspace gets only what you hand over.
        """
        _pressed(current)
        return service.allow(connection, what, on=on)


def _chatting(module: Module) -> None:
    """Chats with Heinzels of other workspaces (ADR 0243): the two switches, and what waits for one that is away."""

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_chats_let(
        service: Between,
        current: CurrentUser,
        connection: Which,
        on: OnOrOff,
        shown: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$", description="`shown` of what you saw.")],
    ) -> WorkspaceView:
        """Let another workspace of yours open the chats of this one without a sign-in, or end that.

        Raises:
            HeinzelError: If it isn't your press here, or it is not what you were shown.
        """
        _pressed(current)
        return service.let_chats(connection, shown, on=on)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def workspace_chats_show(service: Between, current: CurrentUser, connection: Which, on: OnOrOff) -> WorkspaceView:
        """Open the chats of another workspace here, or not; then what waits for it never goes.

        Raises:
            HeinzelError: If it isn't your press, or there is no such connection.
        """
        _pressed(current)
        return service.show_chats(connection, on=on)

    @module.operation(private=True, heads={"web"}, audience="everyday")
    def kept_messages(
        service: Between,
        current: CurrentUser,
        connection: Which,
        lives: Lives,
    ) -> KeptMessages:
        """Show what you wrote to a Heinzel of another workspace that waits here until that one is there.

        Raises:
            HeinzelError: If it isn't you.
        """
        _yours(current)
        return service.chats.kept(connection, lives)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def kept_message_drop(
        service: Between,
        current: CurrentUser,
        connection: Which,
        request_id: Annotated[RequestId, Field(description="The message.")],
    ) -> None:
        """Take back a message that waits here; one that got through already stands in the chat all the same.

        Raises:
            HeinzelError: If it isn't your press.
        """
        _pressed(current)
        service.store.kept_no_more(connection, request_id)


__all__ = ["only_yours", "pressed", "register_between_operations"]
