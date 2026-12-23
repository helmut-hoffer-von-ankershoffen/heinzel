"""A turn's record together with whether it still runs, as one answer (bead f4m7t).

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._session_protocol"]

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_protocol import SessionRepository


def _held(repository: SessionRepository, session: str) -> bool:
    """Whether a turn of this conversation still runs: it holds the main writer, which a stopped one has let go."""
    try:
        with repository.main_writer(session):
            return False
    except HeinzelError:
        return True


def record_and_running(repository: SessionRepository, session: str, turn: str) -> tuple[list[SessionEvent], bool]:
    """The conversation's events, and whether `turn` still runs.

    A turn writes its answer before it lets the conversation go. One that ends between the two questions has therefore
    written it by the second read; told from the first, its answer would count as lost.
    """
    events = list(repository.control_read(session).events)
    if not any(event.kind == "interactive.started" and event.key == turn for event in events):
        return events, False
    if _held(repository, session):
        return events, True
    return list(repository.control_read(session).events), False
