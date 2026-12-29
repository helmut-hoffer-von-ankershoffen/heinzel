"""Runs a Heinzel's jobs: at their times by the background service, and now when the person asks (ADR 0194).

One time of one job runs at most once, also after a crash: the start is written down before anything happens. The
Heinzel has one turn with its job and the time. What became of it stands in its chat, a failure too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._folder_runs",
    "heinzel.modules.heinzel._folder_tools",
    "heinzel.modules.heinzel._job_answers",
    "heinzel.modules.heinzel._job_asks_first",
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_first",
    "heinzel.modules.heinzel._job_folder",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_known",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_looked",
    "heinzel.modules.heinzel._job_notice",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_stop",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._mood_profile",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._self_chat_questions",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._taken_up",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._turn_words",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._typed_words",
]

import asyncio
import contextlib
import contextvars
import hashlib
import logging
import secrets
import threading
import time
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import CatchUp, CurrentUser, HeinzelError, JobInactive, JobLet, Kernel, Notifications
from heinzel.kernel import Progress
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._folder_runs import FolderRuns
from heinzel.modules.heinzel._folder_tools import FolderTools
from heinzel.modules.heinzel._job_answers import answers_mail, how_the_mails_stand
from heinzel.modules.heinzel._job_asks_first import no_to_job
from heinzel.modules.heinzel._job_choice import keep_told, said_instead
from heinzel.modules.heinzel._job_first import FIRST, name_of_person, sample_line
from heinzel.modules.heinzel._job_folder import PACE as IN_A_FOLDER
from heinzel.modules.heinzel._job_folder import folder_of
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_known import Reports, note_only_the_web, with_last_look
from heinzel.modules.heinzel._job_left import RunFile, left_runs
from heinzel.modules.heinzel._job_limit import limit_of, tell_if_held, used_by
from heinzel.modules.heinzel._job_looked import looked_at_by
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun, MayFolder
from heinzel.modules.heinzel._job_notice import RunNotice
from heinzel.modules.heinzel._job_reads import readable
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_setup import words_for
from heinzel.modules.heinzel._job_sources import not_asked
from heinzel.modules.heinzel._job_stop import StoppedEarlyError, early_end, still_may, with_told
from heinzel.modules.heinzel._job_times import crons, interval, last_time, next_in_words, too_late, usual_on
from heinzel.modules.heinzel._job_turn import (
    PACE,
    JobTurn,
    clock_words,
    kinds_of,
    line_of,
    places_of,
    said_to,
)
from heinzel.modules.heinzel._key_limit import limit_behind
from heinzel.modules.heinzel._mood_profile import told_in_profile
from heinzel.modules.heinzel._one_day import comes_at, own_moments
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._person_profile import profile_line
from heinzel.modules.heinzel._self_chat_questions import short_lived_process
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._skill_tools import RunSkillTools, run_ended
from heinzel.modules.heinzel._taken_up import TakenUp, comes_first
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import process_ends
from heinzel.modules.heinzel._turn_words import reason_of
from heinzel.modules.heinzel._two_places import answering, set_from_outside
from heinzel.modules.heinzel._typed_words import written_after_reading
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._private_data import DataKind

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._folder_commands import Works
    from heinzel.modules.heinzel._job_tools import JobTools
    from heinzel.modules.heinzel._turn_pace import TurnPace
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.modules.heinzel._user_chat import UserChatService

logger = logging.getLogger(__name__)

BUSY: Final = timedelta(minutes=10)
"""How long a run waits while the Heinzel answers its person."""
WAIT: Final = 1.0
"""So many seconds until a run that waits for its turn looks again."""
PERSON_FIRST: Final = 15.0
"""So many seconds a run lets a waiting message of the person go first, so that runs in a row don't hold it up."""
MARGIN: Final = timedelta(minutes=2)
"""What a run may take beside its turn."""
EARLY: Final = timedelta(seconds=1)
LONGEST: Final = timedelta(minutes=5) + BUSY + MARGIN
"""How long a run may take in all; the five minutes are `PACE`'s."""

_CLOSED: Final = "hz was stopped during this run"
_USED_UP: Final = "The runs before it had used up what this Heinzel's jobs may use in a day."


