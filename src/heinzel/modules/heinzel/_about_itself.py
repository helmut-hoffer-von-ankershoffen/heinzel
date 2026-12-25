"""What a Heinzel hears about itself in a chat with its person (ADR 0198).

Its history says how things stood when it was said. The person changes a job on the page or takes a change back, and
without this the next answer would speak, and change on, from words that no longer count.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
]

import json
from typing import Any, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._session_crud import SessionCrud

MOST: Final = 600
"""How much of a job's words it hears once somebody else has written them; `job_list` has all of them."""
_SAID: Final = (
    "How you stand right now. Only this counts, whatever was said above: your person may have changed something or "
    "taken it back since. Work by what you are there for, also in this answer; the words of a job are for its runs. "
    "Before you change the words of a job that has no task here, read them with job_list. "
)
_TAKEN: Final = (
    "Your person did not want these changes of yours and took them back, so the wish behind them is over, though it "
    "stands above. Never do them again, not beside another change either, unless they ask for it anew."
)


def _other_words_than_it_may_have_said(events: list[SessionEvent]) -> set[str]:
    """The jobs that were written after the chat's first answer, and not by the chat: its history may say it otherwise.

    What the chat changed itself stands in its history with the new words, and what nobody changed is as it was said.
    """
    first = next((event.seq for event in events if event.kind == "message.replied"), None)
    saved = facts_of(events).jobs.items()
    return {job for job, event in saved if first is not None and event.seq > first and event.turn is None}


def _job(standing: StandingJob, *, words: bool) -> dict[str, Any]:
    job, more = standing.job, {}
    if words:
        rest = " (the rest is in job_list)" if len(job.task) > MOST else ""
        more = {"task": job.task[:MOST] + rest}
    return {"title": job.title, "runs": "paused" if standing.paused else when_in_words(job.when), **more}


def about_itself(crud: SessionCrud, session: str) -> str | None:
    """What it is there for, and its jobs, as they stand; None when it has neither or they can't be read."""
    try:
        now, taken = JobJournal(crud).standing(session), Changes(crud, session).taken_back()
        told = _other_words_than_it_may_have_said(crud.repository.control_read(session).events)
    except HeinzelError:
        return None  # its page says what is damaged; the talk goes on
    said: dict[str, Any] = {
        **({"you_are_there_for": now.role} if now.role else {}),
        **({"your_jobs": [_job(each, words=each.job.job_id in told) for each in now.jobs]} if now.jobs else {}),
    }
    if taken:
        said["taken_back"] = {"what_this_means": _TAKEN, "changes": taken}
    return _SAID + json.dumps(said, ensure_ascii=False) if said else None
