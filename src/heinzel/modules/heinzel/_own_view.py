"""A Heinzel's own schedule as its person sees it: one line for each entry (ADR 0206).

What is over goes from the list. An entry whose last time never came stays a week and says so, for a time that was
promised and did not come must not vanish without a word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_runs_on",
    "heinzel.modules.heinzel._own_entries",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_standing",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._rule_models",
]

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_runs_on import runs_on_in
from heinzel.modules.heinzel._own_entries import entries_of
from heinzel.modules.heinzel._own_journal import used_up
from heinzel.modules.heinzel._own_models import OwnState, OwnTime, OwnTimes, OwnWhen
from heinzel.modules.heinzel._own_page_models import watches
from heinzel.modules.heinzel._own_records import OwnFacts, own_facts
from heinzel.modules.heinzel._own_standing import standing_entry
from heinzel.modules.heinzel._own_times import Kept, due, line_of, next_at
from heinzel.modules.heinzel._rule_marks import without_ruled
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._job_runs_on import RunsOn

SAID_FOR: Final = timedelta(days=7)
"""How long an entry that ended without its last time still says so."""


def own_times(
    crud: SessionCrud, session: str, *, standing: bool = True, hears_all: bool = True, kernel: "Kernel | None" = None
) -> OwnTimes:
    """What stands now, as the list shows it; `standing`: also what hz set for every Heinzel, such as its night.

    Without `hears_all`, for an agent, the runs of tasks on a trigger never were (ADR 0264). With the `kernel` each
    entry says what it wakes on.
    """
    now, events = datetime.now(UTC), crud.repository.control_read(session).events
    if not hears_all:
        events = without_ruled(events)
    facts = own_facts(events)
    every = entries_of(crud, session, events, now)
    wanted = every if standing else [each for each in every if standing_entry(each.entry.entry_id) is None]
    shown = [each for each in wanted if _stands(each, now)]
    runs = runs_on_in(kernel, crud, session) if shown else None
    last = next(iter(JobJournal(crud).runs(session, events=events)), None)
    return OwnTimes(
        session_id=session,
        entries=[_time(each, facts, now, runs) for each in shown],
        today=facts.woke_on(now),
        last_run=f"{last.run_id} {last.outcome}" if last is not None else "",
        works=last is not None and last.outcome == "running",
    )


def _stands(each: Kept, now: datetime) -> bool:
    return not each.over(now) or (each.missed(now) is not None and now - each.ended(now) < SAID_FOR)


def _can_switch(when: OwnWhen) -> bool:
    """Whether it has another side to go back to."""
    aside = getattr(when, "aside", None)  # as with `rule_in`
    return aside is not None and (aside.rule if rule_in(when) is None else aside.schedule) is not None


def _time(each: Kept, facts: OwnFacts, now: datetime, runs: "RunsOn | None") -> OwnTime:
    entry, pause = each.entry, each.entry.pause
    standing = standing_entry(entry.entry_id) is not None
    waits = not standing and due(each, now) is not None and bool(used_up(each, facts, now))
    state: OwnState = "missed" if each.over(now) else "paused" if entry.rests(now) else "waits" if waits else "on"
    line = line_of(each, now)
    return OwnTime(
        entry_id=entry.entry_id,
        line=line[:1].upper() + line[1:],
        prompt="" if standing else entry.prompt,
        state=state,
        runs_on=runs.of(entry.as_job) if runs is not None and not standing else None,
        next_at=next_at(each, now) if not watches(entry.when) else None,
        rule=rule_in(entry.when),
        can_switch=_can_switch(entry.when),
        done=each.standing.used,
        by_person=entry.rests(now) and pause is not None and pause.by == "person",
        after_reading=entry.after_reading,
        standing=standing,
        with_sound=None if standing or entry.tell == "never" else entry.with_sound,
    )
