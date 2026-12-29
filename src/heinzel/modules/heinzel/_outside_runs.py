"""Does the tasks of outside agents: one turn of the Heinzel for each, also when no page is open (ADR 0247).

A task never waits among the person's own messages, and it is no turn of their talk: it runs like a job, as soon as the
Heinzel is free. What a run begins with is written down before anything happens, so no task is done twice. A job of
every minute picks up what nobody did, because hz was closed, a limit was reached or the Heinzel was busy for long.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._outside_agents",
    "heinzel.modules.heinzel._outside_ask",
    "heinzel.modules.heinzel._outside_places",
    "heinzel.modules.heinzel._outside_room",
    "heinzel.modules.heinzel._outside_same",
    "heinzel.modules.heinzel._outside_shut",
    "heinzel.modules.heinzel._outside_switch",
    "heinzel.modules.heinzel._outside_turn",
    "heinzel.modules.heinzel._own_ask",
    "heinzel.modules.heinzel._rule_marks",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._taken_up",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_now",
]

import asyncio
import contextvars
import html
import json
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, Final

from heinzel import CurrentUser, HeinzelError, NothingDue, Notifications, clean_text
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._data_journal import note_heard, note_stranger
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_left import RunFile, folder_of, left_runs
from heinzel.modules.heinzel._job_limit import day_limit, limit_of, tell_if_held
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun
from heinzel.modules.heinzel._job_reads import reads_by_name
from heinzel.modules.heinzel._job_records import ANSWERED, STARTED, facts_of
from heinzel.modules.heinzel._job_runs import BUSY, MARGIN, JobRuns
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_turn import kinds_of, places_of
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_ask import ask_for_hearing, note_wanted
from heinzel.modules.heinzel._outside_journal import Known, OutsideJournal
from heinzel.modules.heinzel._outside_places import ASKED, LOST, left_by, not_made, placed, pressed_at
from heinzel.modules.heinzel._outside_room import REFUSED, on_no_card
from heinzel.modules.heinzel._outside_same import Suggested
from heinzel.modules.heinzel._outside_shut import shut_out
from heinzel.modules.heinzel._outside_switch import lets_in
from heinzel.modules.heinzel._outside_turn import (
    MINUTES,
    PACE,
    REQUESTS,
    OutsideTools,
    OutsideTurn,
    private_kinds,
    question_of,
    said_to,
)
from heinzel.modules.heinzel._own_ask import own_asked
from heinzel.modules.heinzel._rule_marks import runs_by_rule_now
from heinzel.modules.heinzel._rule_sides import for_others, title_for_others
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._taken_up import TakenUp
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_now import UNSEEN
from heinzel.services.core import _jobs_changed
from heinzel.services.core._error_kind import broke
from heinzel.services.core._held_work import go_on
from heinzel.services.core._left_programs import born
from heinzel.services.core._logging import log_event
from heinzel.services.core._private_control import private_read
from heinzel.spec._helper_note import ASKED_BY

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.services.session._outside_tasks import Agent, TaskState

logger = logging.getLogger(__name__)

JOB: Final = "outside"
"""What such a turn is counted as, beside the Heinzel's own jobs."""
AT_ONCE: Final = 4
"""How many Heinzels one process has working on tasks at the same time."""
LEFT: Final = timedelta(seconds=30)
"""A task nobody began for so long has lost the process that wanted to."""
_STOPPED: Final = "The agent stopped this task"
_OFF: Final = "The person has switched off that agents work with their Heinzels"
_RUN: Final = "run-out-"
"""How the id of such a run begins."""
SHARE: Final = 0.5
"""So much of the day's limit tasks from outside may use; the rest is for the person's own jobs."""
CUT_OFF: Final = "hz was closed in the middle of it, so what is done of it is not known"
_places = threading.BoundedSemaphore(AT_ONCE)
_mine: Final = set[str]()
"""The runs that go on in this process. An update that replaces it in place keeps its number and forgets these."""


class _HeldError(HeinzelError):
    """This task can't begin now, and why."""


class _AnewError(HeinzelError):
    """The task is another one than a moment ago."""


