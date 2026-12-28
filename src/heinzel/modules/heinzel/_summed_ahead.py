"""A summary that is written before anybody needs it, so that no question waits for one (ADR 0203).

After an answer hz looks how long the talk is. At three quarters of its room it has the older part summed up, all but
the newest quarter, and keeps that beside the talk. The talk goes along as it is until the room is full. Then the
summary takes the place of the older part, and by that time the newest half stands word for word. Used at once it would
leave room for a few messages only, and the AI would read the talk anew after each of them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_history",
]

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from heinzel import SessionEvent
from heinzel.modules.heinzel._turn_history import SUMMARY, Summary, kept_summary

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

AHEAD: Final = "ahead"
"""The mark of a summary that waits. An older hz passes over the mark and uses the summary at once."""
THEIR_FILES: Final = "files_they_gave"
"""Beside a summary: the files of the part it covers."""
AGAIN_AFTER: Final = 4
"""So many messages of the person's after one that failed hz tries again."""


def in_use(event: SessionEvent) -> bool:
    """Whether the event is a summary that has taken the place of the older part, not one that failed or waits."""
    return event.kind == SUMMARY and event.data.get("failed") is not True and event.data.get(AHEAD) is not True


def prepared(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], used: Summary | None
) -> tuple[Summary, SessionEvent] | None:
    """The summary that waits and the event to keep once it is used; None when it covers no more than the `used` one."""
    waits = next((each for each in reversed(events) if each.kind == SUMMARY and each.data.get(AHEAD) is True), None)
    if waits is None:
        return None
    event = waits.model_copy(update={"data": {key: value for key, value in waits.data.items() if key != AHEAD}})
    summary = kept_summary(crud, session, [*(each for each in events if each.kind != SUMMARY), event])
    return None if summary is None or (used is not None and summary.through <= used.through) else (summary, event)
