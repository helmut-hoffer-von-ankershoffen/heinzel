"""What a Heinzel is there for, its jobs, what it may use, the questions about it and its runs, as its journal has them.

Every fact is one short record in the Heinzel's control journal; long texts stand in an immutable body beside it. Words
and times change at once (ADR 0194). What it may use is the text of the one question a person said yes to: it is read
from there at every use, and its digest must be the one that person's press named. So no later record, and no hand on
the journal, can widen it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_day",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import json
import os
import secrets
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast, get_args

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_models import Access, HeinzelAsk, HeinzelJob, JobRun, MayFolder, NewHeinzel
from heinzel.modules.heinzel._job_records import (
    ANSWERED,
    ASKED,
    ENDED,
    JOB_ASKED,
    PAUSED,
    QUESTIONS,
    REMOVED,
    RESUMED,
    ROLE,
    SAVED,
    STARTED,
    TAKEN,
    Facts,
    facts_of,
    outcome_of,
)
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import show_unseen, without_unseen

if TYPE_CHECKING:
    from pydantic import JsonValue

MAX_JOBS: Final = 20
MAX_OPEN: Final = 20


def _about(asked: "Access | NewHeinzel | HeinzelJob") -> str:
    """The field of a question that holds what is asked."""
    return "access" if isinstance(asked, Access) else "job" if isinstance(asked, HeinzelJob) else "heinzel"


def digest_of(asked: "Access | NewHeinzel | HeinzelJob | JsonValue") -> str:
    """What a press on this question must name, over every field of what is asked, or over the text as it is stored.

    A question that was stored is checked by its own text: a field that a later hz adds isn't in it, so what somebody
    approved stays approved. That field's default must therefore mean what held before there was one.
    """
    fields = _stored(asked) if isinstance(asked, BaseModel) else asked
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _stored(asked: "Access | NewHeinzel | HeinzelJob") -> "dict[str, JsonValue]":
    """What is asked, as it is stored. A level nobody chose isn't in it, for an hz of before there were any reads it."""
    fields: dict[str, Any] = asked.model_dump(mode="json")
    for job in [fields] if isinstance(asked, HeinzelJob) else fields.get("jobs", []):
        if job.get("thinking") is None:
            job.pop("thinking", None)
    return fields


def placed(access: Access) -> Access:
    """What it may use with every folder as the real path it leads to, for that is what the person approves."""
    may = [
        each.model_copy(update={"folder": os.path.realpath(os.path.expanduser(each.folder))})  # noqa: PTH111 - `~/` only
        if isinstance(each, MayFolder)
        else each
        for each in access.may
    ]
    return Access.model_validate({"may": [each.model_dump() for each in may]})


def seen[M: BaseModel](model: M) -> M:
    """`model` as the person can see all of it, without characters nobody sees.

    A folder is never changed: with such a character in it, it is refused.

    Raises:
        HeinzelError: If a folder holds a character nobody sees, or a text holds nothing else.
    """
    access = model if isinstance(model, Access) else model.access if isinstance(model, NewHeinzel) else Access()
    for may in access.may:
        if isinstance(may, MayFolder) and (shown := _blanks_written_out(show_unseen(may.folder))) != may.folder:
            msg = f"This folder holds a character nobody sees, so it can't be approved: {shown}"
            raise HeinzelError(msg)
    try:
        return type(model).model_validate(without_unseen(model.model_dump(mode="json")))
    except ValidationError:
        msg = "A text holds only characters nobody sees; write it again"
        raise HeinzelError(msg) from None


def _blanks_written_out(text: str) -> str:
    """`text` with every blank that is not the one of the keyboard written out, for it looks the same."""
    return "".join(
        f"⟨U+{ord(each):04X}⟩" if each != " " and unicodedata.category(each) == "Zs" else each for each in text
    )


@dataclass(frozen=True, slots=True)
class StandingJob:
    """One job as it stands."""

    job: HeinzelJob
    paused: bool