@dataclass(slots=True)
class _Work:
    """One run, from the moment its task is chosen."""

    task: Known
    run_id: str = field(default_factory=lambda: f"{_RUN}{secrets.token_hex(16)}")
    meters: "list[TurnMeter]" = field(default_factory=list["TurnMeter"])
    begun: list[bool] = field(default_factory=list[bool])
    asked: frozenset[str] = frozenset()
    """The cards that waited before it."""
    tools: "OutsideTools | None" = None
    refused: dict[str, str] = field(default_factory=dict[str, str])
    """The changes that may not wait for the person beside all that waits, and why (`_outside_room`)."""
    lost: list[str] = field(default_factory=list[str])
    """The cards of earlier runs that can't be read any more; it hears of them."""

    @property
    def session(self) -> str:
        """The Heinzel's own conversation."""
        return self.task.heinzel

    def job(self) -> HeinzelJob:
        """What it looks like among the runs of its jobs."""
        return HeinzelJob(job_id=JOB, title=f"From {self.task.agent_name}"[:80], task="Do what an outside agent asks.")

    def run(self) -> JobRun:
        """The same as a run, which has just begun."""
        now = datetime.now(UTC)
        return JobRun(run_id=self.run_id, job_id=JOB, meant_for=now, started_at=now, outcome="running")


_ADDRESS: Final = re.compile(r"(\b(?:(?:https?|ftp|mailto|xmpp|tel|heinzel|hz)(?=:)|www(?=\.))|@)", re.IGNORECASE)
"""What an address begins with, and the @ of a mail address; behind it stands a character nobody sees, so the page makes
no link of it."""
_UNSEEN: Final = "\u200b"


def _as_text(words: str) -> str:
    return html.escape(_ADDRESS.sub(r"\1" + _UNSEEN, words), quote=False).replace("[", "\\[")


def quoted(agent: str, words: Iterable[str]) -> str:
    """The agent's name and words in the chat, as text: no picture, comment or link of theirs is one there."""
    lines = "\n".join(f"> {line}" for line in _as_text("\n\n".join(words)).splitlines()) or "> …"
    return f"> **From “{_as_text(' '.join(agent.split()))}”, a program outside**\n{lines}"


