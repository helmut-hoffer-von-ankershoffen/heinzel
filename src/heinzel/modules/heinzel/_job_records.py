"""What the journal's records say about a Heinzel's jobs, without opening a body: events in, facts out (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._turn_activity"]

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import SessionEvent
from heinzel.modules.heinzel._message_run import MessageJobRun
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import SessionMessage

ROLE: Final = "job.role"
ASKED: Final = "job.asked"
ANSWERED: Final = "job.answered"
PAUSED: Final = "job.paused"
RESUMED: Final = "job.resumed"
REMOVED: Final = "job.removed"
STARTED: Final = "job.started"
"""A run began. Its key is the run, so one time of one job can begin only once, also after a crash."""
ENDED: Final = "job.ended"
TOLD: Final = "job.told"
"""The notice of a run, by the run's key; `held` when the run before had said the same."""
RETIRED: Final = "heinzel.retired"
RESTORED: Final = "heinzel.restored"

PRESSES: Final = frozenset({"web-session", "web-device", "cli"})
"""Where a yes can come from: the signed-in app, a paired device, or a person at a real terminal."""


@dataclass(slots=True)
class Facts:
    """What the records say, before any body is read."""

    role: SessionEvent | None = None
    approved: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    """The asked record of each approved job, by job id."""
    paused: set[str] = field(default_factory=set[str])
    since: dict[str, datetime] = field(default_factory=dict[str, datetime])
    """Since when each approved job may run: the latest yes, or the end of its latest pause."""
    open: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    """The asked record of each question that waits, by ask id."""
    order: dict[str, None] = field(default_factory=dict[str, None])


def facts_of(events: Iterable[SessionEvent]) -> Facts:  # noqa: C901, PLR0912 - one branch for each kind of record
    """Go through the records once; the newest word counts."""
    facts = Facts()
    for event in events:
        data = event.data
        job = data.get("job_id")
        if event.kind == RETIRED:
            facts.paused |= set(facts.approved)  # a restore needs no new yes, but the person starts them again
        elif event.kind == ROLE:
            facts.role = event
        elif event.kind == ASKED and event.key:
            if isinstance(job, str):
                _close(facts, job)
                facts.order.setdefault(job)
            facts.open[event.key] = event
        elif event.kind == ANSWERED and event.key:
            asked = facts.open.pop(event.key, None)
            if asked is None or not isinstance(job := asked.data.get("job_id"), str):
                continue
            yes = data.get("yes") is True and data.get("origin") in PRESSES
            if yes and data.get("digest") == asked.data.get("digest"):
                facts.approved[job], facts.since[job] = asked, event.ts
            elif job not in facts.approved:
                facts.order.pop(job, None)
        elif not isinstance(job, str):
            continue
        elif event.kind == PAUSED and job in facts.approved:
            facts.paused.add(job)
        elif event.kind == RESUMED:
            facts.paused.discard(job)
            facts.since[job] = event.ts
        elif event.kind == REMOVED:
            _close(facts, job)
            facts.approved.pop(job, None)
            facts.since.pop(job, None)
            facts.paused.discard(job)
            facts.order.pop(job, None)
    return facts


def _close(facts: Facts, job: str) -> None:
    for ask in [key for key, asked in facts.open.items() if asked.data.get("job_id") == job]:
        del facts.open[ask]


def open_asks(events: Iterable[SessionEvent]) -> int:
    """How many questions wait for the person; none of a retired Heinzel."""
    retired, found = False, list(events)
    for event in found:
        if event.kind in {RETIRED, RESTORED}:
            retired = event.kind == RETIRED
    return 0 if retired else len(facts_of(found).open)


def outcome_of(started: SessionEvent, ended: SessionEvent | None, now: datetime) -> str:
    """How a run stands: one without an end after its longest time was cut off, so it failed."""
    if ended is not None:
        return str(ended.data.get("outcome", "failed"))
    return "running" if now <= datetime.fromisoformat(str(started.data["until"])) else "failed"


def with_runs(
    messages: "Iterable[SessionMessage]", events: Iterable[SessionEvent], now: datetime
) -> "list[SessionMessage]":
    """The messages, each with the job's run it belongs to: by its own id if it asked, by its turn if it answered."""
    runs = _message_runs(events, now)
    return [
        message.model_copy(update={"job_run": runs.get(message.id) or runs.get(message.turn_id or "")})
        for message in messages
    ]


def _message_runs(events: Iterable[SessionEvent], now: datetime) -> dict[str, MessageJobRun]:
    found = list(events)
    ended = {event.key: event for event in found if event.kind == ENDED}
    runs: dict[str, MessageJobRun] = {}
    for event in found:
        if event.kind != STARTED or event.key is None:
            continue
        data = cast("dict[str, Any]", event.data)
        run = MessageJobRun.model_validate(
            {
                "run_id": event.key,
                "job_id": data["job_id"],
                "title": data["title"],
                "meant_for": data["meant_for"],
                "outcome": outcome_of(event, ended.get(event.key), now),
            }
        )
        runs[event.key] = runs[interactive_turn_id(event.key)] = run
    return runs
