"""Takes a scheduled task of Claude over into a job of a Heinzel, beside the old one first (ADR 0250).

hz keeps for each task who proposed it and which job came of it, in a private file of its own. Whether the old one is
off is read in Claude's list each time; hz never changes that list, and no code here could.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._claude_tasks",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._new_look",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._skill_text",
    "heinzel.modules.heinzel._takeover_needs",
    "heinzel.modules.heinzel._takeover_times",
]

import contextlib
import hashlib
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Final

from pydantic import Field, ValidationError

from heinzel import HeinzelError, Kernel, NoticeKind, Notifications
from heinzel.modules.heinzel._claude_tasks import ClaudeTasks, Found, key_of
from heinzel.modules.heinzel._job_journal import JobJournal, digest_of
from heinzel.modules.heinzel._job_models import MAX_TASK, HeinzelJob, JobRun, NewHeinzel
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_tools import job_id_for
from heinzel.modules.heinzel._new_look import look_for
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_shelf import SkillShelf, ThereAlreadyError
from heinzel.modules.heinzel._skill_text import name_for
from heinzel.modules.heinzel._takeover_models import (
    ClaudeTask,
    Compared,
    RunResult,
    ScheduledTask,
    ScheduledTasks,
    TakenOver,
    TakeoverPlan,
)
from heinzel.modules.heinzel._takeover_needs import Looking
from heinzel.modules.heinzel._takeover_times import times_of
from heinzel.services.core import _jobs_changed
from heinzel.services.core._durable_state import load
from heinzel.services.core._private_control import private_lock, private_write
from heinzel.spec._model import BaseModel

_FILE: Final = "claude-takeovers.json"
_MOST_TOLD: Final = 20
_RUNS: Final = 3
_NONE: Final = "0" * 64
_UNREAD: Final = "unread"
_TRY_AGAIN: Final = "hz can't read the Heinzel that took this one over now, so it makes no second one; try again later"
_CANT_SEE: Final = "hz can't see the old task in Claude Desktop now. Look there whether it is on."
_CANT_READ: Final = "hz can't read the Heinzel that took this over now, so look there whether it still does it."


class Kept(BaseModel):
    """What hz remembers of one task."""

    title: str = ""
    by: str = ""
    """The agent that proposed it; empty: none, or the person has put that away."""
    told: ClaudeTask | None = None
    """The task itself, when an agent described it and hz can't see it."""
    session: str = ""
    job: str = ""
    seen: str = ""
    """A digest of the prompt and the times as they were taken over."""
    tries: int = 0
    off: bool = False
    """The person said that the old one is off, where hz can't see it."""
    away: bool = False
    """The person has put a described one away after a Heinzel had done it; only that Heinzel brings it back."""


class Book(BaseModel):
    """What hz remembers of all of them."""

    tasks: dict[str, Kept] = Field(default_factory=dict[str, Kept])


def _seen(task: ClaudeTask) -> str:
    once = task.once.isoformat() if task.once is not None else ""
    return hashlib.sha256(f"{task.prompt}\0{task.cron}\0{once}".encode()).hexdigest()