@dataclass(frozen=True, slots=True)
class Standing:
    """What a Heinzel is there for, its jobs, what it may use and its open questions."""

    role: str
    jobs: list[StandingJob]
    access: Access
    asks: list[HeinzelAsk]
    retired: bool


class JobJournal:
    """Reads and writes these records. Who may do so is decided before (`_job_operations`, `_job_tools`)."""

    def __init__(self, crud: SessionCrud) -> None:
        """Keep the owner's session store."""
        self.crud = crud

    def _events(self, session: str) -> list[SessionEvent]:
        return self.crud.repository.control_read(session).events

    def _who(self) -> "dict[str, JsonValue]":
        repository = self.crud.repository
        return {"owner": repository.principal_id, "origin": repository.authentication}

    # What stands ------------------------------------------------------------------------------------------------------

    def _ask(self, session: str, event: SessionEvent) -> HeinzelAsk:
        stored = self.crud.read_body(session, event)
        try:
            ask = HeinzelAsk.model_validate(stored)
        except ValidationError:
            msg = "A saved question of this Heinzel can't be read; take back what it may use and ask again"
            raise HeinzelError(msg) from None
        fields = cast("dict[str, JsonValue]", stored)
        about = "access" if ask.access is not None else "job" if ask.job is not None else "heinzel"
        if (
            (ask.session_id, ask.ask_id) != (session, event.key)
            or not ask.digest == event.data.get("digest") == digest_of(fields.get(about))
            or event.data.get("about") != about
        ):
            msg = "A saved question of this Heinzel is not what was asked; take back what it may use and ask again"
            raise HeinzelError(msg)
        return ask

    def _job(self, session: str, event: SessionEvent) -> HeinzelJob:
        stored = self.crud.read_body(session, event)
        level = event.data.get("thinking")
        # A process that began before an update may hold a `HeinzelJob` without this field: then hz chooses.
        if isinstance(stored, dict) and level in get_args(Thinking) and "thinking" in HeinzelJob.model_fields:
            stored = {**stored, "thinking": level}
        try:
            return HeinzelJob.model_validate(stored)
        except ValidationError:
            msg = "A saved job of this Heinzel can't be read; remove it and make it again"
            raise HeinzelError(msg) from None

    def _access(self, session: str, facts: Facts) -> Access:
        if facts.access is None:
            return Access()
        return self._ask(session, facts.access).access or Access()

    def _role(self, session: str, facts: Facts) -> str:
        if facts.role is None:
            return ""
        role = self.crud.read_body(session, facts.role)
        return role if isinstance(role, str) else ""

    def standing(self, session: str) -> Standing:
        """Everything that stands now."""
        events = self._events(session)
        facts = facts_of(events)
        access = self._access(session, facts)
        return Standing(
            role=self._role(session, facts),
            jobs=[StandingJob(self._job(session, event), job in facts.paused) for job, event in facts.jobs.items()],
            access=access,
            asks=[
                ask.model_copy(update={"has": access, "was": self._was(session, facts, ask)})
                for ask in (self._ask(session, event) for event in facts.open.values())
            ],
            retired=is_retired(events),
        )

    def _was(self, session: str, facts: Facts, ask: HeinzelAsk) -> HeinzelJob | None:
        """The job a question would change, as it stands now."""
        saved = facts.jobs.get(ask.job.job_id) if ask.job is not None else None
        return self._job(session, saved) if saved is not None else None

    def access(self, session: str) -> Access:
        """All the Heinzel may use now, read afresh."""
        return self._access(session, facts_of(self._events(session)))

    def may_run(self, session: str, job_id: str) -> HeinzelJob:
        """The job, if it may run now, read afresh.

        Raises:
            HeinzelError: If the Heinzel is retired, or the job is paused or gone.
        """
        events = self._events(session)
        if is_retired(events):
            msg = "This Heinzel is retired; restore it, then start its jobs again"
            raise HeinzelError(msg)
        facts = facts_of(events)
        if job_id not in facts.jobs:
            msg = "This Heinzel has no such job"
            raise HeinzelError(msg)
        if job_id in facts.paused:
            msg = "This job is paused"
            raise HeinzelError(msg)
        return self._job(session, facts.jobs[job_id])

    @staticmethod
    def _not_retired(events: list[SessionEvent]) -> None:
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)

    # Words and times, which change at once ----------------------------------------------------------------------------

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

    def save(self, session: str, job: HeinzelJob) -> HeinzelJob:
        """Keep a new or a changed job; it counts at once. The job as it stands then.

        Raises:
            HeinzelError: If the Heinzel is retired or has too many jobs, or a text holds nothing to see.
        """
        job = seen(job)
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            facts = facts_of(events)
            before = self._job(session, facts.jobs[job.job_id]) if job.job_id in facts.jobs else None
            if before == job:
                return job
            if before is None and len(facts.jobs) >= MAX_JOBS:
                msg = f"A Heinzel can have {MAX_JOBS} jobs; remove one first"
                raise HeinzelError(msg)
            # The level stands beside the job: an hz of before there were any reads the job and chooses for itself.
            words = job.model_dump(mode="json", exclude={"thinking"})
            body = immutable_body(writer, "job", words, control=True)
            new_times = before is None or before.when != job.when
            data = {**body.model_dump(mode="json"), "job_id": job.job_id, "new_times": new_times, **self._who()}
            if (level := getattr(job, "thinking", None)) is not None:
                data["thinking"] = level
            writer.append(SAVED, data=data)
            return job

    def change(self, session: str, job_id: str, kind: str) -> None:
        """Pause, resume or remove a job; doing it twice changes nothing.

        Raises:
            HeinzelError: If there is no such job and it is not removed, or the Heinzel is retired.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            facts = facts_of(events)  # the records alone: a job whose text is damaged can still be removed
            if job_id not in facts.jobs:
                if kind == REMOVED:
                    return
                msg = "This Heinzel has no such job"
                raise HeinzelError(msg)
            if kind == RESUMED:
                self._not_retired(events)
            if (kind, job_id in facts.paused) in {(PAUSED, True), (RESUMED, False)}:
                return
            writer.append(kind, data={"job_id": job_id, **self._who()})

    # What it may use, which needs a yes -------------------------------------------------------------------------------

    def ask(
        self,
        session: str,
        asked: Access | NewHeinzel | HeinzelJob,
        *,
        by: str,
        why: str = "",
        after_reading: bool = False,
    ) -> HeinzelAsk:
        """Store one question. One about access, or about the same job, replaces the one before.

        The same question again is the same. `after_reading`: the Heinzel had private data before it, so its reason is
        left out: it could be a stranger's, and would stand beside hz's own words.

        Raises:
            HeinzelError: If the Heinzel is retired, nothing would change, or too many questions wait.
        """
        asked = seen(asked)
        if isinstance(asked, Access):
            asked = seen(placed(asked))  # what a link leads to is shown and approved, so it is looked at too
        elif isinstance(asked, NewHeinzel):
            asked = asked.model_copy(update={"access": seen(placed(asked.access))})
        about = _about(asked)
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            now = self.standing(session)
            if asked == now.access or asked in [each.job for each in now.jobs]:
                msg = "This is so already"
                raise HeinzelError(msg)
            if isinstance(asked, HeinzelJob) and asked.job_id not in {each.job.job_id for each in now.jobs}:
                msg = "This Heinzel has no such job"
                raise HeinzelError(msg)
            ask = HeinzelAsk.model_validate(
                {
                    "ask_id": f"ask-{secrets.token_hex(16)}",
                    "session_id": session,
                    "by": by,
                    "why": "" if after_reading else cast("str", without_unseen(why)).strip(),
                    "after_reading": after_reading,
                    about: asked,
                    "digest": digest_of(asked),
                    "asked_at": datetime.now(UTC),
                }
            )
            same = {"ask_id", "asked_at", "has", "was", "problem"}
            for open_ in now.asks:
                if open_.model_dump(exclude=same) == ask.model_dump(exclude=same):
                    return open_
            if len(now.asks) >= MAX_OPEN:
                msg = f"This Heinzel waits for {MAX_OPEN} answers already; answer some of them first"
                raise HeinzelError(msg)
            self._keep(writer, ask, about, asked)
            return ask.model_copy(update={"has": now.access, "was": self._was(session, facts_of(events), ask)})

    def _keep(
        self, writer: SessionWriter, ask: HeinzelAsk, about: str, asked: Access | NewHeinzel | HeinzelJob
    ) -> None:
        words = ask.model_dump(mode="json", exclude={"day"}) | {about: _stored(asked)}
        body = immutable_body(writer, "job-ask", words, control=True)
        data = {**body.model_dump(mode="json"), "about": about, "digest": ask.digest, **self._who()}
        if ask.job is not None:
            data["job_id"] = ask.job.job_id
        writer.append(ASKED if ask.job is None else JOB_ASKED, key=ask.ask_id, data=data)

    def open_ask(self, session: str, ask_id: str, digest: str) -> HeinzelAsk:
        """The question that waits under this id, exactly as the person saw it.

        Raises:
            HeinzelError: If it is not open any more, or the person saw another text.
        """
        ask = next((each for each in self.standing(session).asks if each.ask_id == ask_id), None)
        if ask is None:
            msg = "This question is not open any more; look at the Heinzel again"
            raise HeinzelError(msg)
        if ask.digest != digest:
            msg = "This is not the text you saw; look at the question again before you answer"
            raise HeinzelError(msg)
        return ask

    def answer(self, session: str, ask_id: str, digest: str, *, yes: bool) -> tuple[str, NewHeinzel] | None:
        """Keep a person's answer and do what it says; the Heinzel it made. The caller has checked who pressed.

        A new Heinzel is made, and a job changed, before the yes is written down: if hz ends in between, the question is
        still open. The next yes finds the same Heinzel and finishes it; a no retires what was begun.

        Raises:
            HeinzelError: If the question is not open or has another text.
        """
        events = self._events(session)
        self._not_retired(events)
        given = next((e for e in events if e.kind == ANSWERED and e.key == ask_id), None)
        if given is not None and given.data.get("yes") is yes and given.data.get("digest") == digest:
            asked = next(e for e in events if e.kind in QUESTIONS and e.key == ask_id)  # the press after a lost reply
            made, new = given.data.get("made"), self._ask(session, asked).heinzel
            return (made, new) if isinstance(made, str) and new is not None else None
        ask = self.open_ask(session, ask_id, digest)
        new = ask.heinzel
        made = self._make(ask_id, new) if yes and new is not None else None
        if new is not None and not yes:
            self._unmake(ask_id)
        if yes and ask.job is not None:
            self.save(session, ask.job)
        with self.crud.repository.control_writer(session) as writer:
            self.open_ask(session, ask_id, digest)
            data: dict[str, JsonValue] = {"yes": yes, "digest": digest, "made": made, **self._who()}
            writer.append(ANSWERED, key=ask_id, data=data)
        return (made, new) if made is not None and new is not None else None

    def _make(self, ask_id: str, new: NewHeinzel) -> str:
        """Make the Heinzel the person said yes to, or finish the one an earlier press began."""
        session = self.crud.new_chat(f"made-{ask_id}", new.name, new.appearance).session_id
        self.set_role(session, new.role)
        with self.crud.repository.control_writer(session) as writer:
            if new.access.may and not any(e.kind == ASKED for e in self._events(session)):
                ask = HeinzelAsk(
                    ask_id=ask_id,
                    session_id=session,
                    by="heinzel",
                    access=new.access,
                    digest=digest_of(new.access),
                    asked_at=datetime.now(UTC),
                )
                self._keep(writer, ask, "access", new.access)
                writer.append(ANSWERED, key=ask_id, data={"yes": True, "digest": ask.digest, **self._who()})
        for job in new.jobs:
            self.save(session, job)
        return session

    def _unmake(self, ask_id: str) -> None:
        """Retire the Heinzel that a yes began and never finished, for the person says no now."""
        find = getattr(self.crud.repository, "reserved", None)  # an older hz in memory doesn't look
        begun = find(f"made-{ask_id}") if find is not None else None
        if begun is None:
            return
        with contextlib.suppress(FileNotFoundError):  # only its name was reserved
            events = self._events(begun)
            if any(event.kind == "profile.updated" for event in events):
                self.crud.retire(begun, f"no-{ask_id}", origin=self.crud.repository.authentication)

    def take_access(self, session: str) -> None:
        """Take back all the Heinzel may use; its jobs go on without it."""
        with self.crud.repository.control_writer(session) as writer:
            if facts_of(self._events(session)).access is not None:
                writer.append(TAKEN, data=self._who())

    # Runs -------------------------------------------------------------------------------------------------------------

    def start_run(self, session: str, run: JobRun, longest: timedelta) -> HeinzelJob | None:
        """Record that a run begins, before anything of it happens; the job to run, or None when there is nothing to do.

        That is so when this run began before, or when its time came while the run before it still goes on: then it is
        recorded as skipped. `longest` says how long a run may take at most: one without an end after that was cut off.

        Raises:
            HeinzelError: If the job may not run now (`may_run`), or a press finds it running already.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            if any(e.kind == STARTED and e.key == run.run_id for e in events):
                return None
            job, busy = self.may_run(session, run.job_id), _goes_on(events, run.job_id)
            if busy and run.meant_for is None:
                msg = "This job is running already; wait for its report"
                raise HeinzelError(msg)
            access = facts_of(events).access
            writer.append(
                STARTED,
                key=run.run_id,
                data={
                    "job_id": run.job_id,
                    "title": job.title,
                    "access": access.data["digest"] if access is not None else None,
                    "meant_for": run.meant_for.isoformat() if run.meant_for is not None else None,
                    "started_at": run.started_at.isoformat(),
                    "until": (run.started_at + longest).isoformat(),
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
        saved = facts_of(events).jobs.get(run.job_id)
        return run, self._job(session, saved) if saved is not None else None

    def end_run(self, session: str, run: JobRun) -> None:
        """Keep how a run ended."""
        with self.crud.repository.control_writer(session) as writer:
            if any(e.kind == ENDED and e.key == run.run_id for e in self._events(session)):
                return
            _end(writer, run)

    def runs(self, session: str, job_id: str | None = None, limit: int = 1) -> list[JobRun]:
        """The latest runs, newest first."""
        events = self._events(session)
        started = [e for e in events if e.kind == STARTED and (job_id is None or e.data.get("job_id") == job_id)]
        ended = {e.key: e for e in events if e.kind == ENDED}
        return [self._run(session, event, ended.get(event.key)) for event in reversed(started[-limit:])]

    def latest(self, session: str, job_id: str) -> tuple[JobRun | None, JobRun | None]:
        """The newest run that is done, and the newest one that failed after it."""
        events = self._events(session)
        ended = {e.key: e for e in events if e.kind == ENDED}
        failed: JobRun | None = None
        for started in reversed([e for e in events if e.kind == STARTED and e.data.get("job_id") == job_id]):
            outcome = outcome_of(started, end := ended.get(started.key), datetime.now(UTC))
            if outcome == "done":
                return self._run(session, started, end), failed
            if outcome == "failed" and failed is None:
                failed = self._run(session, started, end)
        return None, failed

    def run(self, session: str, run_id: str) -> JobRun:
        """One run with its report.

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
    data = {
        **body.model_dump(mode="json"),
        "job_id": run.job_id,
        "outcome": "done" if run.outcome == "partly" else run.outcome,
        "cost_usd": run.cost_usd,
    }
    writer.append(ENDED, key=run.run_id, data=data)
