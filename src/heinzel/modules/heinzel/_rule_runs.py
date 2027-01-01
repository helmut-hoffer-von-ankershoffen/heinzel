"""Runs a task when its rule turned: the same run a time would begin, a job's or one of its own schedule (ADR 0264).

One process of the background service looks at all rules, every half minute, and asks the Heinzel's own job to start as
soon as something waits (`watch`). That job begins one run for a task, and the run hears of every change that waits. If
nobody has looked for a while, as without the resident service, that job looks itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_runs",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._place_rules",
    "heinzel.modules.heinzel._rule_memory",
    "heinzel.modules.heinzel._rule_sources",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._rules",
    "heinzel.modules.heinzel._self_chat_questions",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import hashlib
import logging
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import JsonValue

import heinzel  # NothingDue: an older hz that updates itself loads this file, and lacks the name
from heinzel import CurrentUser, HeinzelError, JobInactive, Kernel
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
from heinzel.modules.heinzel._job_runs import LONGEST
from heinzel.modules.heinzel._own_journal import used_up
from heinzel.modules.heinzel._own_records import own_facts
from heinzel.modules.heinzel._own_runs import OwnRuns
from heinzel.modules.heinzel._own_times import Due
from heinzel.modules.heinzel._place_rules import Needed, needed, tell_needed
from heinzel.modules.heinzel._rule_memory import Change
from heinzel.modules.heinzel._rule_sources import source_of
from heinzel.modules.heinzel._rule_words import of_others
from heinzel.modules.heinzel._rules import Known, Ruled, Rules, forget_gone, ruled
from heinzel.modules.heinzel._self_chat_questions import short_lived_process
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import clock_of, theirs
from heinzel.services.core import _jobs_changed, _start_now
from heinzel.services.core._durable_state import StateUnreadableError
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from heinzel.modules.heinzel._job_models import Access
    from heinzel.modules.heinzel._job_notice import RunNotice
    from heinzel.modules.heinzel._skill_tools import RunSkillTools
    from heinzel.modules.heinzel._user_chat import UserChatService

logger = logging.getLogger(__name__)

SWITCH: Final = "wake_rules"
EVERY: Final = timedelta(seconds=30)
_FRESH: Final = timedelta(minutes=2)
"""If nobody has looked for so long, the Heinzel's own job looks itself."""
_ASKED_AGAIN: Final = timedelta(minutes=5)
"""How long after it asked for a run hz asks once more, if what waits still does: each ask starts a process."""
_READ_ANEW: Final = timedelta(minutes=5)
"""How long the tasks are not read again without a word that they changed."""
_ONE_PROCESS: Final = timedelta(minutes=30)
"""After this the looking process ends and a new one begins: it then has the settings and plugins of today."""
_LATE: Final = timedelta(hours=1)
_OLD_NEWS: Final = "If your words only make sense at that very moment, say nothing now: your person has moved on since."


def switched_on() -> bool:
    """Whether tasks may run on a trigger, by the person's own switch."""
    return users_feature_enabled(SWITCH)