class _LeftOutError(HeinzelError):
    """The run does not begin after all, and costs nothing; the text says why."""


class _DayUsedUpError(_LeftOutError):
    """The run's turn came after the runs before it had used up the day."""


@dataclass(frozen=True, slots=True)
class _At:
    """The folder a run works in."""

    works: "Works"
    may: "MayFolder"
    ends: Callable[[], bool]
    """Whether its process is about to end."""


def _worth(meters: "list[TurnMeter]") -> float | None:
    """What a run was worth, all its turns together: one that met its person's message began anew."""
    known = [usd for meter in meters if (usd := meter.known_usd) is not None]
    return round(sum(known), 6) if known else None


def in_time(job: HeinzelJob, run: JobRun) -> None:
    """Begin nothing after the latest start its person named.

    Raises:
        _LeftOutError: If it is too late now; the text says so to its person.
    """
    if why := too_late(job.when, run.meant_for, datetime.now(UTC)):
        raise _LeftOutError(why)


def _not_done(message: SessionMessage, tools: "JobTools", pace: "TurnPace | None" = None) -> str:
    """Why a run that came to its end did not do its job; empty when it did."""
    if message.ending is not None:
        unknown = "" if message.ending == "tokens" else "the AI gave no answer that hz could use"
        why = reason_of(message.ending, pace or PACE, message.problem[:500] or unknown)
        return f"The Heinzel did not finish its report: {why}."
    if nothing := tools.unread.nothing():
        return nothing
    from heinzel.modules.heinzel._job_report import is_stray  # noqa: PLC0415 - the engine is loaded by the run itself

    return f"The Heinzel wrote only “{tools.report.strip()}”, which is no report." if is_stray(tools.report) else ""


