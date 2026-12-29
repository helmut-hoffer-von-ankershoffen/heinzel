"""One row of the list of all Heinzels; the news about one of them carries the very same (`_news_rows`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._activity",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._mood_journal",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._session_state",
]

from datetime import datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError, SessionHead
from heinzel.modules.heinzel._activity import activity, activity_facts, run_counts
from heinzel.modules.heinzel._job_reader import for_who_asks
from heinzel.modules.heinzel._job_records import RESTORED, RETIRED, last_happened, open_asks
from heinzel.modules.heinzel._mood_journal import mood_in
from heinzel.modules.heinzel._never_answered import answerable
from heinzel.modules.heinzel._session_models import SessionSummary
from heinzel.modules.heinzel._session_state import session_state

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


def summary_of(crud: "SessionCrud", head: SessionHead, now: datetime) -> SessionSummary:
    """How this Heinzel stands, from its journal alone; the cards that wait are counted in by `with_cards`.

    Raises:
        HeinzelError: If its journal is damaged.
    """
    if head.problem:
        msg = "A personal Heinzel journal needs repair before listing can be completed"
        raise HeinzelError(msg)
    session = head.session
    events = for_who_asks(crud, crud.repository.control_read(session).events)
    # The three parts of `SessionCrud.listing` that are its own.
    profile, _revision = crud._profile(session, events)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    contracts = crud._contracts(session, events)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    schedule = crud._schedule_view(session, events)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    approved = next((item.version for item in reversed(contracts) if item.status == "approved"), None)
    last = next((event.kind for event in reversed(events) if event.kind in {RETIRED, RESTORED}), None)
    state = session_state(schedule, retired=last == RETIRED)
    runs = run_counts(answerable(crud, session, events), now)
    # Reuses the schedule view already read. Drafts of the deleted captured-write preview stay unread.
    waiting = int(schedule is not None and schedule.status == "proposed") + open_asks(events)
    return SessionSummary(
        session_id=session,
        name=profile.name,
        appearance=profile.appearance,
        state=state,
        last_seq=events[-1].seq,
        updated_at=last_happened(events),
        contract_version=approved,
        waiting_count=waiting,
        runs_last_hour=runs.runs_last_hour,
        queued_runs=runs.queued_runs,
        last_run_failed=runs.last_run_failed,
        last_approved_at=runs.last_approved_at,
        activity=activity(activity_facts(runs, now, paused=state == "paused", waiting=waiting > 0)),
        mood=mood_in(crud, session, now, events=events) if state != "retired" else None,
    )


__all__ = ["summary_of"]
