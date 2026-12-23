"""Errors for a verified installation whose daemon handover still needs a matching observation."""

from heinzel import HeinzelError


class PendingHandoverError(HeinzelError):
    """The manager did not confirm a request already bound to this verified mutation."""

    def __init__(self, message: str, request_id: str, generation: str) -> None:
        super().__init__(message)
        self.request_id = request_id
        self.generation = generation


class RestoredHandoverError(HeinzelError):
    """A rollback restored and verified the tool, but handing that tool back to the daemon failed."""

    def __init__(self, pending: PendingHandoverError, why: str | None, *, refused: bool) -> None:
        reason = "The new installation did not start and will not be retried." if refused else why
        super().__init__(f"The previous installation was restored. {reason} {pending}")
        self.pending = pending
        self.refused = refused
