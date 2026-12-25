"""Runs a Heinzel's jobs: at their times by the background service, and now by the person's press (ADR 0194).

One time of one job runs at most once, also after a crash: the start is written down before anything happens. hz runs
the approved commands itself, then the Heinzel has one turn with their answers. What became of it stands in its chat,
a failure too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_notice",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._self_chat_questions",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_stop",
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
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import CatchUp, CurrentUser, HeinzelError, JobInactive, JobLet, Kernel, Notifications
from heinzel.kernel import Progress
from heinzel.modules.heinzel._job_commands import GRACE, TOGETHER, Ran, Watch, run_commands
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_left import RunFile, left_runs
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, MayCommands
from heinzel.modules.heinzel._job_notice import RunNotice
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_times import crons, interval
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._job_turn import REQUESTS, JobTurn, commands_of, kinds_of, line_of, pace_of, said_to
from heinzel.modules.heinzel._self_chat_questions import short_lived_process
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import process_ends
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel.modules.heinzel._user_chat import UserChatService

logger = logging.getLogger(__name__)

BUSY: Final = timedelta(minutes=10)
"""How long a run waits while the Heinzel answers its person."""
MARGIN: Final = timedelta(minutes=2)
"""What a run may take beside its commands and its turn."""
EARLY: Final = timedelta(seconds=1)


def longest(job: HeinzelJob) -> timedelta:
    """How long a run of the job may take in all."""
    commands = sum(command.timeout_seconds + 3 * GRACE for command in commands_of(job))
    return min(timedelta(seconds=commands), TOGETHER) + timedelta(minutes=job.minutes) + BUSY + MARGIN


class JobRuns:
    """Begins, carries out and ends the runs of one owner's Heinzels."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, chat: "UserChatService") -> None:
        self._kernel, self._crud, self._chat, self._journal = kernel, crud, chat, JobJournal(crud)

    # The two ways a run begins ----------------------------------------------------------------------------------------

    def due(self, session: str, job_id: str, slot: datetime) -> JsonValue | JobInactive:
        """Run the job for one of its times; only the background service does.

        Raises:
            HeinzelError: If somebody else asks, or the time has not come.
        """
        context, now = self._chat.current.context(), datetime.now(UTC)
        if context.authentication != "daemon" or context.principal != self._chat.current.owner():
            msg = "Only the background service runs a job at its times; you can press Try it now, or use run-job-now"
            raise HeinzelError(msg)
        if slot.tzinfo is None or slot > now + EARLY:
            msg = "This time has not come"
            raise HeinzelError(msg)
        since = facts_of(self._crud.repository.control_read(session).events).since.get(job_id)
        if since is None or slot <= since:
            return JobInactive(reason="the job was not approved, or paused, at this time")
        moment = slot.astimezone(UTC).isoformat()
        run_id = f"run-{hashlib.sha256(f'{session}\0{job_id}\0{moment}'.encode()).hexdigest()[:40]}"
        run = JobRun(run_id=run_id, job_id=job_id, meant_for=slot.astimezone(UTC), started_at=now, outcome="running")
        try:
            job = self._journal.start_run(session, run, longest)
        except HeinzelError as exc:
            return JobInactive(reason=str(exc))
        if job is None:
            return JobInactive(reason="this time of the job ran already, or the run before it still goes on")
        with short_lived_process():  # a question the turn asks goes to chat through a detached helper
            return {"run": run_id, "outcome": self._carry_out(session, job, run, self._ends()).outcome}

    def now(self, session: str, job_id: str, *, wait: bool) -> JobRun:
        """Run the job now, because its person pressed; with `wait` the answer is the run as it ended.

        Raises:
            HeinzelError: If the job may not run, or a run of it still goes on.
        """
        now = datetime.now(UTC)
        run = JobRun(run_id=f"run-{secrets.token_hex(20)}", job_id=job_id, started_at=now, outcome="running")
        job = self._journal.start_run(session, run, longest)
        if job is None:  # a number drawn at random comes once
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
        return RunNotice(self._crud, lambda: self._kernel.resolve(Notifications), session, run_id, job)

    def _ends(self) -> Callable[[], bool]:
        return process_ends(self._kernel.resolve(Progress))

    # One run ----------------------------------------------------------------------------------------------------------

    def _carry_out(self, session: str, job: HeinzelJob, run: JobRun, ends: Callable[[], bool]) -> JobRun:
        """Do the work of a run that has begun, and write down how it ended, whatever happens."""
        began, rans = time.monotonic(), list[Ran]()
        notice = self._notice(session, run.run_id, job)
        file = RunFile(self._kernel.settings.state_dir, session, run.run_id)
        outcome, why, report = "failed", "It was stopped", ""  # what stays when Ctrl-C ends it at a terminal

        def finish() -> JobRun:
            ended = run.model_copy(
                update={
                    "outcome": outcome,
                    "reason": why,
                    "report": report,
                    "seconds": round(time.monotonic() - began, 1),
                    "answers": [ran.answer for ran in rans],
                }
            )
            self._finish(session, job, ended, notice)
            return ended

        try:
            with file.held():
                rans.extend(self._commands(session, job, run, file, ends))
                message = asyncio.run(self._turn(session, job, run, rans, notice, ends))
            why = "" if message.ending is None else "The Heinzel did not finish its report."
            outcome, report = "failed" if why else "done", message.text
        except HeinzelError as exc:
            outcome, why, report = "failed", str(exc)[:600], ""
        except Exception as exc:  # noqa: BLE001 - a run always ends with a word to its person
            log_event(logger, "heinzel.job.broke", level=logging.ERROR, error=broke(exc))
            outcome, why, report = "failed", "Something in hz broke; its log has more", ""
        except BaseException:
            finish()
            raise
        return finish()

    def _commands(
        self, session: str, job: HeinzelJob, run: JobRun, file: RunFile, ends: Callable[[], bool]
    ) -> list[Ran]:
        entries = [may for may in job.may if isinstance(may, MayCommands)]
        day = (run.meant_for or run.started_at).astimezone().date()
        return run_commands(entries, day, Watch(ends, file.began, lambda: self._holds(session, job)))

    def _holds(self, session: str, job: HeinzelJob) -> bool:
        """Whether the person's yes to exactly this job stands now."""
        try:
            return self._journal.approved(session, job.job_id) == job
        except HeinzelError:
            return False

    async def _turn(  # noqa: PLR0913, PLR0917 - the run and what it has so far
        self,
        session: str,
        job: HeinzelJob,
        run: JobRun,
        rans: list[Ran],
        notice: RunNotice,
        ends: Callable[[], bool],
    ) -> SessionMessage:
        """One turn of the Heinzel; it waits while the Heinzel answers its person.

        Raises:
            HeinzelError: If the turn can't run.
        """
        role = self._journal.standing(session).role
        tools = JobTools(self._crud, session, self._kernel, notice if job.tell != "never" else None, run=True)
        turn = JobTurn(said_to(job, role, run, rans, notice.before()), tools, kinds_of(job))
        pace = pace_of(job)

        def verify() -> None:
            if self._journal.approved(session, job.job_id) != job:
                msg = "This job was changed while it ran"
                raise HeinzelError(msg)

        def prepare() -> None:
            # Only now: a line in the chat that waits for its report would keep the person's own messages waiting.
            verify()
            self._crud.accept(session, MessageRequest(request_id=run.run_id, text=line_of(job, run)))
            begun.append(True)

        async def answer() -> SessionMessage:
            said = await self._chat.dispatch(
                session,
                run.run_id,
                verify,
                REQUESTS,
                pace.seconds,
                user_proposals=False,
                prepare=prepare,
                pace=pace,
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
        """
        until = time.monotonic() + BUSY.total_seconds()
        while time.monotonic() < until:
            if ends():
                msg = "hz was stopped during this run"
                raise HeinzelError(msg)
            if not self._answers_now(session):
                try:
                    return await answer()
                except HeinzelError:
                    if begun or not self._answers_now(session):
                        raise  # else the person's message was a moment faster
            await asyncio.sleep(min(1.0, BUSY.total_seconds()))
        msg = f"The Heinzel was busy with something else for {BUSY.total_seconds() / 60:.0f} minutes"
        raise HeinzelError(msg)

    def _answers_now(self, session: str) -> bool:
        """Whether another turn of this Heinzel goes on."""
        try:
            with self._crud.repository.main_writer(session):
                return False
        except HeinzelError:
            return True

    def _finish(self, session: str, job: HeinzelJob, ended: JobRun, notice: RunNotice) -> None:
        self._journal.end_run(session, ended)
        if ended.outcome == "failed" and not ended.report:
            self._say_failure(session, job, ended)
        if job.tell == "never" or notice.used:
            return
        text = ""
        if ended.outcome == "failed":
            text = f"This run did not get done: {ended.reason}"
        elif job.tell == "every-time":
            text = ended.report
        if text:
            with contextlib.suppress(HeinzelError):  # the report in the chat is there all the same
                notice.send(text)

    def _say_failure(self, session: str, job: HeinzelJob, ended: JobRun) -> None:
        """Answer the run's line in the chat with what went wrong, in hz's own words, unless it has an answer."""
        turn, repository = interactive_turn_id(ended.run_id), self._crud.repository
        known = sum(answer.outcome == "answered" for answer in ended.answers)
        lines = [f"This run did not get done: {ended.reason.rstrip('.')}."]
        if ended.answers:
            lines.append(f"{known} of its {len(ended.answers)} commands had answered. Their answers are kept with it.")
        with contextlib.suppress(HeinzelError):
            if not any(e.key == f"message-{ended.run_id}" for e in repository.control_read(session).events):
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
                    text=" ".join(lines),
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
                reason = " ".join(filter(None, ["hz was ended in the middle of it, so its result is not known.", said]))
                ended = run.model_copy(update={"outcome": "failed", "reason": reason})
                if job is None:  # removed meanwhile: nobody waits for a word about it
                    self._journal.end_run(left.session, ended)
                else:
                    self._finish(left.session, job, ended, self._notice(left.session, left.run_id, job))
            left.path.unlink(missing_ok=True)
        return len(runs)


def job_lets(kernel: Kernel, crud: SessionCrud, runs: JobRuns) -> list[JobLet]:
    """The times of every approved job that is on, read afresh; a Heinzel whose journal is damaged has none."""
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
                if job.approved is not None and not job.paused:
                    lets.extend(_lets(runs, head.session, job.approved))
    return lets


def _lets(runs: JobRuns, session: str, job: HeinzelJob) -> list[JobLet]:
    """One for each clock time, or one for the interval; a job that runs only when asked has none."""

    def run(slot: datetime) -> JsonValue | JobInactive:
        return runs.due(session, job.job_id, slot)

    def unavailable() -> JsonValue:
        msg = "This job runs at its times only; use run-job-now to try it"
        raise HeinzelError(msg)

    name = f"job-{session.lower()}-{hashlib.sha256(job.job_id.encode()).hexdigest()[:12]}"

    def let(suffix: str, *, schedule: str = "", every: timedelta | None = None) -> JobLet:
        return JobLet(
            name=f"{name}-{suffix}",
            func=unavailable,
            run_for_slot=run,
            scheduled_only=True,
            summary=f"{job.title}, a job you approved",
            schedule=schedule,
            every=every,
            timeout=longest(job) + MARGIN,
            retries=0,
            catch_up=CatchUp.LATEST,
        )

    if (every := interval(job.when)) is not None:
        return [let("every", every=every)]
    return [let(clock.replace(":", ""), schedule=cron) for clock, cron in crons(job.when).items()]
