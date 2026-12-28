"""Making a Heinzel, its name and look, and by its person alone retiring it and bringing it back (ADR 0049).

Whatever it still runs ends as it is retired. After each of these every open window hears that it has to look.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._commands", "heinzel.modules.heinzel._session_crud"]

from typing import Annotated, Any

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import PRIVATE_WRITE
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId, SessionId, SessionSnapshot
from heinzel.services.core import _jobs_changed

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
Appearance = Annotated[
    HeinzelAppearance | None,
    Field(description="The complete personal appearance overrides; null leaves the current look unchanged."),
]

_HUMAN_ORIGINS = frozenset({"cli", "api-bearer", "web-session", "web-device"})


def _lifecycle_origin(current: CurrentUser) -> str:
    """The human-facing head the owner retires or restores through; anything else is refused.

    Raises:
        HeinzelError: If the caller is not the authenticated owner through the CLI or the private web API.
    """
    context = current.context()
    if (
        context.authentication not in _HUMAN_ORIGINS
        or context.principal != current.owner()
        or PRIVATE_WRITE not in context.permissions
    ):
        msg = "Retiring or restoring a Heinzel requires its owner through the CLI or the app"
        raise HeinzelError(msg)
    return context.authentication


def _told(kernel: Kernel, now: SessionSnapshot) -> SessionSnapshot:
    """How it is now, once every open window was told to look."""
    _jobs_changed.tell(kernel.settings.state_dir)
    return now


def register_new_chat(module: Module) -> None:
    """Declare making one."""

    @module.operation(private=True, read_only=False, audience="everyday", agents="propose")
    def new_chat(
        service: SessionCrud,
        kernel: Kernel,
        request_id: Request,
        name: Annotated[
            str, Field(description="Your personal display name for this Heinzel.", min_length=1, max_length=100)
        ] = "New Heinzel",
        appearance: Appearance = None,
    ) -> SessionSnapshot:
        """Create a durable personal Heinzel with an idempotent request, name and look."""
        return _told(kernel, service.new_chat(request_id, name, appearance))


def register_profile(module: Module) -> None:
    """Declare another name or look."""

    @module.operation(private=True, read_only=False, audience="everyday", agents="propose")
    def profile(  # noqa: PLR0913 - flat private HTTP body binds request identity and optimistic profile revision
        service: SessionCrud,
        kernel: Kernel,
        session_id: Identity,
        request_id: Request,
        expected_revision: Annotated[
            int, Field(description="The exact profile_revision you last read.", strict=True, ge=1)
        ],
        *,
        name: Annotated[
            str | None,
            Field(description="The new personal display name; null leaves it unchanged.", min_length=1, max_length=100),
        ] = None,
        appearance: Appearance = None,
        parts: Annotated[
            list[str] | None,
            Field(
                description="Only these are changed, on top of how it stands now, so a newer revision refuses nothing: "
                "name, or parts of the look such as hat. Null: all you give, and only over that exact revision."
            ),
        ] = None,
    ) -> SessionSnapshot:
        """Save this Heinzel's name or look against the exact profile revision you saw, or only the parts you name."""
        only: dict[str, Any] = {} if parts is None else {"parts": parts}  # an hz in memory may know none yet
        change = service.profile(session_id, request_id, expected_revision, name=name, appearance=appearance, **only)
        return _told(kernel, change)


def register_lifecycle_operations(module: Module) -> None:
    """Retire and restore: reversible, history kept (ADR 0049 §7); deleting for good is separate work."""

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def retire(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, request_id: Request
    ) -> SessionSnapshot:
        """Retire this Heinzel: hidden from your list, never woken, history kept; `restore` undoes it."""
        retired = service.retire(session_id, request_id, origin=_lifecycle_origin(current))
        Commands(kernel, service, session_id).end_all("retired")
        return _told(kernel, retired)

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def restore(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, request_id: Request
    ) -> SessionSnapshot:
        """Bring a retired Heinzel back with its history; its schedules wait, paused, for a new approval."""
        return _told(kernel, service.retire(session_id, request_id, retired=False, origin=_lifecycle_origin(current)))


__all__ = ["register_lifecycle_operations", "register_new_chat", "register_profile"]
