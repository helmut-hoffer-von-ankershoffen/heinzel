"""What a Heinzel hears about itself in a chat with its person (ADR 0198).

Its history says how things stood when it was said. The person changes a job on the page or takes a change back, and
without this the next answer would speak, and change on, from words that no longer count.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
]

import json
from typing import Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._session_crud import SessionCrud

MOST: Final = 600
"""How much of a job's words it hears each time; `job_list` has all of them."""
_SAID: Final = (
    "How you stand right now. Only this counts, whatever was said above: your person may have changed something or "
    "taken it back since. The words of a job are for its runs, not for this answer. "
)
_TAKEN: Final = (
    "Your person did not want these changes of yours and took them back, so the wish behind them is over, though it "
    "stands above. Never do them again, not beside another change either, unless they ask for it anew."
)


def _job(standing: StandingJob) -> dict[str, Any]:
    task = standing.job.task
    more = {"more": "the rest is in job_list; read it before you change these words"} if len(task) > MOST else {}
    return {
        "title": standing.job.title,
        "runs": "paused" if standing.paused else when_in_words(standing.job.when),
        "task": task[:MOST],
        **more,
    }


def about_itself(crud: SessionCrud, session: str) -> str | None:
    """What it is there for and its jobs, as they stand; None when it has neither or they can't be read."""
    try:
        now, taken = JobJournal(crud).standing(session), Changes(crud, session).taken_back()
    except HeinzelError:
        return None  # its page says what is damaged; the talk goes on
    said: dict[str, Any] = {
        **({"you_are_there_for": now.role} if now.role else {}),
        **({"your_jobs": [_job(each) for each in now.jobs]} if now.jobs else {}),
    }
    if taken:
        said["taken_back"] = {"what_this_means": _TAKEN, "changes": taken}
    return _SAID + json.dumps(said, ensure_ascii=False) if said else None
