"""What ends a run before its line stands in the chat: a Stop, something taken back, a paused job (ADR 0224, point 10).

A run waits for its turn, and a command may be asked first, which works in the folder already. The page offers Stop
from the first moment on, so it counts in this time too: the wish is kept, and the run looks for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_stop",
]

from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_records import ENDED, STARTED
from heinzel.modules.heinzel._stop_now import StoppedTurn, message_in
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import StopWatch, ask_to_stop

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel.modules.heinzel._job_journal import JobJournal
    from heinzel.modules.heinzel._job_models import Access
    from heinzel.modules.heinzel._session_crud import SessionCrud

_MOST: Final = 600
"""How many characters the reason of a run may have."""


class StoppedEarlyError(HeinzelError):
    """Its person pressed Stop before the Heinzel began, and needs no notice of it."""


def still_may(journal: "JobJournal", session: str, job_id: str, access: "Access") -> "Callable[[], None]":
    """What a run asks as long as it goes on: it raises when the job is paused or gone, or `access` was taken back."""

    def verify() -> None:
        journal.may_run(session, job_id)
        now = journal.access(session).may
        if any(may not in now for may in access.may):
            msg = "You took back what this Heinzel may use while it ran"
            raise HeinzelError(msg)

    return verify


def early_end(
    crud: "SessionCrud", session: str, run_id: str, verify: "Callable[[], None]", ends: "Callable[[], bool]"
) -> "Callable[[], bool]":
    """What a run asks while its turn has not begun: whether hz is about to stop.

    The answer raises a `HeinzelError` with the reason when its person ended the run: by Stop, or because `verify` says
    that it may not go on.
    """
    pressed, heard = StopWatch(crud.repository, session, interactive_turn_id(run_id)).wanted, list[bool]()

    def over() -> bool:
        if heard or pressed():  # the watch tells of each wish once
            heard.append(True)
            msg = "You stopped it before the Heinzel began"
            raise StoppedEarlyError(msg)
        verify()
        return ends()

    return over


def stopped_early(crud: "SessionCrud", session: str, request: str, origin: str) -> StoppedTurn | None:
    """Keep a Stop for a run whose line is not in the chat yet; None for everything else.

    The caller has checked that the owner asks.

    Raises:
        HeinzelError: If an agent asks, which may end nobody's run.
    """
    events = list(crud.repository.control_read(session).events)
    kinds = {event.kind for event in events if event.key == request}
    if STARTED not in kinds or message_in(events, request) is not None:
        return None
    stopping = ENDED not in kinds and ask_to_stop(crud.repository, session, request, origin)
    return StoppedTurn(session_id=session, request_id=request, stopping=stopping)


def with_told(why: str, told: str) -> str:
    """Why a run has no report, and what that report would have told its person of the folder."""
    return f"{why[: _MOST - len(told) - 2]}\n\n{told}" if told else why


__all__ = ["StoppedEarlyError", "early_end", "still_may", "stopped_early", "with_told"]