class OutsideTasks(JobRuns):
    """Begins, does and ends what outside agents ask of one owner's Heinzels."""

    @property
    def journal(self) -> OutsideJournal:
        """The record of the tasks."""
        return OutsideJournal(self._crud)

    def is_busy(self, session: str) -> bool:
        """Whether it is in the middle of something, for an agent: not that a task on a trigger runs right now."""
        return self._answers_now(session) and not runs_by_rule_now(self._crud, session)

    # Beginning --------------------------------------------------------------------------------------------------------

    def look(self, heinzels: Iterable[str]) -> list[threading.Thread]:
        """Have each of these do what waits for it; this returns at once, and an update waits for the work."""
        ends, threads = self._ends(), list[threading.Thread]()
        for heinzel in dict.fromkeys(heinzels):
            context = contextvars.copy_context()
            context.run(UNSEEN.set, True)  # noqa: FBT003 - the value of a variable
            thread = context.run(go_on, partial(self._work, heinzel, ends), "hz-task")
            if thread is not None:  # else the job of every minute begins it
                threads.append(thread)
        return threads

    def _work(self, heinzel: str, ends: Callable[[], bool]) -> None:
        """Task after task until none waits for it; somebody else may do that at the same time."""
        with self._kernel.resolve(CurrentUser).local("daemon"):
            try:
                with self.journal.working(heinzel), _places:
                    while not ends() and (task := self._next(heinzel)) is not None:
                        if not self._once(_Work(task), ends):
                            return
            except HeinzelError as exc:
                if not getattr(exc, "busy", False):
                    log_event(logger, "heinzel.task.unread", level=logging.WARNING, error=broke(exc))
            except Exception as exc:  # noqa: BLE001 - nobody hears a thread that breaks; the minute job looks again
                log_event(logger, "heinzel.task.broke", level=logging.ERROR, error=broke(exc))

    def _next(self, heinzel: str) -> Known | None:
        """The oldest that waits; one whose agent is not let in comes last, so that it holds up nobody else's."""
        waiting = [each for each in self.journal.all().values() if each.heinzel == heinzel and each.waits]
        out = shut_out(waiting)
        return min(waiting, key=lambda each: (each.key in out, each.changed or each.given.ts), default=None)

    def _why_not(self, session: str, by: "Agent", *, at_most: bool = False) -> str:
        """Why it can't begin now, for the agent; empty when it can."""
        if not lets_in(token=by.by_token):
            return _OFF
        if is_retired(self._crud.repository.control_read(session).events):
            return "This Heinzel is retired"
        if problem := self._chat.access_problem(session):
            return f"It can't work now: {problem.rstrip('.')}"
        if limit_of(self._crud, session, at_most=at_most).until is not None:
            tell_if_held(self._crud, session, lambda: self._kernel.resolve(Notifications))
            return "It has used up what its work may use in a day; it goes on after midnight"
        if share_used(self._crud, session, at_most=at_most):
            return "It has used up what tasks from outside may use in a day; it goes on after midnight"
        return ""

    # One run ----------------------------------------------------------------------------------------------------------

    def _once(self, work: _Work, ends: Callable[[], bool]) -> bool:
        """Do one task as far as it goes in one turn; False when none can begin now."""
        if OutsideAgents(self.journal).of(work.task.by).away:  # it was given in the moment its agent was sent away
            self.journal.stop(work.task.by, work.task.key)
            return True
        if self.journal.stop_if_gone(work.task):
            return True
        if why := self._why_not(work.session, work.task.by):
            return self._holds(work, why)
        _mine.add(work.run_id)
        try:
            return self._one_run(work, ends)
        finally:
            _mine.discard(work.run_id)
            if work.begun:  # what the person wrote meanwhile is answered now, also when their page is closed
                TakenUp(self._chat, self._crud, self._chat.current).after_a_run(work.session)

    def _one_run(self, work: _Work, ends: Callable[[], bool]) -> bool:
        began, outcome, why = time.monotonic(), "failed", "It was stopped"
        with RunFile(self._kernel.settings.state_dir, work.session, work.run_id).held():
            try:
                said = asyncio.run(self._when_free(work.session, lambda: self._answer(work), work.begun, ends))
                why = _why_failed(said, work.tools) if work.tools is not None else ""
                outcome = "failed" if why else "done"
            except _AnewError:
                return True
            except HeinzelError as exc:
                stopped = self.journal.all()[work.task.key].stopped is not None
                why = _STOPPED if stopped else str(exc)[:600]
            except Exception as exc:  # noqa: BLE001 - it always ends with a word for the one who waits
                log_event(logger, "heinzel.task.broke", level=logging.ERROR, error=broke(exc))
                why = "Something in this app broke; its log has more"
            finally:
                if work.begun:
                    self._end(work, outcome, why, time.monotonic() - began)
        return True if work.begun else self._holds(work, why)

    def _holds(self, work: _Work, why: str) -> bool:
        self.journal.hold(work.task.key, why)
        return False

    def _end(self, work: _Work, outcome: str, why: str, seconds: float) -> None:
        """Write down how it ended: for the agent, and among the runs of this Heinzel."""
        report = work.tools.report if work.tools is not None else ""
        events = self._crud.repository.control_read(work.session).events
        declined = work.tools is not None and work.tools.declined
        full = next(iter(work.refused.values()), "")
        state: TaskState = "asks-you" if question_of(report) else "declined" if declined or full else "done"
        state = "failed" if outcome == "failed" else state
        kinds = self._kinds(events, work.run_id, work.task.kinds)
        cards = [each for each in open_cards(events) if each not in work.asked]
        if work.tools is not None and work.tools.unread.waits:  # a change at a place stands elsewhere
            cards += left_by(self._kernel, work.session, work.run_id)
        # First the card, then the end: an agent that looks in between never hears that nobody was asked.
        self._ask(work.task.key, report, kinds)
        self.journal.end(
            work.task.key, work.run_id, state, report, why=why or full, kinds=kinds, cards=cards, lost=work.lost
        )
        known = [usd for meter in work.meters if (usd := meter.known_usd) is not None]
        ended = work.run().model_copy(
            update={
                "outcome": outcome,
                "reason": why,
                "report": report,
                "seconds": round(seconds, 1),
                "cost_usd": round(sum(known), 6) if known else None,
            }
        )
        self._journal.end_run(work.session, ended)
        if outcome == "failed":
            self._say_failure(work.session, work.job(), ended)  # nothing, if it has an answer
        tell_if_held(self._crud, work.session, lambda: self._kernel.resolve(Notifications))

    def _kinds(self, events: "Sequence[SessionEvent]", run_id: str, before: "Sequence[str]" = ()) -> list[str]:
        """What of the person's the answer of this run may repeat."""
        return private_kinds(events, interactive_turn_id(run_id), before, reads=reads_by_name(self._kernel))

    def _ask(self, key: str, report: str, kinds: "Sequence[str]") -> None:
        """Ask the person whether the agent may hear this answer, if it repeats something of theirs."""
        known = self.journal.all()[key]
        read = list(dict.fromkeys([*known.kinds, *kinds]))
        if not report or not read or known.stopped is not None:
            return
        try:
            task = str(self.journal.words(known.lines[0]).get("task", ""))
            if ask_for_hearing(self._crud, known, read, task, report):
                _jobs_changed.tell(self._kernel.settings.state_dir)
        except HeinzelError as exc:  # the answer stays here, and the agent hears that nobody was asked
            log_event(logger, "heinzel.task.unasked", level=logging.WARNING, error=broke(exc))

    async def _answer(self, work: _Work) -> SessionMessage:
        """One turn for the task."""
        ASKED_BY.set(ASKED.format(agent=work.task.agent_name))  # each card this turn leaves says so
        REFUSED.set(work.refused)
        turn = self._turn_for(work)
        still = partial(self._require_still, work.task, self._journal.access(work.session))
        turn.tools.still = still
        said = await self._chat.dispatch(
            work.session,
            work.run_id,
            still,
            REQUESTS,
            PACE.seconds,
            user_proposals=False,
            prepare=lambda: self._begin_turn(work),
            pace=PACE,
            reads_data=bool(turn.reads),
            job=turn,
        )
        return said.message

    def _require_still(self, task: Known, access: Access) -> None:
        """Go on only while the agent wants the task and the Heinzel may still use what it began with.

        Raises:
            HeinzelError: If the Heinzel is retired, the task is stopped, or the person took something back.
        """
        if not lets_in(token=task.by.by_token):
            raise HeinzelError(_OFF)
        if is_retired(self._crud.repository.control_read(task.heinzel).events):
            msg = "This Heinzel is retired"
            raise HeinzelError(msg)
        if self.journal.all()[task.key].stopped is not None:
            raise HeinzelError(_STOPPED)
        now = self._journal.access(task.heinzel).may
        if any(each not in now for each in access.may):
            msg = "The person took back what this Heinzel may use while it worked"
            raise HeinzelError(msg)

    def _turn_for(self, work: _Work) -> OutsideTurn:
        journal, session = self.journal, work.session
        work.task = task = journal.all()[work.task.key]  # what was said while it waited comes along
        access, job = self._journal.access(session), work.job()
        tools = work.tools = OutsideTools(
            self._crud,
            session,
            self._kernel,
            turn=interactive_turn_id(work.run_id),
            stranger=True,
            hears_all=False,
        )
        tools.told_in_private = bool(task.kinds)
        tools.crew = partial(crew_heard, self._crud, session)
        tools.cards = lambda: open_cards(self._crud.repository.control_read(session).events)
        tools.remember(Suggested(self._crud, session, task.cards), self._journal.standing(session).asks)
        tools.wanted = partial(note_wanted, self._crud, session, task.agent_name)
        words = [(line, journal.words(line)) for line in task.lines]
        asked, talk = words[0][1], list[dict[str, Any]]()
        for line, said in words[1:]:
            talk.append({"the_agent_said" if line.theirs else "you_answered": said.get("text", "")})
        heard = task.runs[-1].until if task.runs else 0
        new = [str(said.get("task") or said.get("text", "")) for line, said in words[heard:] if line.theirs]
        tools.came = quoted(task.agent_name, new)
        there = placed(self._kernel, session, task.cards)
        work.lost = there.lost
        decided = pressed(self._crud.repository.control_read(session).events, task.cards) | pressed_at(there.cards)
        who, now = _known_as(self._crud, session), datetime.now(UTC)
        return OutsideTurn(
            said_to(
                who,
                task.agent_name,
                asked,
                talk,
                now,
                pressed_words([yes for yes, _ in decided.values()]),
                [*not_made(there.cards).values(), *filter(None, [LOST if there.lost else None, on_no_card(task)])],
            ),
            tools,
            kinds_of(access),
            JOB,
            job.title,
            None,
            work.run_id,
            work.meters,
            places=places_of(access),
            may=lambda: self._journal.access(session),
        )

    def _begin_turn(self, work: _Work) -> None:
        """Write down that it begins, now that nobody else has this Heinzel.

        Raises:
            _HeldError: If a limit was reached while it waited.
            _AnewError: If something was said about the task meanwhile, or it was stopped.
        """
        session, repository = work.session, self._crud.repository
        if why := self._why_not(session, work.task.by, at_most=True):
            raise _HeldError(why)
        if not self.journal.begin(work.task.key, work.run_id, len(work.task.lines)):
            msg = "Something was said about it just now, or it was stopped"
            raise _AnewError(msg)
        work.begun.append(True)
        work.asked = frozenset(open_cards(repository.control_read(session).events))
        run, job = work.run(), work.job()
        with repository.control_writer(session) as writer:
            data: dict[str, JsonValue] = {
                "job_id": JOB,
                "title": job.title,
                "access": None,
                "meant_for": run.started_at.isoformat(),
                "started_at": run.started_at.isoformat(),
                "until": (run.started_at + timedelta(minutes=MINUTES) + BUSY + MARGIN).isoformat(),
                "owner": repository.principal_id,
                "origin": repository.authentication,
            }
            writer.append(STARTED, key=work.run_id, data=data)
        # The answer repeats the agent's words in the chat: whoever hears it there has heard a stranger.
        note_stranger(repository, session, interactive_turn_id(work.run_id), "agent")
        if work.task.kinds:  # it hears the answers before this one, and may say again what stands there
            note_heard(repository, session, interactive_turn_id(work.run_id))
        line = f"{job.title}, {run.started_at.astimezone():%H:%M}"
        self._crud.accept(session, MessageRequest(request_id=work.run_id, text=line))

    # What nobody did --------------------------------------------------------------------------------------------------

    def left(self) -> "NothingDue | dict[str, JsonValue]":
        """Pick up what waits and what was cut off; the background service asks every minute, and this waits for it."""
        journal, now = self.journal, datetime.now(UTC)
        known, folder = journal.all(), folder_of(self._kernel.settings.state_dir)
        for gone in [key for key, each in known.items() if each.unfinished and journal.stop_if_gone(each)]:
            del known[gone]  # else it would hold up the tasks of all the others
        for task in known.values():
            run = task.running
            if run is None or now - run.at < LEFT or (folder / f"{run.run_id}.json").exists():
                continue
            events = self._crud.repository.control_read(task.heinzel).events
            kinds = self._kinds(events, run.run_id, task.kinds)
            cards = left_by(self._kernel, task.heinzel, run.run_id)
            journal.end(task.key, run.run_id, "failed", "", why=CUT_OFF, kinds=kinds, cards=cards)
            work = _Work(task, run.run_id)
            ended = work.run().model_copy(update={"outcome": "failed", "reason": CUT_OFF})
            self._say_failure(task.heinzel, work.job(), ended)  # else it would hold up what the person writes
            TakenUp(self._chat, self._crud, self._chat.current).after_a_run(task.heinzel)
        waiting = [each for each in known.values() if each.waits]
        due = {each.heinzel for each in waiting if now - (each.changed or each.given.ts) >= LEFT}
        for thread in self.look(sorted(due)):
            thread.join(timedelta(minutes=MINUTES).total_seconds() + BUSY.total_seconds())
        if due or waiting or any(each.running is not None for each in known.values()):
            return {"began": len(due)}
        return NothingDue(result={"began": 0}, until=None, unless=journal.files())

    def after_the_start(self) -> threading.Thread:
        """Pick that up once after hz has started, for the background service may not run; this returns at once."""

        def look() -> None:
            time.sleep(LEFT.total_seconds())
            try:
                with self._kernel.resolve(CurrentUser).local("daemon"):
                    self.forget_before()
                    self.left()
            except Exception as exc:  # noqa: BLE001 - nobody hears a thread that breaks; the minute job looks again
                log_event(logger, "heinzel.task.unread", level=logging.WARNING, error=broke(exc))

        thread = threading.Thread(
            target=contextvars.copy_context().run, args=(look,), name="hz-tasks-left", daemon=True
        )
        thread.start()
        return thread

    def forget_before(self) -> None:
        """Take away the files of the runs that are over, for the background service, which else does it, may not run.

        Those whose process is gone are, and those this process had begun before an update replaced it in place: its
        number and the moment it was born stay the same then, so nobody else can tell.
        """
        for left in left_runs(self._kernel.settings.state_dir):
            if left.run_id.startswith(_RUN):
                left.path.unlink(missing_ok=True)
        this = (os.getpid(), born(os.getpid()))
        for path in folder_of(self._kernel.settings.state_dir).glob(f"{_RUN}*.json"):
            if path.stem in _mine:
                continue
            try:
                said = json.loads(private_read(path))
                over = (int(said["pid"]), str(said["born"])) == this
            except (HeinzelError, OSError, ValueError, KeyError, TypeError):
                continue  # `tidy` sees to it
            if over:
                path.unlink(missing_ok=True)


