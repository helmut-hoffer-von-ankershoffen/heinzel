"""The mood on a Heinzel's page, which its person and every other Heinzel can read (ADR 0221, the page: ADR 0218).

The truth stays in the journal. This is a copy to read, so nothing in hz reads it back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._mood",
    "heinzel.modules.heinzel._mood_journal",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._older_in_memory",
]

import logging
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._mood import because
from heinzel.modules.heinzel._mood_journal import mood_in
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger: Final = logging.getLogger(__name__)


def facts_for_page(crud: "SessionCrud", session: str) -> dict[str, str]:
    """What the page says of its mood; nothing in it repeats private data, for every Heinzel can read the page."""
    now = crud.clock().astimezone()
    mood = mood_in(crud, session, now, hears_all=False)
    return {
        "name": profile_of(crud, session).name,
        "mood": mood.mood,
        "because": because(mood, now),
        # The last thing that counted, never the time of looking: else every look would change the page.
        "since": mood.facts[0].at.astimezone().isoformat(timespec="minutes") if mood.facts else "",
        "says": mood.said,
        "why": mood.why,
    }


def told_in_profile(kernel: "Kernel", crud: "SessionCrud", session: str) -> None:
    """Write how the Heinzel is on its page; whatever goes wrong, its work and its answer go on."""
    try:
        Profiles(kernel).told(session, **facts_for_page(crud, session))
    except Exception as exc:  # noqa: BLE001 - the page is written beside the work, which goes on
        log_event(logger, "heinzel.mood.not.written", level=logging.WARNING, error=broke(exc))
