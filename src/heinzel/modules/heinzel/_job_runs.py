"""Runs a Heinzel's jobs: at their times by the background service, and now when the person asks (ADR 0194).

One time of one job runs at most once, also after a crash: the start is written down before anything happens. The
Heinzel has one turn with its job and the time. What became of it stands in its chat, a failure too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_again",
    "heinzel.modules.heinzel._job_answers",
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_first",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_kept",
    "heinzel.modules.heinzel._job_known",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_looked",
    "heinzel.modules.heinzel._job_notice",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._mood_profile",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._self_chat_questions",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._taken_up",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._turn_words",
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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import CatchUp, CurrentUser, HeinzelError, JobInactive, JobLet, Kernel, Notifications
from heinzel.kernel import Progress
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_again import again_words, begins_again, gone_in, language_for
from heinzel.modules.heinzel._job_answers import answers_mail, how_the_mails_stand
from heinzel.modules.heinzel._job_choice import RunSays
from heinzel.modules.heinzel._job_first import FIRST, name_of_person, sample_line
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_kept import pinned
from heinzel.modules.heinzel._job_known import Reports, note_only_the_web, with_last_look
from heinzel.modules.heinzel._job_left import RunFile, left_runs
from heinzel.modules.heinzel._job_limit import limit_of, tell_if_held, used_by
from heinzel.modules.heinzel._job_looked import looked_at_by
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun
from heinzel.modules.heinzel._job_notice import RunNotice
from heinzel.modules.heinzel._job_reads import readable
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_sources import not_asked
from heinzel.modules.heinzel._job_times import crons, interval, next_in_words, usual_on
from heinzel.modules.heinzel._job_turn import (
    PACE,
    REQUESTS,
    JobTurn,
    clock_words,
    kinds_of,
    line_of,
    places_of,
    said_to,
)
from heinzel.modules.heinzel._key_limit import limit_behind
from heinzel.modules.heinzel._model_names import of_reply
from heinzel.modules.heinzel._model_versions import gone
from heinzel.modules.heinzel._mood_profile import told_in_profile
from heinzel.modules.heinzel._one_day import comes_at, own_moments
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._self_chat_questions import short_lived_process
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._skill_tools import RunSkillTools, run_ended
from heinzel.modules.heinzel._taken_up import TakenUp, comes_first
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import process_ends
from heinzel.modules.heinzel._turn_words import reason_of
from heinzel.modules.heinzel._typed_words import written_after_reading
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._private_data import DataKind

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._job_tools import JobTools
    from heinzel.modules.heinzel._model_names import RanOn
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


_MODELS_GONE: Final = 3
"""How often a run begins again at most because its model is gone."""


class _DayUsedUpError(HeinzelError):
    """The run's turn came after the runs before it had used up the day."""


def _worth(meters: "list[TurnMeter]") -> float | None:
    """What a run was worth, all its turns together: one that met its person's message began anew."""
    known = [usd for meter in meters if (usd := meter.known_usd) is not None]
    return round(sum(known), 6) if known else None


def _not_done(message: SessionMessage, tools: "JobTools") -> str:
    """Why a run that came to its end did not do its job; empty when it did."""
    if message.ending is not None:
        unknown = "" if message.ending == "tokens" else "the AI gave no answer that hz could use"
        why = reason_of(message.ending, PACE, message.problem[:500] or unknown)
        return f"The Heinzel did not finish its report: {why}."
    if nothing := tools.unread.nothing():
        return nothing
    from heinzel.modules.heinzel._job_report import is_stray  # noqa: PLC0415 - the engine is loaded by the run itself

    return f"The Heinzel wrote only “{tools.report.strip()}”, which is no report." if is_stray(tools.report) else ""