def _why_failed(said: SessionMessage, tools: OutsideTools) -> str:
    """Why a run that came to its end did not do its task; one word is an answer here, for the agent can ask back."""
    if said.ending is None and not tools.unread.nothing() and clean_text(tools.report).strip():
        return ""
    from heinzel.modules.heinzel._run_end import not_done  # noqa: PLC0415 - ends like a run

    return not_done(said, tools)


def share_used(crud: "SessionCrud", session: str, *, at_most: bool = False) -> bool:
    """Whether tasks from outside used up their half of the day: the rest is for the person's own jobs."""
    limit = limit_of(crud, session, at_most=at_most).usd
    if limit is None:
        return False
    ours = [each for each in crud.repository.control_read(session).events if _is_of_a_task(each)]
    return day_limit(ours, usual=limit * SHARE, at_most=at_most).until is not None


def _is_of_a_task(event: "SessionEvent") -> bool:
    return str(event.data.get("run_id") or event.key or "").startswith(_RUN)


def crew_heard(crud: "SessionCrud", session: str) -> str:
    """Who is there, for the Heinzel that does a task: no more than an outside agent may hear, and the jobs' ids."""
    journal = JobJournal(crud)
    others = Others(journal, "", hears_all=False)
    return json.dumps(
        [
            {
                "name": others.heard_name(each),
                "you": each.session == session,
                "role": role_outside(journal, each),
                "jobs": [
                    {
                        "job_id": one.job.job_id,
                        "title": title_for_others(one.job),
                        "when": for_others(one.job.when, when_in_words),
                    }
                    for one in others.told(each)
                ],
            }
            for each in others.living()
        ],
        ensure_ascii=False,
    )


