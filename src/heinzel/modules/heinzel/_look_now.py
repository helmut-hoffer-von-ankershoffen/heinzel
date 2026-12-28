"""How a Heinzel looks today: with what the app's theme draws otherwise, and beside a question of its person (ADR 0220).

Asked for the colour of its hat, one had to call a tool first, and mostly said that it could not tell. So it is told
beside the first message of a talk and again when it looks different, and the line stays with its message: a line in
front of the talk would have the AI read all of it anew (ADR 0203).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._older_in_memory",
]

import contextlib
import logging
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError, OperationLet, ThemeLet
from heinzel.modules.heinzel._look_words import Dress, whole_look
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

LOOK: Final = "How you look: "
"""How the line about its look begins; the instructions name it (`_crew_schemas.CREW_SAYS`)."""
_LIST: Final = ("system.theme", "list")
_last: Final = dict[str, Dress | None]()


def dress_of(kernel: "Kernel | None") -> Dress | None:
    """What the theme in force draws otherwise; None when it leaves the drawing as it is, as nearly every theme does."""
    if kernel is None:
        return None
    try:
        themed = any(getattr(let.theme, "heinzel", None) is not None for _, let in kernel.lets(ThemeLet))
        _last["dress"] = _in_force(kernel) if themed else None
    except Exception as exc:  # noqa: BLE001 - a theme that can't be read ends no talk
        log_event(logger, "heinzel.look.theme_unread", level=logging.WARNING, error=broke(exc))
    return last_dress()


def last_dress() -> Dress | None:
    """The same as it was found last, for those who have no kernel to ask."""
    return _last.get("dress")


def _in_force(kernel: "Kernel") -> Dress | None:
    """The theme the app shows, as `system.theme` tells it to the app."""
    themes = next((let for at, let in kernel.lets(OperationLet) if (at.qualname, let.name) == _LIST), None)
    if themes is None:
        return None
    theme = next((each for each in kernel.invoke(themes).themes if each.selected), None)
    if theme is None or theme.heinzel is None:
        return None
    return Dress(
        {part: str(colour) for part, colour in theme.heinzel.palette.items()},
        frozenset(theme.heinzel_assets),
        "snow" in theme.heinzel.decorations,
    )


def look_told(
    crud: "SessionCrud",
    session: str,
    events: "Sequence[SessionEvent]",
    before: "Sequence[str]",
    dress: Dress | None = None,
) -> str | None:
    """The line about its look when it says something else than the newest one `before`; None when nothing is new.

    It holds none but hz's own words, so every chat may hear it.
    """
    with contextlib.suppress(HeinzelError, OSError, ValidationError, StopIteration):
        told = LOOK + whole_look(profile_of(crud, session, [*events]).appearance, dress)
        return told if not before or told != before[-1] else None
    return None


__all__ = ["LOOK", "dress_of", "last_dress", "look_told"]
