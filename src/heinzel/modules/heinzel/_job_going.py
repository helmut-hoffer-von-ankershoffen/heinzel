"""Whether a run of a job, or of an entry of a Heinzel's own schedule, still goes on (ADR 0194, 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
]

from collections.abc import Iterable
from datetime import UTC, datetime

from heinzel import SessionEvent
from heinzel.modules.heinzel._job_records import ENDED, STARTED, outcome_of


def goes_on(events: Iterable[SessionEvent], job_id: str) -> bool:
    """Whether a run of the job has begun and neither ended nor used up its longest time."""
    found, now = list(events), datetime.now(UTC)
    ended = {event.key for event in found if event.kind == ENDED}
    return any(
        event.kind == STARTED
        and event.data.get("job_id") == job_id
        and event.key not in ended
        and outcome_of(event, None, now) == "running"
        for event in found
    )