def open_cards(events: "Iterable[Any]") -> list[str]:
    """The questions of this Heinzel that wait for the person, by their ids."""
    found = list(events)
    return [*facts_of(found).open, *own_asked(found)]


def pressed(events: "Iterable[SessionEvent]", cards: "Collection[str]") -> dict[str, tuple[bool, datetime]]:
    """What the person said to these cards and when, by the id of the question."""
    return {
        event.key: (event.data.get("yes") is True, event.ts)
        for event in events
        if event.kind == ANSWERED and event.key and event.key in cards and not event.data.get("withdrawn")
    }


def pressed_words(answers: "Sequence[bool]") -> str:
    """Their answers, as “said no to a change”; empty when there are none."""
    counted = [("no", answers.count(False)), ("yes", answers.count(True))]
    said = [f"{word} to {'a change' if many == 1 else f'{many} changes'}" for word, many in counted if many]
    return f"said {' and '.join(said)}" if said else ""


def _known_as(crud: Any, session: str) -> tuple[str, str]:  # noqa: ANN401 - a SessionCrud
    """Its name and what it is there for, without what was written after a read: the answer goes to somebody outside."""
    journal = JobJournal(crud)
    others = Others(journal, "", hears_all=False)
    if (living := others.one(session)) is None:
        return "", ""
    return others.heard_name(living), role_outside(journal, living)


def role_outside(journal: JobJournal, living: Any) -> str:  # noqa: ANN401 - a Living
    """What it is there for, if an outside agent may hear it."""
    if ("", "role") in withheld(journal.crud, living.session, living.events):
        return ""
    return journal.role(living.session, living.events)


__all__ = ["CUT_OFF", "JOB", "OutsideTasks", "open_cards", "pressed", "pressed_words", "quoted", "role_outside"]
