"""What the journal's records say about a Heinzel's jobs, without opening a body: events in, facts out (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import SessionEvent
from heinzel.modules.heinzel._message_run import MessageJobRun
from heinzel.modules.heinzel._move_marks import MOVED, by_a_move
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import SessionMessage

ROLE: Final = "job.role"
SAVED: Final = "job.saved"
"""A job, new or changed; the newest one of its id counts. `paused` says that too, when an Undo wrote it."""
PAUSED: Final = "job.paused"
RESUMED: Final = "job.resumed"
REMOVED: Final = "job.removed"
STARTED: Final = "job.started"
"""A run began. Its key is the run, so one time of one job can begin only once, also after a crash."""
ENDED: Final = "job.ended"
TOLD: Final = "job.told"
"""The notification of a run, by the run's key; `held` when the run before had said the same."""
FOLDER_TOLD: Final = "job.folder-told"
"""The person was told that this Heinzel works in its folder; the key is the yes and all the words a run hears."""
HANDED: Final = "job.run-handed"
"""The process of its own that carries out a run in a folder has taken it, by the run's key; nobody takes it twice."""
ASKED: Final = "heinzel.asked"
JOB_ASKED: Final = "job.asked"
"""A question about a job, the role or another Heinzel. A kind of its own, which an hz from before it passes over: it
could not read the question as `heinzel.asked`, and would then show none of this Heinzel."""
ANSWERED: Final = "heinzel.answered"
TAKEN: Final = "heinzel.access-taken"
"""The person took back all this Heinzel may use."""
CREW: Final = "crew.did"
"""An answer in this chat made, changed or retired another Heinzel, because its person asked for it here (ADR 0220)."""
OFFERED: Final = "crew.undo-offered"
"""An Undo button stands under an answer, for one change hz found itself (ADR 0220)."""
RETIRED: Final = "heinzel.retired"
RESTORED: Final = "heinzel.restored"

QUESTIONS: Final = frozenset({ASKED, JOB_ASKED})
PRESSES: Final = frozenset({"web-session", "web-device"})
"""Where a yes can come from: the signed-in app, on this computer or on a paired device."""
BY_MACOS: Final = "macos"
"""Beside a yes to a folder: the Mac hz runs on asked the person themself (ADR 0199)."""
THEMSELF: Final = (BY_MACOS,)
"""Every way hz knows to ask the person themself; nothing else beside a yes counts as one."""
READERS: Final = PRESSES | {"cli", "api-bearer"}
"""The ways in of the person, not of an agent, who may list the cards of Today all the same."""


@dataclass(slots=True)
class Facts:
    """What the records say, before any body is read."""

    role: SessionEvent | None = None
    jobs: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    """The newest saved record of each job, by job id, oldest job first."""
    paused: set[str] = field(default_factory=set[str])
    until: dict[str, datetime] = field(default_factory=dict[str, datetime])
    """When a paused job starts again by itself; one that somebody has to start is not in here (ADR 0220)."""
    since: dict[str, datetime] = field(default_factory=dict[str, datetime])
    """Since when the times of each job count: its first record, new times, or the end of its latest pause."""
    access: SessionEvent | None = None
    """The question about access the person said yes to last."""
    open: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    """The asked record of each question that waits, by ask id."""


def facts_of(events: Iterable[SessionEvent]) -> Facts:
    """Go through the records once; the newest word counts, and a pause whose time is over is none."""
    facts = Facts()
    for event in events:
        apply(facts, event)
    now = datetime.now(UTC)
    for job, until in [each for each in facts.until.items() if each[1] <= now]:
        del facts.until[job]
        facts.paused.discard(job)
        facts.since[job] = max(until, facts.since[job])
    return facts


def accesses(events: Iterable[SessionEvent]) -> list[tuple[int, SessionEvent | None]]:
    """What the Heinzel could use since which record: the question the person said yes to, or None for nothing at all.

    A retired Heinzel can use nothing until it is restored.
    """
    facts, retired, found = Facts(), False, list[tuple[int, SessionEvent | None]]()
    for event in events:
        apply(facts, event)
        if event.kind in {RETIRED, RESTORED}:
            retired = event.kind == RETIRED
        stands = None if retired else facts.access
        if stands is not (found[-1][1] if found else None):
            found.append((event.seq, stands))
    return found


def apply(facts: Facts, event: SessionEvent) -> None:
    """Let one more record count."""
    if event.kind == ROLE:
        facts.role = event
    elif event.kind == RETIRED:
        if not by_a_move(event):
            facts.paused |= set(facts.jobs)  # after a restore the person starts them again
            facts.until.clear()
    elif event.kind in {TAKEN, MOVED}:
        facts.access = None
    elif event.kind in QUESTIONS and event.key:
        _asked(facts, event.key, event)
    elif event.kind == ANSWERED and event.key:
        _answered(facts, event.key, event)
    elif isinstance(job := event.data.get("job_id"), str):
        _of_a_job(facts, job, event)


def _asked(facts: Facts, ask: str, event: SessionEvent) -> None:
    about, job = event.data.get("about"), event.data.get("job_id")
    if isinstance(about, str) and about != "heinzel":
        # It names all of what it is about, so it takes the older one's place.
        _close(facts, about, job, event)
    if isinstance(instead := event.data.get("instead"), str):
        facts.open.pop(instead, None)  # the same turn put its own card right
    facts.open[ask] = event