class Takeovers:
    """The scheduled tasks of Claude, and what Heinzels have of them."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, claude: ClaudeTasks | None = None) -> None:
        self._kernel, self._crud, self._claude = kernel, crud, claude or ClaudeTasks()
        self._folder = kernel.settings.state_dir

    # What there is ----------------------------------------------------------------------------------------------------

    def all(self) -> ScheduledTasks:
        """Every task on this Mac and every one an agent described, the proposed ones first."""
        found, book = self._claude.all(), self._book()
        rows = [self._row(task, book.tasks.get(task.key, Kept())) for task in self._tasks(found, book)]
        gone = [each for key, kept in book.tasks.items() if (each := self._gone(key, kept, found)) is not None]
        order = ("proposed", "trial", "found", "moved")
        return ScheduledTasks(
            tasks=sorted([*rows, *gone], key=lambda each: (order.index(each.state), each.title.casefold())),
            problems=found.problems,
        )

    def _tasks(self, found: Found, book: Book) -> list[ClaudeTask]:
        told = (kept for kept in book.tasks.values() if not kept.away or self._doing(kept))
        return [*found.tasks, *(kept.told for kept in told if kept.told is not None)]

    def _task(self, key: str) -> ClaudeTask:
        """The task as it is now.

        Raises:
            HeinzelError: If there is none.
        """
        task = next((each for each in self._tasks(self._claude.all(), self._book()) if each.key == key), None)
        if task is None:
            msg = "There is no such scheduled task any more; look at the list again"
            raise HeinzelError(msg)
        return task

    def _row(self, task: ClaudeTask, kept: Kept) -> ScheduledTask:
        seen = not (task.source == "told" or task.in_cloud)
        doing = self._doing(kept)
        off = not task.on if seen else kept.off
        return ScheduledTask(
            key=task.key,
            source=task.source,
            title=task.title,
            about=task.about,
            when=times_of(task.cron, task.once, datetime.now(UTC)).words,
            on=not off,
            sees=seen,
            last_run=task.last_run,
            state=("moved" if off else "trial") if doing else "proposed" if kept.by else "found",
            proposed_by=kept.by,
            session_id=kept.session if doing else None,
            heinzel=self._called(kept) if doing else "",
            job_id=kept.job if doing else "",
            paused=doing == "paused",
            changed=bool(doing) and kept.seen != _seen(task),
            problem=" ".join(filter(None, [task.problem, _CANT_READ if doing == _UNREAD else ""])),
        )

    def _gone(self, key: str, kept: Kept, found: Found) -> ScheduledTask | None:
        """One that a Heinzel does and that is not in Claude's list any more."""
        if kept.told is not None or not (doing := self._doing(kept)) or any(each.key == key for each in found.tasks):
            return None
        return ScheduledTask(
            key=key,
            source="code",
            title=kept.title,
            when="",
            on=not found.whole,
            state="moved" if found.whole else "trial",
            session_id=kept.session,
            heinzel=self._called(kept),
            job_id=kept.job,
            paused=doing == "paused",
            problem=" ".join(filter(None, ["" if found.whole else _CANT_SEE, _CANT_READ if doing == _UNREAD else ""])),
        )

    def _doing(self, kept: Kept) -> str:
        """`on` or `paused` while the job is there, `unread` when hz can't tell; empty when no Heinzel does it."""
        if not kept.session:
            return ""
        try:
            there = getattr(self._crud.repository, "reserved_session_ids", None)  # an older hz in memory can't say
            if there is not None and kept.session not in there():
                return ""  # it is deleted, and will not come back
            now = JobJournal(self._crud).standing(kept.session)
        except (HeinzelError, OSError):
            return _UNREAD
        job = next((each for each in now.jobs if each.job.job_id == kept.job), None)
        return "" if job is None or now.retired else "paused" if job.paused else "on"

    def _free(self, kept: Kept) -> None:
        """Whether a Heinzel can still take it over.

        Raises:
            HeinzelError: If one does it, or hz can't tell: a second one would do everything twice.
        """
        if doing := self._doing(kept):
            msg = _TRY_AGAIN if doing == _UNREAD else "A Heinzel does this one already"
            raise HeinzelError(msg)

    def _called(self, kept: Kept) -> str:
        with contextlib.suppress(HeinzelError, OSError):
            return self._crud.snapshot(kept.session).name
        return kept.title  # the name it was given

    # The plan ---------------------------------------------------------------------------------------------------------

    def plan(self, key: str) -> TakeoverPlan:
        """What one press would make of the task."""
        return self._plan(self._task(key))

    def _plan(self, task: ClaudeTask) -> TakeoverPlan:
        times = times_of(task.cron, task.once, datetime.now(UTC))
        took = [each.seconds for each in self._claude.runs(task.key, _RUNS) if each.seconds is not None]
        needs = Looking(self._kernel, self._crud, task).needs(max(took, default=None))
        if times.why and times.when is not None and not times.same:
            needs.add("times", "the same times", times.why, has=False)
        problem = task.problem or ("" if times.when is not None else times.why)
        skill = _skill_name(task) if len(task.prompt) > MAX_TASK else ""
        job = None
        if not problem and times.when is not None:
            try:
                job = HeinzelJob(
                    job_id=job_id_for(task.title),
                    title=task.title,
                    task=f"Do what the skill {skill} says, all of it." if skill else task.prompt,
                    when=times.when,
                    skill=skill or None,
                )
            except ValidationError as exc:
                problem = exc.errors()[0]["msg"].removeprefix("Value error, ")
        plan = TakeoverPlan(
            task=task,
            when=times.words,
            job=job,
            new_when=when_in_words(times.when) if times.when is not None else "",
            same_times=times.same,
            needs=sorted(needs.lines, key=lambda each: each.has),
            access=needs.access(),
            skill=skill,
            heinzel=task.title,
            limits=needs.limits(),
            problem=problem,
            digest=_NONE,
        )
        # The last run of the old one goes on while the person reads; it is not part of the yes.
        said = plan.model_dump(mode="json", exclude={"digest": True, "task": {"last_run", "on"}})
        return plan.model_copy(update={"digest": digest_of(said)})

    # Proposals --------------------------------------------------------------------------------------------------------

    def propose(self, key: str, by: str) -> ScheduledTask:
        """An agent says that a Heinzel should take this one over; the person hears of it once.

        Raises:
            HeinzelError: If there is no such task, or a Heinzel does it.
        """
        task = self._task(key)
        with self._writing() as book:
            kept = book.tasks.get(key, Kept())
            self._free(kept)
            book.tasks[key] = kept.model_copy(update={"title": task.title, "by": by})
        self._tell(key)
        return self._now(key)

    def offer(self, task: ClaudeTask, by: str) -> ScheduledTask:
        """An agent describes a task hz can't see.

        Raises:
            HeinzelError: If too many wait already.
        """
        task = task.model_copy(update={"key": key_of("told", task.title, task.prompt)})
        with self._writing() as book:
            waiting = [key for key, each in book.tasks.items() if each.told is not None and not each.session]
            if task.key not in waiting and len(waiting) >= _MOST_TOLD:
                msg = f"{_MOST_TOLD} described tasks wait already; the person puts some away first"
                raise HeinzelError(msg)
            kept = book.tasks.get(task.key, Kept())
            self._free(kept)
            book.tasks[task.key] = kept.model_copy(update={"title": task.title, "by": by, "told": task, "away": False})
        self._tell(task.key)
        return self._now(task.key)

    def put_away(self, key: str) -> None:
        """The person does not want this proposal."""
        with self._writing() as book:
            kept = book.tasks.get(key)
            if kept is None or self._doing(kept):
                return
            if kept.told is not None and not kept.tries:
                del book.tasks[key]
            else:  # its count stays: described again, it gets a Heinzel of its own and not the retired one
                book.tasks[key] = kept.model_copy(update={"by": "", "away": kept.told is not None})

    def is_off(self, key: str) -> ScheduledTask:
        """The person says that the old one is off, where hz can't see it.

        Raises:
            HeinzelError: If hz can see it, or no Heinzel does the task.
        """
        task = self._task(key)
        if not (task.source == "told" or task.in_cloud):
            msg = "Switch this one off in Claude Desktop; hz sees it there by itself"
            raise HeinzelError(msg)
        with self._writing() as book:
            kept = book.tasks.get(key, Kept())
            if not self._doing(kept):
                msg = "No Heinzel does this one yet, so leave the old one on"
                raise HeinzelError(msg)
            book.tasks[key] = kept.model_copy(update={"off": True})
        return self._now(key)

    # The press --------------------------------------------------------------------------------------------------------

    def take(self, key: str, digest: str, runs: JobRuns) -> TakenOver:
        """Make the Heinzel of the plan the person has read, and run its job once.

        Raises:
            HeinzelError: If the plan is another one by now, can't be a job, or a Heinzel does it already.
        """
        plan = self.plan(key)
        if plan.job is None:
            raise HeinzelError(plan.problem or "This task can't be a job of a Heinzel")
        if plan.digest != digest:
            msg = "The task or what a Heinzel can do has changed since you looked; read it again"
            raise HeinzelError(msg)
        with self._writing() as book:
            kept = book.tasks.get(key, Kept())
            self._free(kept)
            tries = kept.tries + 1  # one that broke off left it as it was, and is finished under the same id
            session = self._make(plan, plan.job, f"takeover-{key}-{tries}")
            told = {"title": plan.task.title, "session": session, "job": plan.job.job_id, "tries": tries}
            book.tasks[key] = kept.model_copy(update={**told, "seen": _seen(plan.task), "off": False})
        _jobs_changed.tell(self._folder)
        with contextlib.suppress(HeinzelError):  # the Heinzel is there all the same, and runs at its times
            runs.first(session, plan.job.job_id)
        return TakenOver(task=self._now(key), session_id=session, job_id=plan.job.job_id)

    def _make(self, plan: TakeoverPlan, job: HeinzelJob, ask_id: str) -> str:
        if plan.skill:
            with contextlib.suppress(ThereAlreadyError):  # its name has a mark of the text
                about = plan.task.about or f"The steps of the scheduled task {plan.task.title}."
                SkillShelf(self._kernel).make(NoteBy(), plan.skill, about, plan.task.prompt)
        new = NewHeinzel(
            name=plan.heinzel,
            role=f"Does the scheduled task {plan.task.title}, which Claude did before.",
            appearance=look_for(plan.heinzel, {}),
            jobs=[job],
            access=plan.access,
        )
        return JobJournal(self._crud).make(ask_id, new, after_reading=False)

    # Side by side -----------------------------------------------------------------------------------------------------

    def compared(self, key: str) -> Compared:
        """The latest results of both."""
        row = self._now(key)
        ours = list[JobRun]()
        if row.session_id:
            with contextlib.suppress(HeinzelError, OSError):  # the row says that hz can't read it
                ours = JobJournal(self._crud).runs(row.session_id, row.job_id, _RUNS)
        theirs = [] if row.source == "told" else self._claude.runs(key, _RUNS)
        why = (
            "hz can't see this task's results; look in Claude."
            if row.source == "told"
            else "It has no run hz can find."
        )
        return Compared(
            task=row, heinzel=[_result(each) for each in ours], claude=theirs, problem="" if theirs else why
        )

    # Keeping ----------------------------------------------------------------------------------------------------------

    def _now(self, key: str) -> ScheduledTask:
        row = next((each for each in self.all().tasks if each.key == key), None)
        if row is None:
            msg = "There is no such scheduled task any more; look at the list again"
            raise HeinzelError(msg)
        return row

    def _book(self) -> Book:
        return load(self._folder / _FILE, "what Heinzels took over from Claude", Book.model_validate_json, Book)

    @contextlib.contextmanager
    def _writing(self) -> Generator[Book]:
        with private_lock(self._folder / f"{_FILE}.lock"):
            book = self._book()
            yield book
            private_write(self._folder / _FILE, book.model_dump_json())

    def _tell(self, key: str) -> None:
        """Hz's own words only: the title may be an agent's."""
        if self._kernel.provides(Notifications):
            self._kernel.resolve(Notifications).emit_once(
                NoticeKind.HEINZEL,
                "A scheduled task for a Heinzel",
                "An agent suggests that a Heinzel takes over a scheduled task of Claude.",
                route="/?settings=from-claude",
                command="hz heinzel claude-tasks",
                key=f"takeover-{key}",
            )


def _skill_name(task: ClaudeTask) -> str:
    """One name for one text, so that a second try finds the same skill."""
    mark = hashlib.sha256(task.prompt.encode()).hexdigest()[:6]
    return f"{name_for(task.title)[:50].strip('-')}-{mark}"


def _result(run: JobRun) -> RunResult:
    went = "It is running now." if run.outcome == "running" else " ".join([run.reason, *run.unread]).strip()
    return RunResult(at=run.started_at, text=run.report, went=went, seconds=run.seconds)


__all__ = ["Takeovers"]
