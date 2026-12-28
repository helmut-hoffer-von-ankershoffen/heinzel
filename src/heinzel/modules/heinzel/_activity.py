"""The one-word state of a Heinzel, computed from its journal by fixed precedence, never by the model.

Everything here is a pure read of control-journal envelopes the caller already holds: no private bodies are opened,
so a listing stays one journal read per Heinzel. Absent or malformed data counts as nothing happening, never as an
error, so an unknown Heinzel shows as idle.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from heinzel import SessionEvent
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

Activity = Literal[
    "paused", "stuck", "waiting_for_you", "overloaded", "working", "waiting_on_others", "proud", "asleep", "idle"
]

# First match wins; idle is the fallback when nothing else applies.
PRECEDENCE: tuple[Activity, ...] = (
    "paused",
    "stuck",
    "waiting_for_you",
    "overloaded",
    "working",
    "waiting_on_others",
    "proud",
    "asleep",
)

# More than one run waiting behind the current one is a backlog the Heinzel is not keeping up with.
OVERLOAD_QUEUE = 2
RECENT = timedelta(hours=1)
# The longest any turn may run under an approved grant; a turn still unfinished after it was interrupted.
MAX_TURN_SECONDS = 7200

_FINISHED = frozenset({"message.replied", "interactive.abandoned"})
_FAILED = frozenset({"interactive.abandoned", "agent.schedule-failed"})
_OWNER_APPROVED = frozenset({"approval.issued", "draft.published"})


@dataclass(frozen=True)
class ActivityFacts:
    """What code knows about one Heinzel; each flag is false when its data is absent."""

    paused: bool = False
    stuck: bool = False
    waiting_for_you: bool = False
    overloaded: bool = False
    working: bool = False
    waiting_on_others: bool = False
    proud: bool = False
    asleep: bool = False


def activity(facts: ActivityFacts) -> Activity:
    """Return the first state of the fixed precedence that applies, or idle."""
    for state in PRECEDENCE:
        if getattr(facts, state):
            return state
    return "idle"


@dataclass(frozen=True)
class RunCounts:
    """Counts of runs (turns) projected from journal envelopes alone."""

    runs_last_hour: int = 0
    queued_runs: int = 0
    running: bool = False
    last_run_failed: bool = False
    last_approved_at: datetime | None = None


def run_counts(events: Iterable[SessionEvent], now: datetime) -> RunCounts:
    """Project runs from envelopes: started, finished, queued, failed and the owner's latest approval.

    No liveness probe is taken: a turn started and unfinished for longer than the turn cap counts as failed.
    """
    ordered = list(events)
    started = {e.key: e.ts for e in ordered if e.kind == "interactive.started" and e.key}
    finished = {e.key for e in ordered if e.kind in _FINISHED and e.key}
    open_turns = [at for key, at in started.items() if key not in finished]
    crashed = any(now - at > timedelta(seconds=MAX_TURN_SECONDS) for at in open_turns)
    queued = 0
    for event in ordered:
        message = event.data.get("message_id") if event.kind == "message.accepted" else None
        if isinstance(message, str) and message:
            turn = interactive_turn_id(message)
            queued += turn not in started and turn not in finished
    outcome = next((e for e in reversed(ordered) if e.kind in _FINISHED | _FAILED), None)
    # A turn the person left is decided: the Heinzel is not stuck with it any more.
    failed = outcome is not None and outcome.kind in _FAILED and outcome.data.get("acknowledged") is not True
    approvals = [e.ts for e in ordered if e.kind in _OWNER_APPROVED]
    return RunCounts(
        runs_last_hour=sum(e.kind == "interactive.started" and recently(e.ts, now) for e in ordered),
        queued_runs=queued,
        running=len(open_turns) > 0 and not crashed,
        last_run_failed=crashed or failed,
        last_approved_at=max(approvals, default=None),
    )


def activity_facts(runs: RunCounts, now: datetime, *, paused: bool, waiting: bool) -> ActivityFacts:
    """What its runs say, and whether it is paused or something waits for its person."""
    return ActivityFacts(
        paused=paused,
        stuck=runs.last_run_failed,
        waiting_for_you=waiting,
        overloaded=runs.queued_runs >= OVERLOAD_QUEUE,
        working=runs.running,
        proud=recently(runs.last_approved_at, now),
    )


def recently(moment: datetime | None, now: datetime) -> bool:
    """Whether a moment lies within the last hour, never in the future."""
    return moment is not None and timedelta(0) <= now - moment <= RECENT