class JobRuns:
    """Begins, carries out and ends the runs of one owner's Heinzels."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, chat: "UserChatService") -> None:
        # The journal that also knows the runs of the Heinzel's own schedule (ADR 0206): `tidy` ends those, too.
        self._kernel, self._crud, self._chat, self._journal = kernel, crud, chat, OwnJournal(crud)
        self.folders = FolderRuns(kernel, crud, self._journal)

    # The two ways a run begins ----------------------------------------------------------------------------------------

    def due(self, session: str, job_id: str, slot: datetime, *, once: bool = False) -> JsonValue | JobInactive:
        """Run the job for one of its times; only the background service does. `once`: a time of one day alone.

        Raises:
            HeinzelError: If somebody else asks, or the time has not come.
        """
        self._only_the_service(slot)
        now, events = datetime.now(UTC), self._crud.repository.control_read(session).events
        facts = facts_of(events)
        since = facts.since.get(job_id)
        if once and job_id in facts.jobs:
            since = facts.jobs[job_id].ts  # a time that had passed when the day was named is not made up for
        slot = slot if once else self._its_day(session, events, job_id, slot)
        gone = since is None or slot <= since or job_id in facts.until
        if gone or not self._counts(session, events, job_id, slot, once=once):
            return JobInactive(reason="the job was not there, or paused, at this time, or this day has other ones")
        if (problem := self._chat.access_problem(session)) and self._said_already(session, job_id, problem):
            return JobInactive(reason=problem)
        if self._held(session):
            return JobInactive(reason="the jobs of this Heinzel have used what they may use in a day")
        moment = slot.astimezone(UTC).isoformat()
        run_id = f"run-{hashlib.sha256(f'{session}\0{job_id}\0{moment}'.encode()).hexdigest()[:40]}"
        run = JobRun(run_id=run_id, job_id=job_id, meant_for=slot.astimezone(UTC), started_at=now, outcome="running")
        job, why = None, "this time of the job ran already, or the run before it still goes on"
        try:
            job = self._journal.start_run(session, run, self.folders.longest(session, LONGEST))
        except HeinzelError as exc:
            why = str(exc)
        if job is None:
            return JobInactive(reason=why)
        if self.folders.folder(session) is not None:
            return {"run": run_id, "outcome": self._hand_over(session, job, run).outcome}
        with short_lived_process():  # a question the turn asks goes to chat through a detached helper
            return {"run": run_id, "outcome": self._carry_out(session, job, run, self._ends()).outcome}

    def _counts(self, session: str, events: "list[SessionEvent]", job_id: str, slot: datetime, *, once: bool) -> bool:
        """Whether this time of the job stands now, as its person may have moved it a moment ago."""
        with contextlib.suppress(HeinzelError):  # a job that can't be read says so when it starts
            when = next(each.job.when for each in self._journal.jobs(session, events) if each.job.job_id == job_id)
            return slot in own_moments(when) if once else comes_at(when, slot)
        return True

    def _its_day(self, session: str, events: "list[SessionEvent]", job_id: str, slot: datetime) -> datetime:
        """The time this wake is for: a job on days of the month is woken daily, so one it missed is found here."""
        with contextlib.suppress(HeinzelError):
            when = next(
                (each.job.when for each in self._journal.jobs(session, events) if each.job.job_id == job_id), None
            )
            if when is not None and not comes_at(when, slot):
                return last_time(when, slot) or slot
        return slot

    def _only_the_service(self, slot: datetime) -> None:
        """Let nobody but the background service begin something at its time.

        Raises:
            HeinzelError: If somebody else asks, or the time has not come.
        """
        context = self._chat.current.context()
        if context.authentication != "daemon" or context.principal != self._chat.current.owner():
            msg = "Only the background service runs a job at its times; you can press Try it now, or use run-job-now"
            raise HeinzelError(msg)
        if slot.tzinfo is None or slot > datetime.now(UTC) + EARLY:
            msg = "This time has not come"
            raise HeinzelError(msg)

    def _held(self, session: str) -> bool:
        """Whether the jobs have used up their day; the person hears that once."""
        return tell_if_held(self._crud, session, lambda: self._kernel.resolve(Notifications)).until is not None

    def _said_already(self, session: str, job_id: str, problem: str) -> bool:
        """Whether the person knows from the run before why this Heinzel can't work; then its job waits quietly."""
        last = next(iter(self._journal.runs(session, job_id)), None)
        return last is not None and (last.outcome, last.reason) == ("failed", problem)

    def now(self, session: str, job_id: str, *, wait: bool) -> JobRun:
        """Run the job now, because its person asked; with `wait` the answer is the run as it ended.

        Raises:
            HeinzelError: If the job may not run, or a run of it still goes on.
        """
        return self._begin(session, job_id, f"run-{secrets.token_hex(20)}", wait=wait)

    def first(self, session: str, job_id: str) -> None:
        """Run a new Heinzel's job for the first time, right after the yes; the same press twice runs it once."""
        run_id = f"{FIRST}{hashlib.sha256(f'{session}\0{job_id}'.encode()).hexdigest()[:40]}"
        self._begin(session, job_id, run_id, wait=False)

    def _begin(self, session: str, job_id: str, run_id: str, *, wait: bool) -> JobRun:
        run = JobRun(run_id=run_id, job_id=job_id, started_at=datetime.now(UTC), outcome="running")
        job = self._journal.start_run(session, run, self.folders.longest(session, LONGEST))
        if job is None:
            return run
        ends = self._ends()
        if self.folders.folder(session) is not None:
            handed = self._hand_over(session, job, run)
            return self._ended(session, handed, ends) if wait else handed
        if wait:
            return self._carry_out(session, job, run, ends)
        context = contextvars.copy_context()
        work = threading.Thread(
            target=context.run, args=(self._in_the_back, session, job, run, ends), name="hz-job-now", daemon=True
        )
        work.start()
        return run

    # A run in a folder has a process of its own -----------------------------------------------------------------------

    def _hand_over(self, session: str, job: HeinzelJob, run: JobRun) -> JobRun:
        """Start a process of its own for a run that has begun; the run as it stands then."""
        why = self.folders.hand_over(session, run, self.folders.longest(session, LONGEST))
        if not why:
            return run
        ended = run.model_copy(update={"outcome": "failed", "reason": why})
        self._finish(session, job, ended, self._notice(session, run.run_id, job))
        return ended

    def _ended(self, session: str, run: JobRun, ends: Callable[[], bool]) -> JobRun:
        """The run as its own process ended it; whoever stops waiting does not stop it."""
        while run.outcome == "running" and not ends():
            time.sleep(WAIT)
            self.tidy()  # its process may be gone, and no background service may be there to say so
            run = self._journal.run(session, run.run_id)
        return run

    def work(self, session: str, run_id: str, leaving: Callable[[], bool], until: Callable[[datetime], None]) -> None:
        """Carry out a run handed to this process, once; `until` hears its latest end, `leaving` says that hz ends."""
        if (taken := self.folders.take(session, run_id)) is None:
            return
        run, job, over = taken
        until(over)
        if job is not None:
            self._in_the_back(session, job, run, leaving, over)
        else:  # removed in the moment between: nobody waits for a word about it
            self._journal.end_run(session, run.model_copy(update={"outcome": "failed", "reason": "The job is gone"}))

    def _in_the_back(
        self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool], over: datetime | None = None
    ) -> None:
        """Carry out a run nobody waits for; one whose Heinzel is deleted for good meanwhile has nowhere to end.

        Raises:
            HeinzelError: If the end of the run can't be written down, though its Heinzel is there.
        """
        try:
            self._carry_out(session, job, run, ends, over)
        except HeinzelError:
            if self._crud.repository.deletion_state(session) == "live":
                raise

    def _notice(self, session: str, run_id: str, job: HeinzelJob) -> RunNotice:
        """The run's one notice; it keeps the words to itself also when nobody can tell what the Heinzel may use."""
        try:
            private = bool(self._journal.access(session).may)
        except HeinzelError:
            private = True
        return RunNotice(self._crud, lambda: self._kernel.resolve(Notifications), session, run_id, job, private=private)

    def _ends(self) -> Callable[[], bool]:
        return process_ends(self._kernel.resolve(Progress))

    # One run ----------------------------------------------------------------------------------------------------------

    def _carry_out(
        self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool], over: datetime | None = None
    ) -> JobRun:
        """Do the work of a run that has begun, and write down how it ended, whatever happens.

        `over`: when this process ends at the latest; only the one of a run in a folder does.
        """
        # Its times are told on the clock of the person's own device.
        with answering(self._kernel, {}, run.started_at, outside=set_from_outside(self._crud, session, job.job_id)):
            return self._on_their_clock(session, job, run, ends, over)

    def _on_their_clock(
        self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool], over: datetime | None
    ) -> JobRun:
        began, notice = time.monotonic(), self._notice(session, run.run_id, job)
        file = RunFile(self._kernel.settings.state_dir, session, run.run_id, until=over)
        meters: list[TurnMeter] = []
        outcome, why, report = "failed", "It was stopped", ""  # what stays when Ctrl-C ends it at a terminal
        unread, read, left, limit = list[str](), list[DataKind](), list[str](), None
        tools: JobTools | None = None

        def finish() -> JobRun:
            ended = run.model_copy(
                update={
                    "outcome": outcome,
                    "reason": why if report or tools is None else with_told(why, tools.told_here),
                    "report": report,
                    "unread": unread,
                    "read": read,
                    "left": left,
                    "seconds": round(time.monotonic() - began, 1),
                    "cost_usd": _worth(meters),
                    "limit": limit,
                    **looked_at_by(tools),  # also of a run that failed or was stopped
                }
            )
            self._finish(session, job, ended, notice)
            run_ended(self._kernel, ended)
            return ended

        try:
            with file.held():
                access = self._journal.access(session)
                tells = notice if job.tell == "needs-you" else None
                with self._place(session, run, access, ends, own_process=over is not None) as at:
                    tools = self._tools(session, job, run, tells, at)
                    before = self._journal.runs(session, job.job_id, 2)[1:]
                    tools.unread.begins_with(before[0].left if before and answers_mail(access) else [])
                    tools.unread.next_run = next_in_words(job.when, run.started_at)
                    tools.instead = said_instead(self._chat, self._crud, session, job, access)
                    message = asyncio.run(self._turn(session, job, run, access, tools, ends, meters, at))
            notice.used = notice.used or message.ending == "stopped"  # whoever pressed Stop knows
            note_only_the_web(self._crud, session, run.run_id, tools)
            if tools.instead:
                keep_told(self._crud, session, job, tools.instead)
            self._say_what_waits(job, notice, len(tools.unread.waits))
            report = "\n\n".join(filter(None, [tools.begins, tools.reported()]))
            unread, read = tools.missing(), tools.unread.read()
            why, limit = _not_done(message, tools, IN_A_FOLDER if over is not None else PACE), message.limit
            outcome = "failed" if why else "done"
            left = tools.unread.for_the_next(finished=not why and not tools.cut)
            if tools.cut and not left:
                outcome, why = "partly", tools.cut
            if not why and (whole := tools.unread.left_out(tools.expected)):
                outcome, why = "partly", whole
        except _LeftOutError as exc:
            outcome, why = "skipped", str(exc)
        except HeinzelError as exc:
            outcome, why, report = "failed", str(exc)[:600], ""
            notice.used = notice.used or isinstance(exc, StoppedEarlyError)  # as above
            limit = limit_behind(self._crud, session, why)
        except Exception as exc:  # noqa: BLE001 - a run always ends with a word to its person
            log_event(logger, "heinzel.job.broke", level=logging.ERROR, error=broke(exc))
            outcome, why, report = "failed", "Something in this app broke; its log has more", ""
        except BaseException:
            finish()
            raise
        return finish()

    @contextmanager
    def _place(
        self, session: str, run: JobRun, access: Access, ends: Callable[[], bool], *, own_process: bool
    ) -> "Generator[_At | None]":
        """Where the run works; None for one without a folder.

        Yields:
            The place, for as long as the block runs.

        Raises:
            HeinzelError: If the folder was given or taken back while the run began, or no Heinzel can work there now.
        """
        if (may := folder_of(access)) is None and not own_process:
            yield None
            return
        if may is None or not own_process:
            msg = "What this Heinzel may use was changed while this run began; the next run goes by it"
            raise HeinzelError(msg)
        with self.folders.ready(session, run, may, ends) as works:
            yield _At(works, may, ends)

    def _tools(
        self, session: str, job: HeinzelJob, run: JobRun, notice: RunNotice | None, at: "_At | None" = None
    ) -> RunSkillTools:
        """What the turn of this run can do beside reading; `at`: the folder it works in instead."""
        turn, about = interactive_turn_id(run.run_id), f"{job.title} {job.task}"
        made = RunSkillTools if at is None else partial(FolderTools, works=at.works, leaving=at.ends)
        tools = made(
            self._crud,
            session,
            self._kernel,
            notice,
            run=True,
            turn=turn,
            entry=run.job_id,
            about=about,
            skill=getattr(job, "skill", None),  # an hz in memory may hold a job from before there were any
            run_id=run.run_id,
        )
        tools.sets(words_for(job, run))
        tools.told, tools.told_job = job.task, job.job_id
        tools.told_in_private = written_after_reading(self._crud, session, job.job_id)
        return tools

    def _begins(self, job: HeinzelJob, run: JobRun, turn: JobTurn, at: "_At | None", told: str) -> str:
        """What hz itself writes above the report, whatever comes."""
        if at is not None:
            return self.folders.said_first(at.may, at.works, told)
        return sample_line(job, run.started_at) if run.run_id.startswith(FIRST) and turn.is_sample(job) else ""

    def _said(  # noqa: PLR0913, PLR0917 - the run, and what hz knows about it
        self, job: HeinzelJob, role: str, run: JobRun, before: datetime | None, sample: str, mails: str, at: object
    ) -> str:
        """What the Heinzel hears of this run; in a folder not the profile, for what is said there can go anywhere."""
        profile = (profile_line(self._kernel) or "") if at is None else ""
        return said_to(job, role, run, before, name_of_person(self._kernel), sample, mails, profile)

    async def _turn(  # noqa: PLR0913, PLR0917 - the run and what it has so far
        self,
        session: str,
        job: HeinzelJob,
        run: JobRun,
        access: Access,
        tools: RunSkillTools,
        ends: Callable[[], bool],
        meters: "list[TurnMeter]",
        at: "_At | None" = None,
    ) -> SessionMessage:
        """One turn of the Heinzel with `tools`; it waits while the Heinzel answers its person.

        Raises:
            HeinzelError: If the turn can't run.
            _LeftOutError: If it shall not begin any more.
        """
        in_time(job, run)
        if problem := self._chat.access_problem(session):
            raise HeinzelError(problem)
        tools.still = still_may(self._journal, session, job.job_id, access)
        early = early_end(self._crud, session, run.run_id, tools.still, ends)
        if early():
            raise HeinzelError(_CLOSED)
        # Told before the command that is asked first, for that one works in the folder already.
        tools.told_here = self.folders.tell(session, job, at.may) if at is not None else ""
        if why := await asyncio.to_thread(no_to_job, tools.hands, job, early):
            raise _LeftOutError(why[:600])
        standing, before = self._journal.standing(session), Reports(self._crud, session, job.job_id)
        tools.about = f"{standing.role} {job.title} {job.task}"
        level = getattr(job, "thinking", None)  # an hz in memory may hold a job from before there were any
        reads, now = kinds_of(access), partial(self._journal.access, session)
        turn = JobTurn(
            "",
            tools,
            reads,
            job.job_id,
            job.title,
            level,
            run.run_id,
            meters,
            places=places_of(access),
            may=now,
            answers=answers_mail(access),
            runs_on=getattr(job, "runs_on", None),  # as above
            works=at.works if at is not None else None,
        )
        tools.begins = self._begins(job, run, turn, at, tools.told_here)
        mails = how_the_mails_stand(self._kernel, session, tools.unread.left) if turn.answers else ""
        tools.begins_with_mails = bool(mails)
        sample = tools.begins if at is None else ""
        said = with_last_look(self._said(job, standing.role, run, before.last, sample, mails, at), before, tools)
        turn = replace(turn, said=tools.notes_for(said))
        if "mail" in turn.reads:
            tools.unread.back_to = {"mail": before.known_until("mail", run.started_at)}
        # Else the yes may be for another job, and this one says what it used to read.
        alone = [each.job.job_id for each in standing.jobs] == [job.job_id]
        tools.not_asked = not_asked(self._kernel, turn.reads)
        tools.expected = turn.reads if alone else turn.reads & before.usual()
        if gone := turn.reads - readable(self._kernel):
            what = " and your ".join(WORDS[kind] for kind in sorted(gone))
            msg = f"Nothing here can read your {what} any more, so it did not look; bring that back, or take it out"
            raise HeinzelError(msg)

        def prepare() -> None:
            # Only now: a line in the chat that waits for its report would keep the person's own messages waiting.
            early()
            in_time(job, run)
            if run.meant_for is not None and limit_of(self._crud, session, at_most=True).until is not None:
                raise _DayUsedUpError(_USED_UP)
            self._crud.accept(session, MessageRequest(request_id=run.run_id, text=line_of(job, run)))
            begun.append(True)
            if at is not None:
                at.works.begin(pace.work_seconds)

        async def answer() -> SessionMessage:
            said = await self._chat.dispatch(
                session,
                run.run_id,
                tools.still,
                pace.requests,
                pace.seconds,
                user_proposals=False,
                prepare=prepare,
                pace=pace,
                reads_data=bool(turn.reads),
                job=turn,
            )
            return said.message

        begun, pace = list[bool](), PACE if at is None else IN_A_FOLDER
        return await self._when_free(session, answer, begun, early)

    async def _when_free(
        self,
        session: str,
        answer: Callable[[], Awaitable[SessionMessage]],
        begun: list[bool],
        ends: Callable[[], bool],
    ) -> SessionMessage:
        """Answer as soon as the Heinzel is free; `begun` says that this turn has begun, and it begins once.

        Raises:
            HeinzelError: If it stays busy, hz is about to stop, or the turn itself failed.
            _LeftOutError: If its turn came too late, for its times or for the day's limit.
        """
        until, first = time.monotonic() + BUSY.total_seconds(), 0.0
        while time.monotonic() < until:
            if ends():
                raise HeinzelError(_CLOSED)
            free = not self._answers_now(session)
            if free and comes_first(self._crud, session):
                first = first or time.monotonic() + PERSON_FIRST
                free = time.monotonic() > first
            if free:
                try:
                    return await answer()
                except _LeftOutError:
                    raise
                except HeinzelError as exc:
                    # Somebody was a moment faster: the person, another job, or one that only looked whether it is free.
                    taken = getattr(exc, "busy", False) or self._answers_now(session)
                    if begun or not taken:
                        raise
            await asyncio.sleep(min(WAIT, BUSY.total_seconds()))
        msg = f"The Heinzel was busy with something else for {BUSY.total_seconds() / 60:.0f} minutes"
        raise HeinzelError(msg)

    def _answers_now(self, session: str) -> bool:
        """Whether another turn of this Heinzel goes on."""
        try:
            with self._crud.repository.main_writer(session):
                return False
        except HeinzelError:
            return True

    @staticmethod
    def _say_what_waits(job: HeinzelJob, notice: RunNotice, waits: int) -> None:
        """A change that waits needs the person, so a job that tells them what does tells them, if it has not."""
        if waits and job.tell == "needs-you" and not notice.used:
            said = f"{'A change waits' if waits == 1 else f'{waits} changes wait'} for your press in the chat."
            with contextlib.suppress(HeinzelError):  # it stands above the report all the same
                notice.send(said, outside=said)

    def _finish(self, session: str, job: HeinzelJob, ended: JobRun, notice: RunNotice) -> None:
        with at_work(self._crud, session):  # it does not move away before its person knows
            self._journal.end_run(session, ended)
            told_in_profile(self._kernel, self._crud, session)
            try:
                self._report(session, job, ended, notice)
            finally:
                self._held(session)
                TakenUp(self._chat, self._crud, self._chat.current).after_a_run(session)

    def _report(self, session: str, job: HeinzelJob, ended: JobRun, notice: RunNotice) -> None:
        """Say how the run ended, in the chat and as the job wants it."""
        left_out = ended.outcome == "skipped" and self._is_news(session, ended)
        if (ended.outcome == "failed" and not ended.report) or left_out:
            self._say_failure(session, job, ended)
        if job.tell == "never" or notice.used:
            return
        text, outside, at = "", "", clock_words(ended.meant_for or ended.started_at)
        if ended.outcome == "failed":
            text = f"This run did not get done: {ended.reason}"
            outside = f"The run of {at} did not get done. The chat says why."
        elif left_out:
            if job.tell == "every-time":
                text, outside = ended.reason, f"The run of {at} was left out. The chat says why."
        elif job.tell == "every-time":
            text, outside = ended.report, f"The report of {at} is in the chat."
        if text:
            with contextlib.suppress(HeinzelError):  # the report in the chat is there all the same
                notice.send(text, ordered=ended.outcome in {"done", "partly"}, outside=outside)

    def _is_news(self, session: str, ended: JobRun) -> bool:
        """Whether its person hears that a run was left out: always after a press.

        Not of the day's limit, which hz says once by itself, nor of the same words as for the run before.
        """
        before = next(iter(self._journal.runs(session, ended.job_id, 2)[1:]), None)
        again = before is not None and before.reason == ended.reason and ended.meant_for is not None
        return ended.reason != _USED_UP and not again

    def _say_failure(self, session: str, job: HeinzelJob | None, ended: JobRun) -> None:
        """Answer the run's line in the chat with what went wrong, in hz's own words, unless it has an answer.

        Without its `job` only a line that is there gets one, for it would hold up what the person writes.
        """
        turn, repository = interactive_turn_id(ended.run_id), self._crud.repository
        with contextlib.suppress(HeinzelError):
            if not any(e.key == f"message-{ended.run_id}" for e in repository.control_read(session).events):
                if job is None:
                    return
                self._crud.accept(session, MessageRequest(request_id=ended.run_id, text=line_of(job, ended)))
            with repository.control_writer(session) as writer:
                events = repository.control_read(session).events
                if any(e.key == turn and e.kind in {"message.replied", "interactive.abandoned"} for e in events):
                    return
                if not any(e.key == turn and e.kind == "interactive.started" for e in events):
                    writer.append("interactive.started", key=turn, turn=turn, data={"message_id": ended.run_id})
                reply = SessionMessage(
                    id="reply-" + hashlib.sha256(ended.run_id.encode()).hexdigest(),
                    seq=1,
                    turn_id=turn,
                    role="assistant",
                    text=ended.reason
                    if ended.outcome == "skipped"
                    else f"This run did not get done: {ended.reason.rstrip('.')}.",
                    at=datetime.now(UTC),
                    status="failed",
                )
                body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
                writer.append(
                    "message.replied",
                    key=turn,
                    turn=turn,
                    data={"message_id": reply.id, **body.model_dump(mode="json")},
                )

    # What a run left --------------------------------------------------------------------------------------------------

    def tidy(self) -> int:
        """End what the runs left whose process is gone, and say so in their chats; how many there were."""
        runs = left_runs(self._kernel.settings.state_dir)
        for left in runs:
            said = left.end_command()
            with contextlib.suppress(HeinzelError):
                run, job = self._journal.cut_off(left.session, left.run_id)
                reason = f"This app was closed in the middle of it, so its result is not known. {said}".rstrip()
                cost = used_by(self._crud.repository.control_read(left.session).events, left.run_id)
                ended = run.model_copy(update={"outcome": "failed", "reason": reason, "cost_usd": cost})
                if job is None:  # removed meanwhile: nobody waits for a word about it
                    self._journal.end_run(left.session, ended)
                    self._say_failure(left.session, None, ended)
                    TakenUp(self._chat, self._crud, self._chat.current).after_a_run(left.session)
                else:
                    notice = self._notice(left.session, left.run_id, job)
                    self._finish(left.session, job, ended, notice)
            left.path.unlink(missing_ok=True)
        return len(runs)