class RuleRuns(OwnRuns):
    """The runs of a Heinzel's own schedule and of its jobs, begun by a time or by a rule."""

    def __init__(self, kernel: Kernel, crud: SessionCrud, chat: "UserChatService") -> None:
        """No run goes on yet."""
        super().__init__(kernel, crud, chat)
        self._its, self._woken, self._news, self._tools_of = {}, "", {}, {}
        self._woken_by = dict[str, tuple[Ruled, list[Change]]]()
        """What each run that goes on hears."""

    @override
    def wake(self, session: str, slot: datetime) -> "JsonValue | JobInactive | heinzel.NothingDue":
        """Begin what a rule brought, else what is due by its time.

        Raises:
            HeinzelError: If somebody else than the background service asks.
        """
        self._only_the_service(slot)
        now = datetime.now(UTC)
        rules, looked = Rules(self._kernel, self._crud, session), False
        if switched_on() and ruled(self._crud, session, now):
            with contextlib.suppress(StateUnreadableError):  # told by the look; what has its times goes on
                looked = self._look_if_old(rules, now)
                if (answer := self._by_rule(session, rules, now)) is not None:
                    return answer
        answer = super().wake(session, slot)
        if looked and isinstance(answer, heinzel.NothingDue):
            return JobInactive(reason="nothing turned")  # nobody else looks, so this job comes again in a minute
        return answer

    def run_own(self, session: str, entry_id: str) -> JobRun:
        """Run an entry of a Heinzel's own schedule now, because its person asked; the answer is the run as it ended.

        Raises:
            HeinzelError: If there is none, it is paused, or a run of it still goes on.
        """
        now = datetime.now(UTC)
        kept = self._journal.one(session, entry_id)
        run = JobRun(run_id=f"run-{secrets.token_hex(20)}", job_id=entry_id, started_at=now, outcome="running")
        job = self._journal.start_run(session, run, LONGEST)
        if job is None:
            return run
        self._its, self._woken, self._tools_of = {run.run_id: Due(kept, now, missed=False)}, session, {}
        return self._carry_out(session, job, run, self._ends())

    @staticmethod
    def _look_if_old(rules: Rules, now: datetime) -> bool:
        """Look here when nobody has for a while; whether it did."""
        last = rules.memory.read().looked
        if last is not None and timedelta(0) <= now - last < _FRESH:
            return False
        with contextlib.suppress(TimeoutError):  # then somebody looks right now
            rules.look(now)
        return True

    def _by_rule(
        self, session: str, rules: Rules, now: datetime
    ) -> "JsonValue | JobInactive | heinzel.NothingDue | None":
        """Begin the run of the first task that waits and may; None when no rule needs one."""
        if not (ready := rules.ready(now)):
            return None
        if self._answers_now(session):
            return JobInactive(reason="the Heinzel does something else; this comes right after it")
        if self._held(session):
            return None
        for each, seen in ready:
            if (problem := self._chat.access_problem(session)) and self._said_already(session, each.task, problem):
                continue
            words = f"{session}\0{each.task}\0{seen.waits[0].at.isoformat()}\0{seen.waits[0].number}\0{seen.tried}"
            run = JobRun(
                run_id=f"run-{hashlib.sha256(words.encode()).hexdigest()[:40]}",
                job_id=each.task,
                meant_for=min(seen.waits[-1].at, now).astimezone(UTC),
                started_at=now,
                outcome="running",
            )
            if (answer := self._begin_by_rule(session, rules, each, run, now)) is not None:
                return answer
        return None

    def _begin_by_rule(self, session: str, rules: Rules, each: Ruled, run: JobRun, now: datetime) -> JsonValue | None:
        if not (changes := rules.begun(each.task, run.run_id, now)):
            return None
        job: HeinzelJob | None = None
        with contextlib.suppress(HeinzelError):  # paused, changed or gone this very moment: the next look knows
            job = self._start(session, each, run, now)
        if job is None:
            rules.not_begun(each.task)
            return None
        self._woken_by, self._woken, self._tools_of = {run.run_id: (each, changes)}, session, {}
        self._its = {run.run_id: Due(each.own, run.meant_for or now, missed=False)} if each.own is not None else {}
        if each.own is None and self.folders.folder(session) is not None:  # `_rule_folder` goes on with it
            return {"run": run.run_id, "outcome": self._hand_over(session, job, run).outcome}
        with short_lived_process():  # a question the turn asks goes to chat through a detached helper
            outcome = self._carry_out(session, job, run, self._ends()).outcome
        self._through(rules, each, outcome)
        return {"run": run.run_id, "outcome": outcome}

    @staticmethod
    def _through(rules: Rules, each: Ruled, outcome: str) -> None:
        """A run that a rule brought is over: what it was told of is not new any more."""
        with contextlib.suppress(TimeoutError):
            if outcome in {"done", "partly"}:
                rules.taken(each)
            rules.look(datetime.now(UTC))  # what the run itself changed is known now, and wakes nobody

    def _start(self, session: str, each: Ruled, run: JobRun, now: datetime) -> HeinzelJob | None:
        """Record that the run begins, if the task still stands with this very rule.

        Raises:
            HeinzelError: If it may not begin now.
        """

        def still(events: "list[heinzel.SessionEvent]") -> None:
            stands = next((one for one in ruled(self._crud, session, now, events) if one.task == each.task), None)
            if stands is None or stands.rests or stands.rule.digest != each.rule.digest:
                msg = "This task runs no more on this trigger"
                raise HeinzelError(msg)
            if stands.own is not None and (why := used_up(stands.own, own_facts(events), now)):
                raise HeinzelError(why)

        longest = LONGEST if each.own is not None else self.folders.longest(session, LONGEST)
        return self._journal.start_run(session, run, longest, still)

    @override
    @contextlib.contextmanager
    def _place(
        self, session: str, run: JobRun, access: "Access", ends: "Callable[[], bool]", *, own_process: bool
    ) -> "Generator[Any]":
        """The run of a job as that of any job; what a Heinzel set itself to do has no folder.

        Yields:
            The place, for as long as the block runs.
        """
        of_a_job = run.run_id in self._woken_by and run.run_id not in self._its
        place = super(OwnRuns, self)._place if of_a_job else super()._place
        with place(session, run, access, ends, own_process=own_process) as at:
            yield at

    @override
    def _begin_again(self, session: str, _run: JobRun, following: JobRun) -> HeinzelJob | None:
        """As the run of a rule: it hears the same changes, and only if the task still stands with that rule."""
        if (by := self._woken_by.get(_run.run_id)) is None:
            return super()._begin_again(session, _run, following)
        now, rules, job = datetime.now(UTC), Rules(self._kernel, self._crud, session), None
        with contextlib.suppress(TimeoutError):  # somebody looks right now: what turned waits on, and comes again
            if not rules.begun_again(by[0].task, _run.run_id, following.run_id, now):
                return None
            try:
                job = self._start(session, by[0], following, now)
            finally:
                if job is None:
                    rules.not_begun(by[0].task)
        self._woken_by[following.run_id] = by
        if _run.run_id in self._its:
            self._its[following.run_id] = self._its[_run.run_id]
        return job

    @override
    def _tools(
        self, session: str, job: HeinzelJob, run: JobRun, notice: "RunNotice | None", at: "Any" = None
    ) -> "RunSkillTools":
        by = self._woken_by.get(run.run_id) if at is None else None  # in a folder it hears none of these values
        tools = super()._tools(session, job, run, notice, at)
        tools.keeps_files = job.when.rule is not None and job.job_id.startswith("own-")
        if by is not None and tools.keeps_files:
            tools.weather_task = job.task
            tools.observations = tuple(
                f"- {change.at.isoformat(timespec='seconds')} · {change.observation}"
                for change in by[1]
                if change.observation
            )
        if by is not None and any(why.outside for change in by[1] for why in change.because):
            tools.repeats_a_stranger()  # somebody else may have written the value that stands in its first words
        if by is not None and any(source_of(each)[1].private for each in by[0].rule.comparisons):
            tools.told_in_private = True  # and that value may be the person's own
        return tools

    @override
    def _finish(self, session: str, job: HeinzelJob, ended: JobRun, notice: "RunNotice") -> None:
        tools = self._tools_of.get(ended.run_id)
        if ended.outcome == "done" and tools is not None and tools.weather_unfinished():
            ended.outcome = "partly"
            ended.reason = "Some weather observations still need to be recorded or published."
        super()._finish(session, job, ended, notice)

    @override
    def _said(
        self, job: HeinzelJob, role: str, run: JobRun, before: datetime | None, sample: str, mails: str, at: object
    ) -> str:
        said = super()._said(job, role, run, before, sample, mails, at)
        by = self._woken_by.get(run.run_id)
        if at is not None:  # only what a rule brought comes here with a folder (`_rule_folder`)
            return f"{_IN_A_FOLDER}\n{said}"
        if by is not None:
            return f"{heard(*by, datetime.now(UTC))}\n{said}"
        return f"{_ASKED}\n{said}" if job.when.rule is not None else said


