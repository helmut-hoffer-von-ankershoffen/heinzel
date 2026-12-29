"""What a Heinzel is there for, its jobs, what it may use, the questions about it and its runs, as its journal has them.

Every fact is one short record in the Heinzel's control journal; long texts stand in an immutable body beside it. Words
and times change at once (ADR 0194). What it may use is the text of the one question a person said yes to: it is read
from there at every use, and its digest must be the one that person's press named. So no later record, and no hand on
the journal, can widen it. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_folder",
    "heinzel.modules.heinzel._job_going",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_seen",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._change_models import MAX_WHY, THE_PERSON, Author
from heinzel.modules.heinzel._job_fields import (
    ChangedMeanwhileError,
    as_read,
    as_stored,
    beside,
    changed_in,
    different,
    still_as_seen,
    words_alone,
)
from heinzel.modules.heinzel._job_folder import (
    NOT_THEMSELF,
    UNPROVEN,
    as_kept,
    asked_how,
    digests,
    folder_asked,
    folder_of,
    refuse_own_words,
    servers_asked,
)
from heinzel.modules.heinzel._job_going import goes_on
from heinzel.modules.heinzel._job_models import Access, HeinzelAsk, HeinzelJob, JobRun, MayRead, NewHeinzel
from heinzel.modules.heinzel._job_place_models import MayTools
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
    THEMSELF,
    Facts,
    accesses,
    facts_of,
    outcome_of,
)
from heinzel.modules.heinzel._job_seen import placed, seen
from heinzel.modules.heinzel._job_setup import needs_a_yes
from heinzel.modules.heinzel._job_standing import Done, Standing, StandingJob
from heinzel.modules.heinzel._one_day import same_but_days
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._other_models import ChangedHeinzel, HeinzelRole, OtherHeinzel
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.services.session._guessed import BESIDES_AN_ASK, REACHES, guesses
from heinzel.spec._model import BaseModel
from heinzel.spec._place import from_outside
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from pydantic import JsonValue

MAX_JOBS: Final = 20
MAX_OPEN: Final = 20


type Asked = Access | NewHeinzel | HeinzelJob | HeinzelRole | OtherHeinzel
"""What one question can be about."""

_ABOUT: Final[dict[type[BaseModel], str]] = {
    Access: "access",
    NewHeinzel: "heinzel",
    HeinzelJob: "job",
    HeinzelRole: "role",
    OtherHeinzel: "other",
}
"""The field of a question that holds what is asked."""


def digest_of(asked: "Asked | JsonValue") -> str:
    """What a press on this question must name, over every field of what is asked, or over the text as it is stored.

    A question that was stored is checked by its own text: a field that a later hz adds isn't in it, so what somebody
    approved stays approved. That field's default must therefore mean what held before there was one.
    """
    fields = as_stored(asked) if isinstance(asked, BaseModel) else asked
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _asked(ask: HeinzelAsk) -> dict[str, Any]:
    """What makes two questions the same one: not when it was asked, nor how things stand beside it."""
    return ask.model_dump(exclude=BESIDES_AN_ASK)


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

    def marks(self, writer: SessionWriter, author: Author) -> "dict[str, JsonValue]":
        """Who changes something and what hz knows about it, for the record of the change (`_changes`)."""
        why = cast("str", without_unseen(author.why)).strip()[:MAX_WHY] if not author.after_reading else ""
        said: dict[str, JsonValue] = {
            "by": author.by if author.by != "person" else None,
            "why": immutable_body(writer, "change-why", why, control=True).model_dump(mode="json") if why else None,
            "asked": author.asked or None,
            "after_reading": author.after_reading or None,
            "outside": from_outside() or None,  # its runs aren't told where the person is (ADR 0251)
            "undoes": list(author.undoes) or None,
            "birth": author.birth or None,
            "born_in": dict(zip(("session", "ask"), author.born_in, strict=True)) if author.born_in else None,
            "said_to": dict(zip(("session", "turn"), author.said_to, strict=True)) if author.said_to else None,
        }
        return {**self._who(), **{name: value for name, value in said.items() if value is not None}}

    @staticmethod
    def words(writer: SessionWriter, job: HeinzelJob) -> "dict[str, JsonValue]":
        """The words of a job for the record of it; a level somebody chose stands beside them."""
        return {
            **immutable_body(writer, "job", words_alone(job), control=True).model_dump(mode="json"),
            **beside(job),
        }

    # What stands ------------------------------------------------------------------------------------------------------

    def _ask(self, session: str, event: SessionEvent) -> HeinzelAsk:
        stored = self.crud.read_body(session, event)
        try:
            ask = HeinzelAsk.model_validate(stored)
        except ValidationError:
            msg = "A saved question of this Heinzel can't be read; take back what it may use and ask again"
            raise HeinzelError(msg) from None
        fields = cast("dict[str, JsonValue]", stored)
        about = next(name for name in _ABOUT.values() if getattr(ask, name) is not None)
        if (
            (ask.session_id, ask.ask_id) != (session, event.key)
            or not ask.digest == event.data.get("digest") == digest_of(fields.get(about))
            or event.data.get("about") != about
        ):
            msg = "A saved question of this Heinzel is not what was asked; take back what it may use and ask again"
            raise HeinzelError(msg)
        return ask

    def _job(self, session: str, event: SessionEvent) -> HeinzelJob:
        try:
            return HeinzelJob.model_validate(as_read(HeinzelJob, self.crud.read_body(session, event), event.data))
        except ValidationError:
            msg = "A saved job of this Heinzel can't be read; remove it and make it again"
            raise HeinzelError(msg) from None

    def _access(self, session: str, facts: Facts) -> Access:
        if facts.access is None:
            return Access()
        ask = self._ask(session, facts.access)
        if folder_asked(ask) is not None and facts.access.data.get("folder") is not True:
            raise HeinzelError(UNPROVEN)
        return ask.access or Access()

    def _role(self, session: str, facts: Facts) -> str:
        if facts.role is None:
            return ""
        return role if isinstance(role := self.crud.read_body(session, facts.role), str) else ""

    def _jobs(self, session: str, facts: Facts) -> list[StandingJob]:
        return [
            StandingJob(self._job(session, event), job in facts.paused, event.seq, facts.until.get(job))
            for job, event in facts.jobs.items()
        ]

    def jobs(self, session: str, events: list[SessionEvent] | None = None) -> list[StandingJob]:
        """The jobs alone, without the questions beside them; `events`: the journal, if it was read already."""
        return self._jobs(session, facts_of(events or self._events(session)))

    def role(self, session: str, events: list[SessionEvent] | None = None) -> str:
        """What the Heinzel is there for; empty when nobody said. `events`: the journal, if it was read already."""
        return self._role(session, facts_of(events or self._events(session)))

    def standing(self, session: str) -> Standing:
        """Everything that stands now."""
        events = self._events(session)
        facts = facts_of(events)
        access, role = self._access(session, facts), self._role(session, facts)
        return Standing(
            role=role,
            jobs=self._jobs(session, facts),
            access=access,
            asks=[
                ask.model_copy(update=self._today(session, facts, ask, access, role))
                for ask in (self._ask(session, event) for event in facts.open.values())
            ],
            retired=is_retired(events),
        )

    def _today(self, session: str, facts: Facts, ask: HeinzelAsk, access: Access, role: str) -> dict[str, Any]:
        """What a question would change, as it stands now: fields to show beside it, never stored with it."""
        if ask.other is not None:
            return {"has": access, **Others(self, session).as_it_stands(ask)}
        said: dict[str, Any] = {"has": access, "was": None, "was_role": role if ask.role is not None else ""}
        if known := servers_asked(ask):  # one that comes in after the person looked makes it another card
            said["digest"] = digest_of([ask.digest, cast("JsonValue", known)])
        said["servers"] = known
        if ask.role is not None and role not in {ask.was_role, ask.role.words}:
            said["digest"] = digest_of([ask.digest, role])
        if ask.job is not None and (saved := facts.jobs.get(ask.job.job_id)) is not None:
            now = self._job(session, saved)
            # What the person changed since the question was asked stays: a yes covers only what it wanted different.
            wanted = different(ask.was or now, ask.job)
            said |= {"was": now, "job": now.model_copy(update=wanted)}
            # And where they changed that very thing, the card is another one: a press on the old one does not count.
            if set(wanted) & set(different(ask.was or now, now)) & set(different(ask.job, now)):
                said["digest"] = digest_of([ask.digest, now.model_dump(mode="json", include=set(wanted))])
        return said

    def access(self, session: str) -> Access:
        """All the Heinzel may use now, read afresh."""
        return self._access(session, facts_of(self._events(session)))

    def yes(self, session: str) -> str:
        """Which question the person said yes to for what the Heinzel may use now; empty when it may use nothing."""
        given = facts_of(self._events(session)).access
        return (given.key or "") if given is not None else ""

    def answered(self, session: str, ask_id: str) -> bool:
        """Whether the person has answered this question."""
        return any(event.kind == ANSWERED and event.key == ask_id for event in self._events(session))

    def yes_to_changes(self, session: str) -> dict[tuple[str, str], int]:
        """Where it may prepare changes now, as place and stamp, each with the record since which that holds."""

        def places(stood: SessionEvent | None) -> set[tuple[str, str]]:
            try:
                may = (self._ask(session, stood).access or Access()).may if stood is not None else []
            except HeinzelError:  # what can't be read may have been a no: nothing from before it stands
                return set()
            changing = {(each.place, each.stamp) for each in may if isinstance(each, MayTools) and each.changes}
            return changing | {("mail", "") for each in may if isinstance(each, MayRead) and each.answers}

        found, unbroken = dict[tuple[str, str], int](), None
        for number, stood in reversed(accesses(self._events(session))):
            unbroken = places(stood) if unbroken is None else unbroken & places(stood)
            if not unbroken:
                break
            found |= dict.fromkeys(unbroken, number)
        return found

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

    def set_role(self, session: str, role: str, author: Author = THE_PERSON, *, saw: str | None = None) -> str:
        """Keep what the Heinzel is there for, and return it; empty takes it away. `saw`: what this was written over.

        Raises:
            HeinzelError: If the Heinzel is retired.
            ChangedMeanwhileError: If somebody wrote other words in the meantime.
        """
        text = cast("str", without_unseen(role)).strip()
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            if text == (now := self._role(session, facts_of(events))):
                return text
            refuse_own_words(facts_of(events).access, author)
            if saw is not None and now != saw.strip():
                raise ChangedMeanwhileError(now, text)
            body = immutable_body(writer, "job-role", text, control=True)
            writer.append(ROLE, turn=author.turn, data={**body.model_dump(mode="json"), **self.marks(writer, author)})
        return text

    def save_over(self, session: str, job: HeinzelJob, saw: int, author: Author = THE_PERSON) -> HeinzelJob:
        """Keep what somebody changed in the job as they saw it, the record `saw`; the rest stays as it is by now.

        Raises:
            HeinzelError: If the job is gone, or somebody changed the same in the meantime.
        """
        record = next(
            (e for e in self._events(session) if (e.seq, e.kind, e.data.get("job_id")) == (saw, SAVED, job.job_id)),
            None,
        )
        if record is None:
            msg = "This is not the job you saw; look at it again before you change it"
            raise HeinzelError(msg)
        seen_then = self._job(session, record)
        return self.update(session, job.job_id, changed_in(seen_then, job), author, saw=seen_then)[1].job

    def save(self, session: str, job: HeinzelJob, author: Author = THE_PERSON) -> HeinzelJob:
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
            needs_a_yes(before, job, author, self.crud.repository.authentication)
            refuse_own_words(facts.access, author)
            if before is None and len(facts.jobs) >= MAX_JOBS:
                msg = f"A Heinzel can have {MAX_JOBS} jobs; remove one first"
                raise HeinzelError(msg)
            new_times = before is None or not same_but_days(before.when, job.when)
            data = {**self.words(writer, job), "job_id": job.job_id, "new_times": new_times}
            writer.append(SAVED, turn=author.turn, data={**data, **self.marks(writer, author)})
            return job

    def update(  # noqa: PLR0913 - which job, what of it, who and since when
        self,
        session: str,
        job_id: str,
        fields: dict[str, Any],
        author: Author,
        *,
        paused: bool | None = None,
        until: datetime | None = None,
        saw: HeinzelJob | None = None,
    ) -> tuple[StandingJob, StandingJob]:
        """Change only these fields of a job, and whether it is paused, in one record: how it stood, and stands now.

        What somebody else wrote a moment ago stays, and hz can't end between the words and the pause. `saw`: the job
        this was written over. `until`: when a job that pauses now starts again by itself.

        Raises:
            HeinzelError: If there is no such job, the Heinzel is retired, a text holds nothing to see, or somebody
                changed the same in the meantime.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            facts = facts_of(events)
            if job_id not in facts.jobs:
                msg = "This Heinzel has no such job"
                raise HeinzelError(msg)
            before = StandingJob(
                self._job(session, facts.jobs[job_id]), job_id in facts.paused, until=facts.until.get(job_id)
            )
            job = seen(HeinzelJob.model_validate(before.job.model_dump() | fields))
            needs_a_yes(before.job, job, author, self.crud.repository.authentication)
            if saw is not None:
                still_as_seen(before.job, saw, job)
            now = StandingJob(
                job, before.paused if paused is None else paused, until=before.until if paused is None else until
            )
            ends: dict[str, JsonValue] = {"until": now.until.isoformat()} if now.until is not None else {}
            other_pause = (now.paused, now.until) != (before.paused, before.until)
            marks: dict[str, JsonValue] = {"job_id": job_id, **self.marks(writer, author)} if now != before else {}
            if job != before.job:
                refuse_own_words(facts.access, author)
                data = {**self.words(writer, job), "new_times": not same_but_days(before.job.when, job.when), **marks}
                if other_pause:
                    data |= {"paused": now.paused, **ends}
                writer.append(SAVED, turn=author.turn, data=data)
            elif now != before:
                writer.append(PAUSED if now.paused else RESUMED, turn=author.turn, data=marks | ends)
        return before, now

    def change(self, session: str, job_id: str, kind: str, author: Author = THE_PERSON) -> None:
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
            writer.append(kind, turn=author.turn, data={"job_id": job_id, **self.marks(writer, author)})

    # What it may use, which needs a yes -------------------------------------------------------------------------------

    def ask(  # noqa: PLR0913 - what is asked, by whom, and what it was written over
        self,
        session: str,
        asked: Asked,
        *,
        by: str,
        why: str = "",
        after_reading: bool = False,
        was: HeinzelJob | None = None,
        instead: str = "",
        private: bool = True,
    ) -> HeinzelAsk:
        """Store one question. One about access, the role, the same job or the same other Heinzel replaces the last.

        The same question again is the same. `after_reading`: the Heinzel had private data before it, so its reason is
        left out: it could be a stranger's, and would stand beside hz's own words. `was`: the job of another
        Heinzel that a change of it was written over. `instead`: the question about a new Heinzel it puts right.
        `private`: False only where it is sure that no data of the person's was read or heard before.

        Raises:
            HeinzelError: If the Heinzel is retired, nothing would change, or too many questions wait.
        """
        asked = seen(asked)
        if isinstance(asked, Access):
            asked = seen(placed(asked))  # what a link leads to is shown and approved, so it is looked at too
        elif isinstance(asked, NewHeinzel):
            asked = asked.model_copy(update={"access": seen(placed(asked.access))})
        about = _ABOUT[type(asked)]
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            self._not_retired(events)
            now = self.standing(session)
            if asked in [now.access, *(each.job for each in now.jobs)] or (
                isinstance(asked, HeinzelRole) and asked.words == now.role
            ):
                msg = "This is so already"
                raise HeinzelError(msg)
            if isinstance(asked, HeinzelJob):
                was = next((each.job for each in now.jobs if each.job.job_id == asked.job_id), None)
                if was is None:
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
                    "was": was,
                    "was_role": now.role if isinstance(asked, HeinzelRole) else "",
                    **guesses(HeinzelAsk, REACHES),
                }
            )
            for open_ in now.asks:
                if _asked(open_) == _asked(ask):
                    return open_
            if sum(open_.ask_id != instead for open_ in now.asks) >= MAX_OPEN:
                msg = f"This Heinzel waits for {MAX_OPEN} answers already; answer some of them first"
                raise HeinzelError(msg)
            self._keep(writer, ask, about, instead, private=private)
            return ask.model_copy(update=self._today(session, facts_of(events), ask, now.access, now.role))

    def _keep(
        self, writer: SessionWriter, ask: HeinzelAsk, about: str, instead: str = "", *, private: bool = True
    ) -> None:
        body = immutable_body(writer, "job-ask", as_stored(ask), control=True)
        data = {**body.model_dump(mode="json"), "about": about, "digest": ask.digest, "by": ask.by, **self._who()}
        if ask.job is not None:
            data["job_id"] = ask.job.job_id
        elif ask.other is not None:
            data |= ask.other.in_the_record()
        data |= {"instead": instead} if instead else {}
        data["private"] = private
        if folder_asked(ask) is not None:
            data["folder"] = True
        writer.append(ASKED if about in {"access", "heinzel"} else JOB_ASKED, key=ask.ask_id, data=data)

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

    def answer(self, session: str, ask_id: str, digest: str, *, yes: bool, person: str = "") -> Done:
        """Keep a person's answer and do what it says. The caller has checked who pressed.

        `person`: how the person themself was asked beside the press; no yes to a folder counts without (ADR 0199).

        A new Heinzel is made, and a job or the role changed, before the yes is written down: if hz ends in between, the
        question is still open. The next yes finds the same Heinzel and finishes it; a no retires what was begun.

        Raises:
            HeinzelError: If the question is not open or has another text, or a yes to a folder lacks the person.
        """
        events = self._events(session)
        self._not_retired(events)
        given = next((e for e in events if e.kind == ANSWERED and e.key == ask_id), None)
        if given is not None and given.data.get("yes") is yes and digest in digests(given):
            asked = next(e for e in events if e.kind in QUESTIONS and e.key == ask_id)  # the press after a lost reply
            made, other = given.data.get("made"), given.data.get("changed")
            return Done(
                made if isinstance(made, str) else None,
                self._ask(session, asked).heinzel,
                ChangedHeinzel.model_validate(other) if other is not None else None,
            )
        ask = self.open_ask(session, ask_id, digest)
        if yes and person not in THEMSELF and folder_asked(ask) is not None:
            raise HeinzelError(NOT_THEMSELF)
        new, how = ask.heinzel, asked_how(person, ask.servers if yes else None)
        read = ask.after_reading
        made = self.make(ask_id, new, after_reading=read, asked_in=session, how=how) if yes and new else None
        if new is not None and not yes:
            self._unmake(ask_id)
        author = Author(ask.by, ask.why, asked=True, after_reading=ask.after_reading)
        if yes and ask.job is not None and ask.was is not None:
            self.update(session, ask.job.job_id, changed_in(ask.was, ask.job), author, saw=ask.was)
        if yes and ask.role is not None:
            self.set_role(session, ask.role.words, author, saw=ask.was_role)
        changed = Others(self, session).carry_out(ask) if yes and ask.other is not None else None
        done = yes and (ask.job is not None or ask.role is not None or changed is not None)
        with self.crud.repository.control_writer(session) as writer:
            if not done:
                self.open_ask(session, ask_id, digest)
            elif ask_id not in facts_of(self._events(session)).open:
                return Done(changed=changed)  # the same press twice at once: the other one has written it down
            data: dict[str, JsonValue] = {"yes": yes, "made": made, **as_kept(events, ask), **how, **self._who()}
            if changed is not None:
                data["changed"] = changed.model_dump(mode="json")
            writer.append(ANSWERED, key=ask_id, data=data)
        return Done(made, new, changed)

    def make(
        self,
        ask_id: str,
        new: NewHeinzel,
        *,
        after_reading: bool,
        asked_in: str = "",
        how: "dict[str, JsonValue] | None" = None,
    ) -> str:
        """Make the Heinzel the person said yes to or asked for, or finish the one that was begun under this id.

        Raises:
            HeinzelError: If it brings a folder and the person themself was not asked (`how`).
        """
        if folder_of(new.access) is not None and not how:
            raise HeinzelError(NOT_THEMSELF)
        born = Author(birth=True, after_reading=after_reading, born_in=(asked_in, ask_id) if asked_in else None)
        session = self.crud.new_chat(f"made-{ask_id}", new.name, new.appearance).session_id
        self.set_role(session, new.role, born)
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
                self._keep(writer, ask, "access")
                said: dict[str, JsonValue] = {"yes": True, "digest": ask.digest, "birth": True}
                writer.append(ANSWERED, key=ask_id, data={**said, **(how or {}), **self._who()})
        for job in new.jobs:
            self.save(session, job, born)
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

    def start_run(
        self, session: str, run: JobRun, longest: timedelta, still: Callable[[list[SessionEvent]], None] | None = None
    ) -> HeinzelJob | None:
        """Record that a run begins, before anything of it happens; the job to run, or None when there is nothing to do.

        That is so when this run began before, or when its time came while the run before it still goes on: then it is
        recorded as skipped. `longest` says how long a run may take at most: one without an end after that was cut off.
        `still` is asked under the lock and raises when it may not begin.

        Raises:
            HeinzelError: If the job may not run now (`may_run`), or a press finds it running already.
        """
        with self.crud.repository.control_writer(session) as writer:
            events = self._events(session)
            if any(e.kind == STARTED and e.key == run.run_id for e in events):
                return None
            job, busy = self.may_run(session, run.job_id), goes_on(events, run.job_id)
            if still is not None:
                still(events)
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
        return run, self._saved_job(session, events, run.job_id)

    def _saved_job(self, session: str, events: list[SessionEvent], job_id: str) -> HeinzelJob | None:
        """The job if the person still has it."""
        return self._job(session, saved) if (saved := facts_of(events).jobs.get(job_id)) is not None else None

    def end_run(self, session: str, run: JobRun) -> None:
        """Keep how a run ended."""
        with self.crud.repository.control_writer(session) as writer:
            if any(e.kind == ENDED and e.key == run.run_id for e in self._events(session)):
                return
            _end(writer, run)

    def runs(
        self, session: str, job_id: str | None = None, limit: int = 1, *, events: list[SessionEvent] | None = None
    ) -> list[JobRun]:
        """The latest runs, newest first; `events`: the journal, if it was read already."""
        events = events or self._events(session)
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
        if (started := next((e for e in events if e.kind == STARTED), None)) is None:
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
            kept = JobRun.model_validate(self.crud.read_body(session, ended))
            return kept.model_copy(update={"outcome": "partly"}) if ended.data.get("partly") else kept
        except (FileNotFoundError, ValidationError):
            gone = "The report of this run is not kept any more."
            return run.model_copy(update={"outcome": ended.data.get("outcome", "failed"), "reason": gone})


def _end(writer: SessionWriter, run: JobRun) -> None:
    """Keep the end; `partly` is a word 0.9.99rc74 does not know, so for it the run is done and its report readable."""
    partly = run.outcome == "partly"
    kept = run.model_copy(update={"outcome": "done"}) if partly else run
    body = immutable_body(writer, "job-run", kept.model_dump(mode="json"), control=True)
    data = {
        **body.model_dump(mode="json"),
        "job_id": run.job_id,
        "outcome": kept.outcome,
        "read": cast("JsonValue", run.read),
        **({"partly": True} if partly else {}),
        "cost_usd": run.cost_usd,
    }
    writer.append(ENDED, key=run.run_id, data=data)


__all__ = [
    "MAX_JOBS",
    "MAX_OPEN",
    "Author",
    "Done",
    "JobJournal",
    "Standing",
    "StandingJob",
    "digest_of",
    "placed",
    "seen",
]
