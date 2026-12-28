"""Retiring a Heinzel and bringing it back, by its person alone (ADR 0049); whatever it still runs ends with it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._commands", "heinzel.modules.heinzel._session_crud"]

from typing import Annotated

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import PRIVATE_WRITE
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId, SessionSnapshot
from heinzel.services.core import _jobs_changed

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]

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


def register_lifecycle_operations(module: Module) -> None:
    """Retire and restore: reversible, history kept (ADR 0049 §7); deleting for good is separate work."""

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def retire(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, request_id: Request
    ) -> SessionSnapshot:
        """Retire this Heinzel: hidden from your list, never woken, history kept; `restore` undoes it."""
        retired = service.retire(session_id, request_id, origin=_lifecycle_origin(current))
        Commands(kernel, service, session_id).end_all("retired")
        _jobs_changed.tell(kernel.settings.state_dir)
        return retired

    @module.operation(private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday")
    def restore(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, request_id: Request
    ) -> SessionSnapshot:
        """Bring a retired Heinzel back with its history; its schedules wait, paused, for a new approval."""
        restored = service.retire(session_id, request_id, retired=False, origin=_lifecycle_origin(current))
        _jobs_changed.tell(kernel.settings.state_dir)
        return restored


__all__ = ["register_lifecycle_operations"]
