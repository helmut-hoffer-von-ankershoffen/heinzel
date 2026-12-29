"""Which runs belong to a task on a trigger, and what an agent reads without them (ADR 0264).

When such a run comes says that something turned: with a rule about home, that somebody came or left. So a run is
marked when it begins, and stays marked when its task is changed or dropped. For whoever is not the person, the records
are read without all that such a run wrote.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._job_records import ENDED, STARTED
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

BY_RULE: Final = "by_rule"
"""Stands in the record of a run's start when its task is on a trigger (`_rule_sides.mark_of`)."""


def ruled_runs(events: Iterable[SessionEvent]) -> set[str]:
    """The runs of tasks that were on a trigger when they began, whoever or whatever began them."""
    return {event.key for event in events if event.kind == STARTED and event.key and event.data.get(BY_RULE) is True}


def is_ruled(crud: "SessionCrud", session: str, run_id: str) -> bool:
    """Whether this run belongs to a task on a trigger; also when nobody can tell now, for then hz says less."""
    try:
        return run_id in ruled_runs(crud.repository.control_read(session).events)
    except HeinzelError:
        return True


def runs_by_rule_now(crud: "SessionCrud", session: str) -> bool:
    """Whether the run that began last is one of these and goes on."""
    events = crud.repository.control_read(session).events
    last = next((event.key for event in reversed(events) if event.kind == STARTED and event.key), None)
    over = any(event.kind == ENDED and event.key == last for event in reversed(events))
    return last is not None and not over and last in ruled_runs(events)


def without_ruled(events: list[SessionEvent]) -> list[SessionEvent]:
    """The records without all that such runs wrote, but the Heinzel's profile: that is what it is called now."""
    if not (runs := ruled_runs(events)):
        return events
    its = runs | {interactive_turn_id(run) for run in runs}
    return [
        event
        for event in events
        if event.kind.startswith("profile.")
        or its.isdisjoint({event.key, event.turn, _text(event, "message_id"), _text(event, "run_id")})
    ]


def _text(event: SessionEvent, name: str) -> str | None:
    value = event.data.get(name)
    return value if isinstance(value, str) else None


__all__ = ["BY_RULE", "is_ruled", "ruled_runs", "runs_by_rule_now", "without_ruled"]