def job_lets(kernel: Kernel, crud: SessionCrud, runs: JobRuns) -> list[JobLet]:
    """The times of every job that is on, read afresh; a Heinzel whose journal is damaged has none."""
    if not kernel.provides(CurrentUser):
        return []
    try:
        kernel.resolve(CurrentUser).context()
        heads = crud.repository.heads()
    except HeinzelError:
        return []
    lets: list[JobLet] = []
    for head in (each for each in heads if not each.problem):
        with contextlib.suppress(HeinzelError, OSError):
            standing = JobJournal(crud).standing(head.session)
            for job in () if standing.retired else standing.jobs:
                if not job.paused or job.until is not None:  # `due` says no until then, so its first time is not late
                    lets.extend(_lets(runs, head.session, job.job))
    return lets


def _lets(runs: JobRuns, session: str, job: HeinzelJob) -> list[JobLet]:
    """One for each clock time, or one for the interval; a job that runs only when asked has none."""

    def run(slot: datetime) -> JsonValue | JobInactive:
        return runs.due(session, job.job_id, slot)

    def unavailable() -> JsonValue:
        msg = "This job runs at its times only; use run-job-now to try it"
        raise HeinzelError(msg)

    name = f"job-{session.lower()}-{hashlib.sha256(job.job_id.encode()).hexdigest()[:12]}"

    def run_once(only: datetime, slot: datetime) -> JsonValue | JobInactive:
        if slot != only:
            return JobInactive(reason="this time was for one day of another year")
        return runs.due(session, job.job_id, slot, once=True)

    def let(suffix: str, *, schedule: str = "", every: timedelta | None = None, only: datetime | None = None) -> JobLet:
        return JobLet(
            name=f"{name}-{suffix}",
            func=unavailable,
            run_for_slot=run if only is None else partial(run_once, only),
            scheduled_only=True,
            summary="A job of a Heinzel",  # agents read this list, and a title is the person's own words
            schedule=schedule,
            every=every,
            timeout=LONGEST + MARGIN,
            retries=0,
            catch_up=CatchUp.LATEST,
        )

    once = [
        let(f"{at:%m%d%H%M}", schedule=f"{at.minute} {at.hour} {at.day} {at.month} *", only=at)
        for at in own_moments(job.when)
        if f"{at:%H:%M}" not in usual_on(job.when, at.date())  # else it is one of the usual ones
    ]
    if (every := interval(job.when)) is not None:
        return [let("every", every=every), *once]
    return [*(let(clock.replace(":", ""), schedule=cron) for clock, cron in crons(job.when).items()), *once]
