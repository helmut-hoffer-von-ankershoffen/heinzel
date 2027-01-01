"""A person's Contracts graph, projected from one Heinzel's rules, run history and file records.

A rule names what to watch. Only a recorded change says something was written. No file is opened, no agent is
called and no report, prompt, file content, absolute folder or connector link travels with this view.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._done_files",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._space_changes",
]

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._done_files import Files
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._hands_journal import HandsJournal
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_records import own_facts
from heinzel.modules.heinzel._own_times import when_of
from heinzel.modules.heinzel._rule_models import rule_in
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._space_changes import whose_of
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_MOST: Final = 20
"""The latest files per Heinzel. The complete file history has its own page."""


class WorkflowJob(BaseModel):
    """What was assigned, including a task the Heinzel set itself, and evidence of the latest run."""

    id: str = Field(description="The job or schedule entry.")
    title: str = Field(description="The job's name.")
    runs: str = Field(description="The schedule or trigger in words.")
    paused: bool = Field(description="Whether the job is paused.")
    watches: list[str] = Field(description="Files named by the current trigger, even while paused.")
    last_run: AwareDatetime | None = Field(description="When its last run began, if one is recorded.")
    outcome: Literal["running", "done", "partly", "failed", "skipped"] | None = Field(
        description="How that run stands, if any."
    )


class WorkflowChange(BaseModel):
    """The latest recorded change to one file by this Heinzel, or while it was working."""

    id: str = Field(description="The record of this change.")
    path: str = Field(description="A name relative to a folder, or a connected document's title.")
    at: AwareDatetime = Field(description="When this change was recorded.")
    what: Literal["made", "changed", "removed"] = Field(description="What happened.")
    connected: bool = Field(description="Whether a connector recorded it instead of the local file history.")
    uncertain: bool = Field(description="Several possible authors worked at the same time.")


class PersonalWorkflow(BaseModel):
    """The parts of the graph that belong to one personal Heinzel."""

    session_id: str = Field(description="The Heinzel.")
    jobs: list[WorkflowJob] = Field(description="Current jobs and tasks.")
    changes: list[WorkflowChange] = Field(description="Recently changed files, newest first.")
    more: bool = Field(description="Whether the history has earlier files as well.")


def _watched(when: object) -> list[str]:
    rule = rule_in(when)
    if rule is None:
        return []
    return list(
        dict.fromkeys(
            hidden(path)
            for part in rule.comparisons
            if isinstance(path := part.spec.get("file"), str)
            and not path.startswith(("/", "~"))
            and "://" not in path
            and ".." not in path.split("/")
        )
    )


def _jobs(crud: "SessionCrud", session: str, events: "list[SessionEvent]") -> list[WorkflowJob]:
    journal, now = JobJournal(crud), datetime.now(UTC)

    def shown(task: str, title: str, when: object, schedule: str, *, paused: bool) -> WorkflowJob:
        last = next(iter(journal.runs(session, task, events=events)), None)
        return WorkflowJob(
            id=task,
            title=hidden(title),
            runs=hidden(schedule),
            paused=paused,
            watches=_watched(when),
            last_run=last.started_at if last else None,
            outcome=last.outcome if last else None,
        )

    jobs = [
        shown(
            job.job_id,
            job.title,
            job.when,
            "on a trigger" if rule_in(job.when) else when_in_words(job.when),
            paused=each.paused,
        )
        for each in journal.jobs(session, events)
        for job in [each.job]
    ]
    for kept in OwnJournal(crud).kept(session, own_facts(events)):
        if not kept.over(now):
            task = kept.entry
            # A trigger's rendered sentence can name the contents it looks for or a page address.
            schedule = "on a trigger" if rule_in(task.when) or task.when.page else when_of(task.when, now)
            jobs.append(shown(task.entry_id, task.what, task.when, schedule, paused=task.rests(now)))
    return jobs


def _connected(crud: "SessionCrud", session: str) -> list[WorkflowChange]:
    seen, changes = set[str](), list[WorkflowChange]()
    for hand in HandsJournal(crud).of(session):
        file = hand.file
        if file is None or hand.state != "done" or file.after.ref in seen:
            continue
        seen.add(file.after.ref)
        changes.append(
            WorkflowChange(
                id=hand.hand_id,
                path=hidden(file.after.title),
                at=hand.at,
                what="made" if file.did == "make" else "removed" if file.did == "trash" else "changed",
                connected=True,
                uncertain=False,
            )
        )
        if len(changes) > _MOST:
            break
    return changes


def _recorded(files: Files, session: str) -> list[WorkflowChange]:
    """Read the newest record per file without creating a folder or opening a journal for writing.

    Raises:
        HeinzelError: If an existing journal cannot be read.
    """
    found = list[WorkflowChange]()
    for short, where, path in files.record_lists():
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=1)) as db:
                # SQLite takes the other columns from the row with MAX(number), as SpaceRecord.files does.
                rows = db.execute(
                    "SELECT MAX(number), path, at, what, whose FROM changes "
                    "WHERE instr(whose, ?) GROUP BY path ORDER BY at DESC, number DESC LIMIT ?",
                    (f'["{session}"', _MOST + 1),
                ).fetchall()
        except sqlite3.Error as exc:
            msg = "The file history cannot be read right now"
            raise HeinzelError(msg) from exc
        for number, name, at, what, whose in rows:
            authors = {each.session for each in whose_of(whose)}
            if session in authors:
                found.append(
                    WorkflowChange(
                        id=f"{short}-{number}",
                        path=hidden(f"{where}/{name}"),
                        at=datetime.fromtimestamp(at, UTC),
                        what=what,
                        connected=False,
                        uncertain=authors != {session},
                    )
                )
    return found


def personal_workflow(kernel: "Kernel", crud: "SessionCrud", session: str) -> PersonalWorkflow:
    """The work of one Heinzel, without opening a command or fetching a file.

    Raises:
        HeinzelError: If this is not the person's own workspace or this Heinzel has retired.
    """
    if not Commands.its_owners(kernel, crud):
        msg = "Only you see your Heinzels' work"
        raise HeinzelError(msg)
    events = crud.repository.control_read(session).events
    if is_retired(events):
        msg = "This Heinzel has retired"
        raise HeinzelError(msg)
    hands = Commands(kernel, crud, session)
    files = Files(crud, session, hands, [*hands.all(), *hands.old()])
    changes = _recorded(files, session)
    changes.extend(_connected(crud, session))
    changes.sort(key=lambda change: change.at, reverse=True)
    return PersonalWorkflow(
        session_id=session,
        jobs=_jobs(crud, session, events),
        changes=changes[:_MOST],
        more=len(changes) > _MOST,
    )


__all__ = ["PersonalWorkflow", "personal_workflow"]