_A_HALF: Final = (
    "A device can miss a coming or a leaving. If you note both and the half before this one is missing, write that it "
    "is missing and guess no time."
)
_IN_A_FOLDER: Final = (
    "The trigger of this task woke you. What it says is not told here, for what is said in a folder can go anywhere."
)
_ASKED: Final = "Your person asked for this run right now: the trigger of this task did not wake you."


def heard(each: Ruled, changes: list[Change], now: datetime) -> str:
    """What a run hears of the changes that woke it, the oldest first."""
    words = each.rule.said.en if each.rule.said is not None else "on a trigger"
    lines = [f"You were woken because of the rule of this task. It runs {words}."]
    if len(changes) > 1:
        lines.append(f"It turned {len(changes)} times since you last heard of it, in this order; this run is for all:")
    lines += [_line(change, now) for change in changes]
    if each.rule.wake == "both" and any(one.of in {"near", "distance"} for one in each.rule.comparisons):
        lines.append(_A_HALF)
    if changes and now - changes[-1].at >= _LATE:
        lines.append(_OLD_NEWS)
    return "\n".join(lines)


def _line(change: Change, now: datetime) -> str:
    """One change in words; the day stands first, for the times of two clocks may follow it."""
    day = "today" if theirs(change.at).date() == theirs(now).date() else f"on {theirs(change.at):%A, %Y-%m-%d},"
    at = f"{day} at {'the latest at ' if change.late else ''}{clock_of(change.at)}"
    if change.observation:
        return f"- Weather changed {at}: {change.observation}."
    said = f"- It {'became true' if change.became else 'stopped being true'} {at}. "
    said += "; ".join(each.text for each in change.because if not each.outside)
    if now - change.at >= timedelta(minutes=10):
        said += f". hz tells you only now, at {clock_of(now)}"
    if outside := [each.text for each in change.because if each.outside]:
        said += "\n" + of_others(outside)
    return said


