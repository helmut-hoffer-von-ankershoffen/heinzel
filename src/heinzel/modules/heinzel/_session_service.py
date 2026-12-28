"""The sessions as the kernel of an hz gives them: they can ask a Heinzel's AI, which the bare store can't (ADR 0227).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._session_repository",
    "heinzel.modules.heinzel._user_chat",
]

from typing import TYPE_CHECKING

from heinzel.modules.heinzel._job_choice import effort_on
from heinzel.modules.heinzel._key_limit import limits_now
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.modules.heinzel._user_chat import UserChatService

if TYPE_CHECKING:
    from heinzel import CurrentUser
    from heinzel.kernel import Effort, Kernel
    from heinzel.modules.heinzel._job_model import JobModel
    from heinzel.modules.heinzel._job_models import HeinzelJob


class HostedSessions(SessionCrud):
    """The owner's sessions beside the AI their Heinzels work with."""

    def __init__(self, current: "CurrentUser", kernel: "Kernel") -> None:
        """Nothing is asked of the AI here: the service of the chat is made from these sessions."""
        super().__init__(PersonalSessionRepository(current), limits_now)
        self._kernel = kernel

    def with_effort(self, session: str, job: "HeinzelJob", effort: "Effort") -> "JobModel":
        """What a job runs on once only its effort changes, for a card about it.

        Raises:
            HeinzelError: If no Heinzel can work on its AI, or the model of the job doesn't take the effort.
        """
        return effort_on(self._kernel.resolve(UserChatService), self, session, job, effort)


__all__ = ["HostedSessions"]
