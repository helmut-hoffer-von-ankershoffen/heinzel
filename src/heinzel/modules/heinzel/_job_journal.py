"""A Heinzel's role, its jobs, the questions about them and their runs, as its journal has them (ADR 0194).

Every fact is one short record in the Heinzel's control journal; long texts stand in an immutable body beside it. An
approved job is the text of the one ask a person said yes to: it is read from there at every use, and its digest must
be the one that person's press named. So no later record, and no hand on the journal, can widen what was approved.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import json
import os
import secrets
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob, JobRun, MayCommands, Move, NewHeinzel, TakesOver
from heinzel.modules.heinzel._job_records import (
    ANSWERED,
    ASKED,
    ENDED,
    PAUSED,
    REMOVED,
    RESUMED,
    ROLE,
    STARTED,
    Facts,
    facts_of,
    outcome_of,
)
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import show_unseen, without_unseen

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import JsonValue

MAX_JOBS: Final = 20
MAX_OPEN: Final = 20
MAX_ROLE: Final = 600


def digest_of(asked: "HeinzelJob | NewHeinzel | Move | JsonValue") -> str:
    """What a press on this question must name, over every field of what is asked, or over the text as it is stored.

    A question that was stored is checked by its own text: a field that a later hz adds isn't in it, so a job somebody
    approved stays approved. That field's default must therefore mean what held before there was one.
    """
    fields = asked.model_dump(mode="json") if isinstance(asked, BaseModel) else asked
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _placed(job: HeinzelJob) -> HeinzelJob:
    """The job with every folder as the real path it leads to, for that is what the person approves."""
    may = [
        each.model_copy(update={"folder": os.path.realpath(os.path.expanduser(each.folder))})  # noqa: PTH111 - `~/` only
        if isinstance(each, MayCommands)
        else each
        for each in job.may
    ]
    return HeinzelJob.model_validate(job.model_copy(update={"may": may}).model_dump())


def _can_hold(asked: HeinzelJob | NewHeinzel | Move) -> None:
    """Refuse now what hz could not do later: a program with a folder, or data for a run that has no tool to read it.

    Raises:
        HeinzelError: If a job asks for it.
    """
    jobs = [asked] if isinstance(asked, HeinzelJob) else asked.jobs if isinstance(asked, NewHeinzel) else []
    if any({may.kind for may in job.may} >= {"commands", "read"} for job in jobs):
        msg = "A job either runs commands or reads your data; make two jobs of it"
        raise HeinzelError(msg)
    for command in (each for job in jobs for may in job.may if isinstance(may, MayCommands) for each in may.commands):
        if "/" in command.argv[0]:
            msg = f"Name the program without a folder, like python3 or sh, instead of {command.argv[0]}"
            raise HeinzelError(msg)
        if not command.argv[0].isascii():
            msg = f"The name of a program has only plain letters, for others can look the same: {command.argv[0]!a}"
            raise HeinzelError(msg)


def placed(asked: HeinzelJob | NewHeinzel | Move) -> HeinzelJob | NewHeinzel | Move:
    """What is asked, with every folder of its jobs as the real path."""
    if isinstance(asked, HeinzelJob):
        return _placed(asked)
    if isinstance(asked, NewHeinzel):
        return asked.model_copy(update={"jobs": [_placed(job) for job in asked.jobs]})
    return asked


def seen[M: BaseModel](model: M) -> M:
    """`model` as the person can see all of it, without characters nobody sees.

    A command's words and folder are never changed: with such a character in them they are refused.

    Raises:
        HeinzelError: If a command or a folder holds a character nobody sees, or a text holds nothing else.
    """
    jobs = [model] if isinstance(model, HeinzelJob) else model.jobs if isinstance(model, NewHeinzel) else []
    for may in (each for job in jobs for each in job.may if isinstance(each, MayCommands)):
        for word in (may.folder, *(word for command in may.commands for word in (*command.argv, *command.keep))):
            if (shown := _blanks_written_out(show_unseen(word))) != word:
                msg = f"This holds a character nobody sees, so it can't be approved: {shown}"
                raise HeinzelError(msg)
    try:
        return type(model).model_validate(without_unseen(model.model_dump(mode="json")))
    except ValidationError:
        msg = "A text of this job holds only characters nobody sees; write it again"
        raise HeinzelError(msg) from None


def _blanks_written_out(text: str) -> str:
    """`text` with every blank that is not the one of the keyboard written out, for it looks the same."""
    return "".join(
        f"⟨U+{ord(each):04X}⟩" if each != " " and unicodedata.category(each) == "Zs" else each for each in text
    )


@dataclass(frozen=True, slots=True)
class StandingJob:
    """One job as it stands: the approved text, or before the first yes only the question."""

    job_id: str
    approved: HeinzelJob | None
    ask: HeinzelAsk | None
    paused: bool

    @property
    def runs(self) -> bool:
        """Whether its times count."""
        return self.approved is not None and not self.paused


@dataclass(frozen=True, slots=True)
class Standing:
    """A Heinzel's role, its jobs and its open questions."""

    role: str
    jobs: list[StandingJob]
    asks: list[HeinzelAsk]
    retired: bool