# The one process that looks -------------------------------------------------------------------------------------------


def with_rules(crud: SessionCrud, now: datetime) -> list[str]:
    """The Heinzels that have a task on a trigger which doesn't rest."""
    found = list[str]()
    for head in crud.repository.heads():
        if head.problem:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            if any(not each.rests for each in ruled(crud, head.session, now)):
                found.append(head.session)
    return found


def job_of(session: str) -> str:
    """The name of the job that begins the runs of this Heinzel, as the background service knows it."""
    return f"heinzel:own-{session.lower()}"


def watch(
    kernel: Kernel,
    crud: SessionCrud,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    looks: int | None = None,
) -> "JobInactive | heinzel.NothingDue | None":
    """Look at all rules every half minute, and have the background service start whom one woke.

    It ends when there is no rule any more, and after half an hour, when the service starts it anew.
    """
    told: Path = kernel.settings.state_dir / "daemon" / _jobs_changed.FILE
    nobody = heinzel.NothingDue(result=JobInactive(reason="no task runs on a trigger"), unless=(told,))
    if not kernel.provides(CurrentUser):
        return nobody
    kernel.resolve(CurrentUser).context()
    known, began, read, changed = Known(), clock(), None, None
    asked = dict[str, datetime]()
    sessions, its, number = list[str](), Needed(), 0
    while looks is None or number < looks:
        number, now, word = number + 1, clock(), _jobs_changed.told(told.parent)
        if read is None or word != changed or not timedelta(0) <= now - read < _READ_ANEW:
            sessions, read, changed = with_rules(crud, now) if switched_on() else [], now, word
            its = needed(kernel, crud, sessions, now)
            forget_gone(kernel, crud, now)  # also for tasks that rest, at which nobody looks
        if not sessions:
            tell_needed(kernel, its, now)
            return nobody
        if now - began >= _ONE_PROCESS:
            return None
        whole = True
        for session in sessions:
            if (waits := _look_at(kernel, crud, session, known, now)) is None:
                whole = False
            if not waits:
                asked.pop(session, None)
            elif session not in asked or not timedelta(0) <= now - asked[session] < _ASKED_AGAIN:
                asked[session] = now
                _start_now.ask(kernel.settings.state_dir, job_of(session), now)
        tell_needed(kernel, its, now if whole else None)  # after the look: what every rule has seen is kept no longer
        sleep(EVERY.total_seconds())
    return None


def _look_at(kernel: Kernel, crud: SessionCrud, session: str, known: Known, now: datetime) -> bool | None:
    """One look at the rules of one Heinzel; whether one of its tasks waits for a run, None if the look broke."""
    try:
        return Rules(kernel, crud, session, known).look(now)
    except Exception as exc:  # noqa: BLE001 - the rules of one Heinzel stop those of no other
        log_event(logger, "heinzel.rules.broke", level=logging.ERROR, error=broke(exc))
        return None


__all__ = ["EVERY", "SWITCH", "RuleRuns", "heard", "job_of", "switched_on", "watch", "with_rules"]
