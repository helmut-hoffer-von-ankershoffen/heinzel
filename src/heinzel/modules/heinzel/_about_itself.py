"""What a Heinzel hears about itself in a chat with its person (ADR 0198).

Its history says how things stood when it was said. The person changes a job on the page or takes a change back, and
without this the next answer would speak, and change on, from words that no longer count.

It goes out with every message, so it is short and has a limit: first what was taken back, then what it is there for,
the jobs with their times, and the words of a job only while there is room.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_view",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._turn_talk",
]

import json
from collections.abc import Iterable
from dataclasses import replace
from typing import Any, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew import taken_back_elsewhere
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._move_marks import lives_on
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._said_changes import paused_in_words
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_talk import WHO

ROOM: Final = 48_000
"""How many bytes of JSON a turn hears of its conversation when nobody says otherwise; this takes a quarter at most."""
MOST: Final = 2_000
"""How many bytes of JSON all but the role takes at most."""
WORDS: Final = 600
"""How many letters of a job's words it hears once somebody else has written them; `heinzel_read` has all of them."""
_SAID: Final = (
    "How you stand right now. Only this counts, whatever is said below: your person may have changed something or "
    "taken it back since. Work by what you are there for, also in this answer; the words of a job are for its runs. "
    "Before you change the words of a job that has no task here, read them with heinzel_read. "
)
_TAKEN: Final = (
    "Your person did not want these changes of yours and took them back: that is done, and it is as it was before. So "
    "the wish behind them is over, though it stands in the conversation. Never do them again, not beside another "
    "change either, unless they ask for it anew."
)
_OTHERS: Final = (
    "They work for your person too, as they stand now. A wish about one of them is heinzel_change, never a new one. "
    "Asked who is there or how they are, call heinzel_list first: only it knows their mood and who lives elsewhere. "
    "Told to ask them something, such as how they are, write to them with message_send."
)
_OWN: Final = "When you wake yourself, as it stands now; wake_me changes it and lists your words for it."
_CHANGED: Final = "changed since it was last said in the conversation: heinzel_read has it"
LEFT_OUT: Final = "left out here: it may repeat your person's own data"


def _size(value: object) -> int:
    """How many bytes `value` takes in the text of a message, which is JSON in JSON."""
    return len(json.dumps(json.dumps(value, ensure_ascii=False))) + 2