class JobJournal:
    """Reads and writes these records. Who may do so is decided before (`_job_operations`)."""

    def __init__(self, crud: SessionCrud) -> None:
        """Keep the owner's session store."""
        self.crud = crud

    def _events(self, session: str) -> list[SessionEvent]:
        return self.crud.repository.control_read(session).events

    def _who(self) -> "dict[str, JsonValue]":
        repository = self.crud.repository
        return {"owner": repository.principal_id, "origin": repository.authentication}

    def _ask(self, session: str, event: SessionEvent) -> HeinzelAsk:
        stored = self.crud.read_body(session, event)
        try:
            ask = HeinzelAsk.model_validate(stored)
        except ValidationError:
            msg = "A saved question of this Heinzel can't be read; remove the job and ask again"
            raise HeinzelError(msg) from None
        fields = cast("dict[str, JsonValue]", stored)
        asked = fields.get("job") or fields.get("heinzel") or fields.get("move")
        named = ask.job.job_id if ask.job is not None else None
        if (
            (ask.session_id, ask.ask_id) != (session, event.key)
            or not ask.digest == event.data.get("digest") == digest_of(asked)
            or event.data.get("job_id") != named
        ):
            msg = "A saved question of this Heinzel is not what was asked; remove the job and ask again"
            raise HeinzelError(msg)
        return ask

    def standing(self, session: str) -> Standing:
        """Everything that stands now."""
        events = self._events(session)
        facts = facts_of(events)
        approved = {job: self._ask(session, event).job for job, event in facts.approved.items()}
        asks = [_beside(self._ask(session, event), approved) for event in facts.open.values()]
        of_job = {ask.job.job_id: ask for ask in asks if ask.job is not None}
        jobs = [
            StandingJob(job, approved.get(job), of_job.get(job), paused=job in facts.paused)
            for job in facts.order
            if job in approved or job in of_job
        ]
        return Standing(self._role(session, facts), jobs, asks, is_retired(events))

    def _role(self, session: str, facts: Facts) -> str:
        if facts.role is None:
            return ""
        role = self.crud.read_body(session, facts.role)
        return role if isinstance(role, str) else ""

    def approved(self, session: str, job_id: str) -> HeinzelJob:
        """The approved text of a job that may run now, read afresh.

        Raises:
            HeinzelError: If the Heinzel is retired, or the job is not approved, paused or removed.
        """
        events = self._events(session)
        if is_retired(events):
            msg = "This Heinzel is retired; restore it, then start its jobs again"
            raise HeinzelError(msg)
        facts = facts_of(events)
        event = facts.approved.get(job_id)
        job = self._ask(session, event).job if event is not None else None
        if job is None:
            msg = "Nobody has said yes to this job"
            raise HeinzelError(msg)
        if job_id in facts.paused:
            msg = "This job is paused"
            raise HeinzelError(msg)
        return job

    def set_role(self, session: str, role: str) -> None:
        """Keep what the Heinzel is there for; empty takes the role away.

        Raises:
            HeinzelError: If the Heinzel is retired.
        """
        text = cast("str", without_unseen(role)).strip()
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            if text == self._role(session, facts_of(events)):
                return
            body = immutable_body(writer, "job-role", text, control=True)
            writer.append(ROLE, data={**body.model_dump(mode="json"), **self._who()})

    @staticmethod
    def _not_retired(events: list[SessionEvent]) -> None:
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)

    def ask(
        self,
        session: str,
        asked: HeinzelJob | NewHeinzel | Move,
        *,
        by: str,
        why: str = "",
        takes_over: TakesOver | None = None,
    ) -> HeinzelAsk:
        """Store one question. It replaces an open one about the same job; the same question again is the same.

        Raises:
            HeinzelError: If the Heinzel is retired, nothing changed, or it has too many jobs or open questions.
        """
        asked = seen(placed(seen(asked)))  # what a link leads to is shown and approved, so it is looked at too
        job = asked if isinstance(asked, HeinzelJob) else None
        _can_hold(asked)
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            now = self.standing(session)
            ask = HeinzelAsk.model_validate(
                {
                    "ask_id": f"ask-{secrets.token_hex(16)}",
                    "session_id": session,
                    "by": by,
                    "why": cast("str", without_unseen(why)).strip(),
                    "job": job,
                    "heinzel": asked if isinstance(asked, NewHeinzel) else None,
                    "move": asked if isinstance(asked, Move) else None,
                    "takes_over": seen(takes_over) if takes_over is not None else None,
                    "digest": digest_of(asked),
                    "asked_at": datetime.now(UTC),
                }
            )
            same = {"ask_id", "asked_at", "approved"}
            for open_ in now.asks:
                if open_.model_dump(exclude=same) == ask.model_dump(exclude=same):
                    return open_
            if job is not None:
                self._room(now, job)
            elif len(now.asks) >= MAX_OPEN:
                msg = f"This Heinzel waits for {MAX_OPEN} answers already; answer some of them first"
                raise HeinzelError(msg)
            body = immutable_body(writer, "job-ask", ask.model_dump(mode="json"), control=True)
            data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "digest": ask.digest, **self._who()}
            if job is not None:
                data["job_id"] = job.job_id
            writer.append(ASKED, key=ask.ask_id, data=data)
            return _beside(ask, {each.job_id: each.approved for each in now.jobs})

    @staticmethod
    def _room(now: Standing, job: HeinzelJob) -> None:
        known = next((each for each in now.jobs if each.job_id == job.job_id), None)
        if known is not None and known.approved == job:
            msg = "This job is approved just like this already"
            raise HeinzelError(msg)
        if known is None and len(now.jobs) >= MAX_JOBS:
            msg = f"A Heinzel can have {MAX_JOBS} jobs; remove one first"
            raise HeinzelError(msg)

    def open_ask(self, session: str, ask_id: str, digest: str) -> HeinzelAsk:
        """The question that waits under this id, exactly as the person saw it.

        Raises:
            HeinzelError: If it is not open any more, or the person saw another text.
        """
        ask = next((each for each in self.standing(session).asks if each.ask_id == ask_id), None)
        if ask is None:
            msg = "This question is not open any more; look at the Heinzel's jobs again"
            raise HeinzelError(msg)
        if ask.digest != digest:
            msg = "This is not the text you saw; look at the question again before you answer"
            raise HeinzelError(msg)
        return ask

    def answer(self, session: str, ask_id: str, digest: str, *, yes: bool) -> None:
        """Keep a person's answer. The caller has checked that a person gave it.

        Raises:
            HeinzelError: If the question is not open, has another text, or can't be done yet.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            given = next((e.data for e in events if e.kind == ANSWERED and e.key == ask_id), None)
            if given is not None and given.get("yes") is yes and given.get("digest") == digest:
                return  # the same press once more, after a lost reply
            ask = self.open_ask(session, ask_id, digest)
            if yes and ask.job is None:  # the seam for another Heinzel and for a move: here their effect begins
                msg = "hz can't do this yet; you can say no, or leave the question open"
                raise HeinzelError(msg)
            writer.append(ANSWERED, key=ask_id, data={"yes": yes, "digest": digest, **self._who()})

    def change(self, session: str, job_id: str, kind: str) -> None:
        """Pause, resume or remove a job; doing it twice changes nothing.

        Raises:
            HeinzelError: If there is no such job, or it has no yes yet and is not removed.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            facts = facts_of(events)  # the records alone: a job whose text is damaged can still be removed
            if job_id not in facts.order:
                if kind == REMOVED:
                    return
                msg = "This Heinzel has no such job"
                raise HeinzelError(msg)
            if kind != REMOVED and job_id not in facts.approved:
                msg = "This job waits for your yes"
                raise HeinzelError(msg)
            if kind == RESUMED:
                self._not_retired(events)
            if (kind, job_id in facts.paused) in {(PAUSED, True), (RESUMED, False)}:
                return
            writer.append(kind, data={"job_id": job_id, **self._who()})

    def start_run(self, session: str, run: JobRun, longest: "Callable[[HeinzelJob], timedelta]") -> HeinzelJob | None:
        """Record that a run begins, before anything of it happens; the job to run, or None when there is nothing to do.

        That is so when this run began before, or when its time came while the run before it still goes on: then it is
        recorded as skipped. `longest` says how long the job may take at most: a run without an end after that was cut
        off.

        Raises:
            HeinzelError: If the job may not run now (`approved`), or a press finds it running already.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            if any(e.kind == STARTED and e.key == run.run_id for e in events):
                return None
            job, busy = self.approved(session, run.job_id), _goes_on(events, run.job_id)
            if busy and run.meant_for is None:
                msg = "This job is running already; wait for its report"
                raise HeinzelError(msg)
            writer.append(
                STARTED,
                key=run.run_id,
                data={
                    "job_id": run.job_id,
                    "title": job.title,
                    "digest": facts_of(events).approved[run.job_id].data["digest"],
                    "meant_for": run.meant_for.isoformat() if run.meant_for is not None else None,
                    "started_at": run.started_at.isoformat(),
                    "until": (run.started_at + longest(job)).isoformat(),
                    **self._who(),
                },
            )
            if not busy:
                return job
            skipped = {"outcome": "skipped", "reason": "The run before it was still going."}
            _end(writer, run.model_copy(update=skipped))
            return None

    def cut_off(self, session: str, run_id: str) -> tuple[JobRun, HeinzelJob | None]:
        """A run without an end, for whoever ends it now, and its job if the person still has it.

        Raises:
            HeinzelError: If there is no such run, or it has an end.
        """
        events = self._events(session)
        started = next((e for e in events if e.kind == STARTED and e.key == run_id), None)
        if started is None or any(e.kind == ENDED and e.key == run_id for e in events):
            msg = "This run has an end already"
            raise HeinzelError(msg)
        run = JobRun.model_validate(
            {
                "run_id": run_id,
                "outcome": "running",
                **{name: started.data[name] for name in ("job_id", "meant_for", "started_at")},
            }
        )
        asked = facts_of(events).approved.get(run.job_id)
        return run, self._ask(session, asked).job if asked is not None else None

    def end_run(self, session: str, run: JobRun) -> None:
        """Keep how a run ended, with every raw answer."""
        with self.crud.repository.control_writer(session) as writer:
            if any(e.kind == ENDED and e.key == run.run_id for e in self._events(session)):
                return
            _end(writer, run)

    def runs(self, session: str, job_id: str | None = None, limit: int = 1) -> list[JobRun]:
        """The latest runs, newest first, without the commands' answers."""
        events = self._events(session)
        started = [e for e in events if e.kind == STARTED and (job_id is None or e.data.get("job_id") == job_id)]
        ended = {e.key: e for e in events if e.kind == ENDED}
        return [
            self._run(session, event, ended.get(event.key)).model_copy(update={"answers": []})
            for event in reversed(started[-limit:])
        ]

    def run(self, session: str, run_id: str) -> JobRun:
        """One run with every raw answer.

        Raises:
            HeinzelError: If there is no such run.
        """
        events = [e for e in self._events(session) if e.key == run_id]
        started = next((e for e in events if e.kind == STARTED), None)
        if started is None:
            msg = "This Heinzel has no such run"
            raise HeinzelError(msg)
        return self._run(session, started, next((e for e in events if e.kind == ENDED), None))

    def _run(self, session: str, started: SessionEvent, ended: SessionEvent | None) -> JobRun:
        data = cast("dict[str, Any]", started.data)
        run = JobRun(
            run_id=started.key or "",
            job_id=data["job_id"],
            meant_for=data["meant_for"],
            started_at=data["started_at"],
            outcome="running",
        )
        if ended is None:
            if outcome_of(started, None, datetime.now(UTC)) == "running":
                return run
            return run.model_copy(
                update={"outcome": "failed", "reason": "It was cut off when hz stopped, so its result is not known."}
            )
        try:
            return JobRun.model_validate(self.crud.read_body(session, ended))
        except (FileNotFoundError, ValidationError):
            gone = "The report of this run is not kept any more."
            return run.model_copy(update={"outcome": ended.data.get("outcome", "failed"), "reason": gone})


def _goes_on(events: Iterable[SessionEvent], job_id: str) -> bool:
    """Whether a run of the job has begun and neither ended nor used up its longest time."""
    found, now = list(events), datetime.now(UTC)
    ended = {event.key for event in found if event.kind == ENDED}
    return any(
        event.kind == STARTED
        and event.data.get("job_id") == job_id
        and event.key not in ended
        and outcome_of(event, None, now) == "running"
        for event in found
    )


def _end(writer: SessionWriter, run: JobRun) -> None:
    body = immutable_body(writer, "job-run", run.model_dump(mode="json"), control=True)
    data = {**body.model_dump(mode="json"), "job_id": run.job_id, "outcome": run.outcome}
    writer.append(ENDED, key=run.run_id, data=data)


def _beside(ask: HeinzelAsk, approved: "Mapping[str, HeinzelJob | None]") -> HeinzelAsk:
    """The question with the job as it is approved now, so that a card can show what is new."""
    return ask.model_copy(update={"approved": approved.get(ask.job.job_id) if ask.job is not None else None})
