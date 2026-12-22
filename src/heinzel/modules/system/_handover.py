"""Errors for a verified installation whose daemon handover still needs a matching observation."""

from heinzel import HeinzelError
from heinzel.modules.system._trial_start import TrialStart


class PendingHandoverError(HeinzelError):
    """The manager did not confirm a request already bound to this verified mutation."""

    def __init__(self, message: str, request_id: str, generation: str) -> None:
        super().__init__(message)
        self.request_id = request_id
        self.generation = generation


class RestoredHandoverError(HeinzelError):
    """A rollback restored and verified the tool, but handing that tool back to the daemon failed."""

    def __init__(
        self,
        pending: PendingHandoverError,
        why: str | None,
        *,
        refused: bool,
        tried: tuple[str, TrialStart] | None = None,
    ) -> None:
        reason = "The new installation did not start and will not be retried." if refused else why
        reason = reason or "The new installation did not finish starting and is tried again later."
        super().__init__(f"The previous installation was restored. {reason} {pending}")
        self.pending = pending
        self.refused = refused
        self.tried = tried
        """The version whose trial start failed, and how it went (`TrialStart`); None when that isn't why."""