def _close(facts: Facts, about: str, job: object, new: SessionEvent | None = None) -> None:
    """Close what waits about the same; `new`: the question that takes its place.

    About another Heinzel, one about a job and one about all of it both stand, and so do new words and a pause of the
    same job. Only the one that would end it takes the others away.
    """

    def meets(old: SessionEvent) -> bool:
        return (
            new is None
            or True in (old.data.get("ends"), new.data.get("ends"))
            or all(old.data.get(what) == new.data.get(what) for what in ("their_job", "state_only", "what"))
        )

    for old in [
        ask
        for ask, event in facts.open.items()
        if (event.data.get("about"), event.data.get("job_id")) == (about, job) and meets(event)
    ]:
        del facts.open[old]


def _answered(facts: Facts, ask: str, event: SessionEvent) -> None:
    asked, data = facts.open.pop(ask, None), event.data
    if (
        asked is not None
        and asked.data.get("about") == "access"
        and (asked.data.get("folder") is not True or data.get("person") in THEMSELF)
        and data.get("yes") is True
        and data.get("origin") in PRESSES
        and data.get("digest") == asked.data.get("digest")
    ):
        facts.access = asked


def _of_a_job(facts: Facts, job: str, event: SessionEvent) -> None:
    if event.kind == SAVED:
        if job not in facts.jobs or event.data.get("new_times") is not False:
            facts.since[job] = event.ts
        facts.jobs[job] = event
        if (paused := event.data.get("paused")) is not None:  # an Undo brings back the words and this in one record
            _pause(facts, job, event, paused=paused is True)
    elif job not in facts.jobs:
        return
    elif event.kind in {PAUSED, RESUMED}:
        _pause(facts, job, event, paused=event.kind == PAUSED)
    elif event.kind == REMOVED:
        del facts.jobs[job], facts.since[job]
        facts.paused.discard(job)
        facts.until.pop(job, None)
        _close(facts, "job", job)


def _pause(facts: Facts, job: str, event: SessionEvent, *, paused: bool) -> None:
    facts.until.pop(job, None)
    if paused:
        facts.paused.add(job)
        if isinstance(until := event.data.get("until"), str):
            facts.until[job] = datetime.fromisoformat(until)
    else:
        facts.paused.discard(job)
        facts.since[job] = event.ts


def open_asks(events: Iterable[SessionEvent]) -> int:
    """How many questions wait for the person; none of a retired Heinzel."""
    from heinzel.modules.heinzel._job_limit import day_asked  # noqa: PLC0415 - it reads the kinds of this file
    from heinzel.modules.heinzel._outside_ask import outside_asked  # noqa: PLC0415 - as above
    from heinzel.modules.heinzel._own_ask import own_asked  # noqa: PLC0415 - as above
    from heinzel.modules.heinzel._search_journal import waiting  # noqa: PLC0415 - it reads the chat, which reads this
    from heinzel.modules.heinzel._talk_ask import talk_asked  # noqa: PLC0415 - as above

    retired, found = False, list(events)
    for event in found:
        if event.kind in {RETIRED, RESTORED}:
            retired = event.kind == RETIRED
    beside = sum(each(found) is not None for each in (day_asked, talk_asked, waiting))
    return 0 if retired else len(facts_of(found).open) + len(own_asked(found)) + len(outside_asked(found)) + beside


def outcome_of(started: SessionEvent, ended: SessionEvent | None, now: datetime) -> str:
    """How a run stands: one without an end after its longest time was cut off, so it failed."""
    if ended is not None:
        return str(ended.data.get("outcome", "failed"))
    return "running" if now <= datetime.fromisoformat(str(started.data["until"])) else "failed"


def with_runs(
    messages: "Iterable[SessionMessage]", events: Iterable[SessionEvent], now: datetime
) -> "list[SessionMessage]":
    """The messages, each with the job's run it belongs to: by its own id if it asked, by its turn if it answered.

    An answer also says whether the Heinzel changed itself or a job in its turn, so that Undo can stand below it.
    """
    found = list(events)
    runs, changed = _message_runs(found, now), {e.turn for e in found if _by_the_heinzel(e)} - {None}
    reached = {e.turn for e in found if e.kind == HAND_DID} - {None}
    return [
        message.model_copy(
            update={
                "job_run": runs.get(message.id) or runs.get(message.turn_id or ""),
                "changed": message.role == "assistant" and message.turn_id in changed,
                "reached_out": (message.role == "assistant" and message.turn_id in reached) or None,
            }
        )
        for message in messages
    ]


HAND_DID: Final = "hand.did"
"""What it did in its person's calendar or files (`_hands_journal`, which this list need not load)."""


def _by_the_heinzel(event: SessionEvent) -> bool:
    """Also what its person had taken back with a word: that can be taken back below the answer, like any change."""
    back = event.data.get("undoes") or event.data.get("undoes_part")
    return event.kind in {CREW, OFFERED} or event.data.get("by") == "heinzel" or bool(back)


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


_AT_NIGHT: Final = frozenset(("own.began", "dream.ended", "dream.undone", "job.used", "ai.asked", "ai.billed"))
"""What hz notes down for itself, above all at night; whatever a run or an answer does has records of its own."""


def last_happened(events: Sequence[SessionEvent]) -> datetime:
    """When something last happened to a Heinzel; a list in this order is in the morning as its person left it."""
    return next((event.ts for event in reversed(events) if event.kind not in _AT_NIGHT), events[-1].ts)