@dataclass
class _Ended:
    """How a run ended, by the names its record has for it; as it begins, what stays when Ctrl-C ends it."""

    outcome: str = "failed"
    reason: str = "It was stopped"
    report: str = ""
    unread: list[str] = field(default_factory=list[str])
    read: list[DataKind] = field(default_factory=list[DataKind])
    left: list[str] = field(default_factory=list[str])
    limit: str | None = None
    ran_on: "RanOn | None" = None

    def take(self, message: SessionMessage, tools: "JobTools", says: RunSays) -> None:
        """What a turn that came to its end leaves."""
        self.report = "\n\n".join(filter(None, [tools.begins, tools.reported()]))
        self.unread, self.read, self.limit = tools.missing(), tools.unread.read(), message.limit
        self.reason = _not_done(message, tools)
        self.outcome = "failed" if self.reason else "done"
        says.keep(message.backend_binding, self.ran_on, done=not self.reason)
        self.left = tools.unread.for_the_next(finished=not self.reason and not tools.cut)
        if tools.cut and not self.left:
            self.outcome, self.reason = "partly", tools.cut
        if not self.reason and (whole := tools.unread.left_out(tools.expected)):
            self.outcome, self.reason = "partly", whole


class JobRuns:
    """Begins, carries out and ends the runs of one owner's Heinzels."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, chat: "UserChatService") -> None:
        # The journal that also knows the runs of the Heinzel's own schedule (ADR 0206): `tidy` ends those, too.
        self._kernel, self._crud, self._chat, self._journal = kernel, crud, chat, OwnJournal(crud)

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
        try:
            job = self._journal.start_run(session, run, LONGEST)
        except HeinzelError as exc:
            return JobInactive(reason=str(exc))
        if job is None:
            return JobInactive(reason="this time of the job ran already, or the run before it still goes on")
        with short_lived_process():  # a question the turn asks goes to chat through a detached helper
            return {"run": run_id, "outcome": self._carry_out(session, job, run, self._ends()).outcome}

    def _counts(self, session: str, events: "list[SessionEvent]", job_id: str, slot: datetime, *, once: bool) -> bool:
        """Whether this time of the job stands now, as its person may have moved it a moment ago."""
        with contextlib.suppress(HeinzelError):  # a job that can't be read says so when it starts
            when = next(each.job.when for each in self._journal.jobs(session, events) if each.job.job_id == job_id)
            return slot in own_moments(when) if once else comes_at(when, slot)
        return True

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
        job = self._journal.start_run(session, run, LONGEST)
        if job is None:
            return run
        ends = self._ends()
        if wait:
            return self._carry_out(session, job, run, ends)
        context = contextvars.copy_context()
        work = threading.Thread(
            target=context.run, args=(self._carry_out, session, job, run, ends), name="hz-job-now", daemon=True
        )
        work.start()
        return run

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

    def _carry_out(self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool]) -> JobRun:
        """Do the work of a run that has begun; when its model is gone it begins again, on the one that takes over."""
        for left in range(_MODELS_GONE, -1, -1):
            ended = self._one_run(session, job, run, ends, more=left > 0)
            if not begins_again(ended):
                return ended
            words = hashlib.sha256(f"{run.run_id}\0again".encode()).hexdigest()[:40]
            began = {"run_id": f"{FIRST if run.run_id.startswith(FIRST) else 'run-'}{words}"}
            following = run.model_copy(update={**began, "started_at": datetime.now(UTC)})
            try:
                same = self._begin_again(session, run, following)
            except HeinzelError:  # paused or taken away meanwhile
                return ended
            if same is None:
                return ended
            job, run = same, following
        return ended

    def _begin_again(self, session: str, _run: JobRun, following: JobRun) -> HeinzelJob | None:
        """Record that `following` begins in the place of the run before it.

        Raises:
            HeinzelError: If the job may not run any more.
        """
        return self._journal.start_run(session, following, LONGEST)

    def _gone(self, session: str) -> frozenset[str]:
        """The models that hz knows to be gone on the AI of this Heinzel."""
        try:
            return gone(self._chat.names_kept, self._chat.access_of(session))
        except HeinzelError:
            return frozenset()

    def _one_run(
        self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool], *, more: bool = False
    ) -> JobRun:
        """One run to its end, and write down how it ended, whatever happens; `more`: another may take its place."""
        began, notice, end = time.monotonic(), self._notice(session, run.run_id, job), _Ended()
        file = RunFile(self._kernel.settings.state_dir, session, run.run_id)
        meters: list[TurnMeter] = []
        tools: JobTools | None = None
        there = self._gone(session)

        def again() -> str:  # nothing was done yet, so nothing happens twice
            lost = gone_in(meters, there) if more else ""
            return again_words(lost, language_for(self._crud, session, job)) if lost else ""

        def finish() -> JobRun:
            if end.outcome == "failed" and (anew := again()):
                end.outcome, end.reason, end.report = "skipped", anew, ""
            ended = run.model_copy(
                update={
                    **vars(end),
                    "seconds": round(time.monotonic() - began, 1),
                    "cost_usd": _worth(meters),
                    **looked_at_by(tools),  # also of a run that failed or was stopped
                }
            )
            self._finish(session, job, ended, notice)
            run_ended(self._kernel, ended)
            return ended

        try:
            with file.held():
                access = self._journal.access(session)
                tools = self._tools(session, job, run, notice if job.tell == "needs-you" else None)
                before = self._journal.runs(session, job.job_id, 2)[1:]
                tools.unread.begins_with(before[0].left if before and answers_mail(access) else [])
                tools.unread.next_run = next_in_words(job.when, run.started_at)
                tools.again = again
                tools.instead = says = RunSays(self._chat, self._crud, session, job, access)
                message = asyncio.run(self._turn(session, job, run, access, tools, ends, meters))
            if not tools.anew:
                note_only_the_web(self._crud, session, run.run_id, tools)
                # One that failed before anything answered ran on nothing, whatever it asked for.
                answered = message.ending is None or any(meter.used for meter in meters)
                end.ran_on = of_reply(message.backend_binding, message.used) if answered else None
                self._say_what_waits(job, notice, len(tools.unread.waits))
                end.take(message, tools, says)
        except _DayUsedUpError as exc:
            end.outcome, end.reason = "skipped", str(exc)
        except HeinzelError as exc:
            end.outcome, end.reason, end.report = "failed", str(exc)[:600], ""
            end.limit = limit_behind(self._crud, session, end.reason)
        except Exception as exc:  # noqa: BLE001 - a run always ends with a word to its person
            log_event(logger, "heinzel.job.broke", level=logging.ERROR, error=broke(exc))
            end.outcome, end.reason, end.report = "failed", "Something in this app broke; its log has more", ""
        except BaseException:
            finish()
            raise
        return finish()

    def _tools(self, session: str, job: HeinzelJob, run: JobRun, notice: RunNotice | None) -> RunSkillTools:
        """What the turn of this run can do beside reading."""
        turn, about = interactive_turn_id(run.run_id), f"{job.title} {job.task}"
        tools = RunSkillTools(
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
        tools.told, tools.told_job = job.task, job.job_id
        tools.told_in_private = written_after_reading(self._crud, session, job.job_id)
        return tools

    def _said(  # noqa: PLR0913, PLR0917 - the run, and what hz knows about it
        self, job: HeinzelJob, role: str, run: JobRun, before: datetime | None, sample: str, mails: str
    ) -> str:
        """What the Heinzel hears of this run."""
        return said_to(job, role, run, before, name_of_person(self._kernel), sample, mails)

    async def _turn(  # noqa: PLR0913, PLR0917 - the run and what it has so far
        self,
        session: str,
        job: HeinzelJob,
        run: JobRun,
        access: Access,
        tools: RunSkillTools,
        ends: Callable[[], bool],
        meters: "list[TurnMeter]",
    ) -> SessionMessage:
        """One turn of the Heinzel with `tools`; it waits while the Heinzel answers its person.

        Raises:
            HeinzelError: If the turn can't run.
        """
        if problem := self._chat.access_problem(session):
            raise HeinzelError(problem)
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
            runs_on=pinned(self._crud.repository.control_read(session).events, job, self._chat.access_of(session)),
        )
        if run.run_id.startswith(FIRST) and turn.is_sample(job):
            tools.begins = sample_line(job, run.started_at)
        mails = how_the_mails_stand(self._kernel, session, tools.unread.left) if turn.answers else ""
        tools.begins_with_mails = bool(mails)
        said = with_last_look(self._said(job, standing.role, run, before.last, tools.begins, mails), before, tools)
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

        def verify() -> None:
            self._journal.may_run(session, job.job_id)
            now = self._journal.access(session).may
            if any(may not in now for may in access.may):
                msg = "You took back what this Heinzel may use while it ran"
                raise HeinzelError(msg)

        tools.still = verify

        def prepare() -> None:
            # Only now: a line in the chat that waits for its report would keep the person's own messages waiting.
            verify()
            if run.meant_for is not None and limit_of(self._crud, session, at_most=True).until is not None:
                msg = "The runs before it had used up what this Heinzel's jobs may use in a day."
                raise _DayUsedUpError(msg)
            self._crud.accept(session, MessageRequest(request_id=run.run_id, text=line_of(job, run)))
            begun.append(True)

        async def answer() -> SessionMessage:
            said = await self._chat.dispatch(
                session,
                run.run_id,
                verify,
                REQUESTS,
                PACE.seconds,
                user_proposals=False,
                prepare=prepare,
                pace=PACE,
                reads_data=bool(turn.reads),
                job=turn,
            )
            return said.message

        begun = list[bool]()
        return await self._when_free(session, answer, begun, ends)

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
            _DayUsedUpError: If its turn came too late for the day's limit.
        """
        until, first = time.monotonic() + BUSY.total_seconds(), 0.0
        while time.monotonic() < until:
            if ends():
                msg = "hz was stopped during this run"
                raise HeinzelError(msg)
            free = not self._answers_now(session)
            if free and comes_first(self._crud, session):
                first = first or time.monotonic() + PERSON_FIRST
                free = time.monotonic() > first
            if free:
                try:
                    return await answer()
                except _DayUsedUpError:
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
        self._journal.end_run(session, ended)
        told_in_profile(self._kernel, self._crud, session)
        try:
            self._report(session, job, ended, notice)
        finally:
            self._held(session)
            TakenUp(self._chat, self._crud, self._chat.current).after_a_run(session)

    def _report(self, session: str, job: HeinzelJob, ended: JobRun, notice: RunNotice) -> None:
        """Say how the run ended, in the chat and as the job wants it."""
        if (ended.outcome == "failed" and not ended.report) or begins_again(ended):
            self._say_failure(session, job, ended)
        if job.tell == "never" or notice.used:
            return
        text, outside, at = "", "", clock_words(ended.meant_for or ended.started_at)
        if ended.outcome == "failed":
            text = f"This run did not get done: {ended.reason}"
            outside = f"The run of {at} did not get done. The chat says why."
        elif job.tell == "every-time":
            text, outside = ended.report, f"The report of {at} is in the chat."
        if text:
            with contextlib.suppress(HeinzelError):  # the report in the chat is there all the same
                notice.send(text, ordered=ended.outcome != "failed", outside=outside)

    def _say_failure(self, session: str, job: HeinzelJob | None, ended: JobRun) -> None:
        """Answer the run's line in the chat with what went wrong, in hz's own words, unless it has an answer.

        Without its `job` only a line that is there gets one, for it would hold up what the person writes.
        """
        turn, repository, anew = interactive_turn_id(ended.run_id), self._crud.repository, begins_again(ended)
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
                    text=f"{'' if anew else 'This run did not get done: '}{ended.reason.rstrip('.')}.",
                    at=datetime.now(UTC),
                    status="completed" if anew else "failed",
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
                reason = " ".join(
                    filter(None, ["This app was closed in the middle of it, so its result is not known.", said])
                )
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
    for head in heads:
        if head.problem:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            standing = JobJournal(crud).standing(head.session)
            if standing.retired:
                continue
            for job in standing.jobs:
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