def _cut(text: str, most: int) -> str:
    """As much of `text` as fits, which says so when it is not all."""
    kept = text
    while kept and _size(text) > most:
        kept = kept[: len(kept) * 9 // 10]
        text = f"{kept.rstrip()} … (heinzel_read has the rest)"
    return text if kept else ""


def _that_fit[T](entries: Iterable[T], room: int) -> tuple[list[T], int]:
    """The first of `entries` that fit into `room`, and what is left of it."""
    kept = list[T]()
    for entry in entries:
        if (size := _size(entry)) > room:
            break
        kept.append(entry)
        room -= size
    return kept, room


def _other_words_than_it_may_have_said(events: list[SessionEvent]) -> set[str]:
    """The jobs that were written after the chat's first answer, and not by the chat: its history may say it otherwise.

    What the chat changed itself stands in its history with the new words, and what nobody changed is as it was said.
    """
    first = next((event.seq for event in events if event.kind == "message.replied"), None)
    saved = facts_of(events).jobs.items()
    return {job for job, event in saved if first is not None and event.seq > first and event.turn is None}


def _job(standing: StandingJob, *, changed: bool) -> dict[str, Any]:
    runs = paused_in_words(standing.until) if standing.paused else when_in_words(standing.job.when)
    return {"title": standing.job.title, "runs": runs, **({"task": _CHANGED} if changed else {})}


def withheld(crud: SessionCrud, session: str, events: list[SessionEvent] | None = None) -> frozenset[tuple[str, str]]:
    """What was written after a read, as a job and its field, or an empty job and `role` or `name`.

    For a chat that may not hear what the Heinzel read (ADR 0193): these words may repeat it. `events`: its journal, if
    it was read already.
    """
    return frozenset((thing[1], what) for thing, what in Changes(crud, session).written_after_a_read(events))


def without_words(standing: StandingJob, hidden: frozenset[tuple[str, str]]) -> StandingJob:
    """The job without the words that are `hidden` from this chat."""
    gone = {what: LEFT_OUT for what in ("title", "task") if (standing.job.job_id, what) in hidden}
    return replace(standing, job=standing.job.model_copy(update=gone)) if gone else standing


def _own(crud: SessionCrud, session: str, *, hears_all: bool) -> list[str]:
    """What it set in its own schedule, a line for each entry; without the words this chat may not hear.

    What hz set for every Heinzel, such as its night, is no part of who it is. `wake_me` and its page show that too.
    """
    try:
        entries = own_times(crud, session, standing=False).entries
    except (HeinzelError, OSError, ValidationError):
        return []  # as above: the talk goes on
    return [f"{each.entry_id}: {LEFT_OUT if each.after_reading and not hears_all else each.line}" for each in entries]


def _that_part(own: list[str], room: int) -> dict[str, Any]:
    """As much of its own schedule as fits into `room`; nothing when nothing does."""
    lines, _ = _that_fit(own, room - _size(_OWN))
    return {"your_own_schedule": {"what_this_means": _OWN, "it_is": lines}} if lines else {}


def about_itself(crud: SessionCrud, session: str, room: int = ROOM, *, hears_all: bool = True) -> str | None:
    """Its name, what it is there for and its jobs, as they stand; None when they can't be read.

    `room`: how many bytes the turn hears of its conversation; `hears_all`: also what may repeat private data.
    """
    try:
        now = JobJournal(crud).standing(session)
        hidden = frozenset[tuple[str, str]]() if hears_all else withheld(crud, session)
        events = crud.repository.control_read(session).events
        taken = Changes(crud, session).taken_back(hidden=hidden)
        taken += taken_back_elsewhere(crud, session, events, hears_all=hears_all)
        other = _other_words_than_it_may_have_said(events)
        name = LEFT_OUT if ("", "name") in hidden else profile_of(crud, session, events).name
    except (HeinzelError, OSError, ValidationError):
        return None  # its page says what is damaged; the talk goes on
    others = Others(JobJournal(crud), session, hears_all=hears_all).as_heard()
    own = _own(crud, session, hears_all=hears_all)
    left = room // 4 - _size(_SAID) - _SPARE - (_size(_TAKEN) if taken else 0) - _size(name)
    said: dict[str, Any] = {"your_name": name} | (home := lives_on(events))
    left -= _size(home)
    taken, rest = _that_fit(taken, min(left, MOST))
    left -= min(left, MOST) - rest
    if now.role:
        role = said["you_are_there_for"] = LEFT_OUT if ("", "role") in hidden else _cut(now.role, left)
        left -= _size(role)
    left = min(left, rest)
    standing = [without_words(each, hidden) for each in now.jobs]
    jobs, left = _that_fit((_job(each, changed=each.job.job_id in other) for each in standing), left)
    for entry, each in zip(jobs, standing, strict=False):
        more = each.job.task[:WORDS] + (" … (heinzel_read has the rest)" if len(each.job.task) > WORDS else "")
        if "task" in entry and _size(more) <= left:
            entry["task"] = more
            left -= _size(more)
    if jobs:
        said["your_jobs"] = jobs
    if missing := [what for what, there in (("what you are there for", now.role), ("a job", standing)) if not there]:
        said["nobody_has_given_you_yet"] = missing
    if len(jobs) < len(standing):
        said["more_jobs"] = f"{len(standing) - len(jobs)} more, see heinzel_read"
    said |= (schedule := _that_part(own, left))
    left -= _size(schedule)
    if taken:
        said["taken_back"] = {"what_this_means": _TAKEN, "changes": taken}
    if others and (known := _that_fit(others, left - _size(_OTHERS))[0]):
        rest_of_them = {"more": f"{len(others) - len(known)}, see heinzel_list"} if len(known) < len(others) else {}
        said["other_heinzels"] = {"what_this_means": _OTHERS, "they_are": known, **rest_of_them}
    # One without work hears no more than these few words, for they are paid with every message.
    return (_SAID if len(said) > len(("name", "missing")) else WHO) + json.dumps(said, ensure_ascii=False)


_SPARE: Final = 200
"""For the names of the parts."""
