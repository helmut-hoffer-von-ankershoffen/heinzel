"""The other Heinzels of the person, and a change of one of them, said to this one (ADR 0198).

“Anton should only come every two hours” means Anton, whoever hears it. In Anton's own chat it counts at once; said
anywhere else it is a card with how it is and how it would be, and one press changes Anton. The card always shows how
Anton stands now: its digest names his records, so a press after another change is refused and shows the new text.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._with_sound",
]

import contextlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel import _new_self
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld, without_words
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_fields import changed_in
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob, digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_records import RESTORED
from heinzel.modules.heinzel._job_setup import with_setup
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._older_in_memory import jobs_of, profile_of
from heinzel.modules.heinzel._other_models import ChangedHeinzel, NewState, OtherHeinzel
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._said_changes import paused_for_the_model
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from heinzel.modules.heinzel._task_times import freed
from heinzel.modules.heinzel._with_sound import refuse_unheard

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_model import JobModel

_TOO_LONG: Final = "too long to stand here: its words can be changed in its own chat"
_PAUSED: Final[dict[NewState | None, bool]] = {"pause": True, "resume": False}


@dataclass(frozen=True, slots=True)
class Living:
    """One Heinzel that is not retired."""

    session: str
    profile: PersonalProfile
    jobs: list[StandingJob]
    events: list[SessionEvent]
    """Its journal, read once: each turn hears of all the others, and one more read opens every folder again."""

    @property
    def name(self) -> str:
        """What the person calls it."""
        return self.profile.name


def _is_so(jobs: Iterable[StandingJob], state: NewState | None, until: datetime | None) -> bool:
    """Whether they all are on, or paused as long, as that would make them."""
    return all(each.paused is _PAUSED.get(state) and each.until == until for each in jobs)


def _same(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


def _named(names: Iterable[str]) -> str:
    return ", ".join(f"“{name}”" for name in names) or "nobody"


class Others:
    """Every living Heinzel but the one that is spoken to."""

    def __init__(self, journal: JobJournal, session: str, *, hears_all: bool = True) -> None:
        """`session`: the Heinzel the person speaks to; `hears_all`: its chat may hear what repeats private data."""
        self._journal, self._crud, self._session = journal, journal.crud, session
        self._hears_all = hears_all
        self._hidden = dict[str, tuple[list[SessionEvent], frozenset[tuple[str, str]]]]()

    def hidden(self, one: Living) -> frozenset[tuple[str, str]]:
        """What of it was written after a read. A list of all asks this many times for each: the same records, once."""
        kept = self._hidden.get(one.session)
        if kept is None or kept[0] is not one.events:
            kept = self._hidden[one.session] = one.events, withheld(self._crud, one.session, one.events)
        return kept[1]

    def one(self, session: str) -> Living | None:
        """A Heinzel as it stands; None when it is retired, not finished, or its records can't be read."""
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            events = self._crud.repository.control_read(session).events
            if not is_retired(events):
                jobs = jobs_of(self._journal, session, events)
                return Living(session, profile_of(self._crud, session, events), jobs, events)
        return None

    def living(self) -> list[Living]:
        """All of them; one whose records are damaged says so on its own page."""
        heads = [each for each in self._crud.repository.heads() if not each.problem and each.session != self._session]
        return [found for head in heads if (found := self.one(head.session)) is not None]

    def _everybody(self) -> list[Living]:
        own = self.one(self._session)
        return [*self.living(), *([own] if own is not None else [])]

    def as_heard(self, words: int = 0) -> list[dict[str, Any]]:
        """Their names, jobs and times, without what was written after a read: this chat may not hear that.

        `words`: how many bytes of their tasks beside it. A task is there whole or not at all, for whoever changes it
        writes all of it anew.
        """
        said = list[dict[str, Any]]()
        for each in self.living():
            jobs = list[dict[str, str]]()
            for job in self.told(each):
                entry = {"title": job.job.title, "runs": _when(job)}
                if words:
                    size = len(job.job.task.encode())
                    entry["task"] = job.job.task if size <= words else _TOO_LONG
                    words = max(words - size, 1)
                jobs.append(entry)
            said.append({"name": self.heard_name(each), **({"jobs": jobs} if jobs else {})})
        return said

    def heard_name(self, one: Living) -> str:
        """Its name, for the model of this chat: one that came from a read may be a stranger's words like any other."""
        hidden = not self._hears_all and ("", "name") in self.hidden(one)
        return LEFT_OUT if hidden else one.name

    # Whom, and which job ----------------------------------------------------------------------------------------------

    def named(self, name: str, job: str) -> Living:
        """The one the person means.

        Raises:
            HeinzelError: If nobody or more than one is called so; the text tells the model to ask back.
        """
        living = self.living()
        found = [each for each in living if _same(each.name, name)]
        if not found and (own := self.one(self._session)) is not None and _same(own.name, name):
            msg = "That is you yourself: leave the name out"
            raise HeinzelError(msg)
        if not found:
            names = _named(self.heard_name(each) for each in living)
            msg = f"Nobody is called “{name}”. There are: {names}. Ask your person in one short sentence whom they mean"
            raise HeinzelError(msg)
        if len(found) > 1 and job:
            found = [
                each for each in found if any(own.job.job_id == job or _same(own.job.title, job) for own in each.jobs)
            ]
        if len(found) != 1:
            titles = _named(own.job.title for each in living if _same(each.name, name) for own in self.told(each))
            msg = (
                f"More than one is called “{name}”; their jobs are {titles}. Ask your person in one short sentence "
                "which one they mean, then name that job in `job`"
            )
            raise HeinzelError(msg)
        return found[0]

    def told(self, one: Living, jobs: list[StandingJob] | None = None) -> list[StandingJob]:
        """`jobs` of `one`, or all of its, for the model of this chat: without what was written after a read."""
        hidden = self.hidden(one)
        return [without_words(each, hidden) for each in (one.jobs if jobs is None else jobs)]

    def which(self, one: Living, job: str, *, whole: bool) -> list[StandingJob]:
        """The jobs of `one` that are meant: the named one, its only one, or all of them if `whole` allows.

        Raises:
            HeinzelError: If there is none, or hz can't tell which.
        """
        found = [each for each in one.jobs if job and (each.job.job_id == job or _same(each.job.title, job))]
        if found or not one.jobs:
            if not found:
                msg = f"{one.name} has no job yet, so there is nothing to change; say so"
                raise HeinzelError(msg)
            return found[:1]
        if not job and (whole or len(one.jobs) == 1):
            return one.jobs
        titles = _named(each.job.title for each in self.told(one))
        msg = f"{one.name} has these jobs: {titles}. Name one in `job`, or ask your person in one sentence which one"
        raise HeinzelError(msg)

    # The card ---------------------------------------------------------------------------------------------------------

    def propose(  # noqa: PLR0913 - who, which job, and the three things that may be different
        self,
        name: str,
        job: str,
        fields: dict[str, Any],
        times: Callable[[JobWhen], JobWhen] | None,
        state: NewState | None,
        *,
        after_reading: bool,
        until: datetime | None = None,
        itself: bool = False,
    ) -> HeinzelAsk:
        """Put a change of another Heinzel on a card in this chat.

        `times`: its new times, from those before; `until`: when a pause ends by itself;
        `itself`: it is about the one that is spoken to, whose own words can't start a job once a stranger's are there.

        Words and times on a card about the same job that waits already are the start: "every two hours" and then "never
        at night" make one card with both. A wish about another job of it is a card of its own.

        Raises:
            HeinzelError: If hz can't tell whom or which job, or nothing would be different.
        """
        one = self.one(self._session) if itself else self.named(name, job)
        if one is None:
            msg = "Your own records can't be read; your page in the app says what is damaged"
            raise HeinzelError(msg)
        if state == "retire":
            if fields or times is not None:
                msg = "Retiring is all there is then: leave out the rest"
                raise HeinzelError(msg)
            other = OtherHeinzel(session_id=one.session, name=one.name, state="retire")
            return self._journal.ask(self._session, other, by="heinzel", after_reading=after_reading)
        asked = [
            (ask, ask.other.job_id, ask.other.job)
            for ask in self._journal.standing(self._session).asks
            if ask.other is not None and ask.other.session_id == one.session and ask.other.job_id is not None
        ]
        about = {job_id for _, job_id, _ in asked}
        waiting = {job_id: (ask, words) for ask, job_id, words in asked if words is not None}
        # New words or times without a name are about the one job a card is about; “pause Anton” is about all of him.
        told = bool(fields) or times is not None
        meant = self.which(one, job or (next(iter(about)) if told and len(about) == 1 else ""), whole=not told)
        was = meant[0].job if len(meant) == 1 else None
        after = None
        if was is not None:
            begun = was
            if told and was.job_id in waiting:
                # The words on the card come along, and so do whose they may be and a pause that stands beside them.
                waits, begun = waiting[was.job_id]
                after_reading = after_reading or waits.after_reading
                if state is None and waits.other is not None:
                    state, until = waits.other.state, waits.other.until
            if times is not None:
                fields = fields | {"when": times(begun.when).model_dump()}
            fields = freed(begun, with_setup(begun, fields))
            refuse_unheard(begun, fields)
            after = HeinzelJob.model_validate(begun.model_dump() | fields)
            after = after if fields and after != was else None
        if state is not None and _is_so(meant, state, until):
            state = until = None
        if after is None and state is None:
            stands = "; ".join(f"“{each.job.title}”, {_when(each)}" for each in self.told(one, meant))
            msg = f"It is so already: {stands}. Say so"
            raise HeinzelError(msg)
        other = OtherHeinzel(
            session_id=one.session,
            name=one.name,
            job=after,
            job_id=was.job_id if was is not None else None,
            several=was is not None and len(one.jobs) > 1,
            state=state,
            until=until,
        )
        return self._journal.ask(self._session, other, by="heinzel", after_reading=after_reading, was=was)

    def _touched(self, other: OtherHeinzel) -> tuple[Living, list[StandingJob]] | None:
        """Whom it is about and which jobs of it, as they stand; None when there is nothing left of it."""
        one = self.one(other.session_id)
        if one is None:
            return None
        jobs = [each for each in one.jobs if other.job_id in {None, each.job.job_id}]
        return (one, jobs) if jobs or other.state == "retire" else None

    def _called(self, other: OtherHeinzel) -> str:
        """What the person calls it today; the name on the question when its records can't be read."""
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            return profile_of(self._crud, other.session_id).name
        return other.name

    def _deleted(self, other: OtherHeinzel | None) -> bool:
        with contextlib.suppress(HeinzelError, OSError):
            return other is not None and self._crud.repository.deletion_state(other.session_id) != "live"
        return False

    def _look_of(self, session: str) -> HeinzelAppearance | None:
        """How one looks that may be retired: the card would else show the face of the one that asks."""
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            return profile_of(self._crud, session).appearance
        return None

    def _for_this_ai(self, session: str, chosen: "JobModel | None") -> None:
        """Refuse a choice that was made for another AI; an older hz in memory can't tell.

        Raises:
            HeinzelError: If the Heinzel has another AI than the one it was chosen for.
        """
        if (fits := getattr(self._crud, "for_this_ai", None)) is not None:
            fits(session, chosen)

    def as_it_stands(self, ask: HeinzelAsk) -> dict[str, Any]:
        """What the card shows beside the question: the other Heinzel today, and the change as it would be made now."""
        other = ask.other
        if other is not None and (other.itself is not None or other.job_is == "new"):
            one = self.one(other.session_id)
            if one is not None:
                wants = other.itself is not None and other.itself.name is not None
                names = [each.name for each in self._everybody() if each.session != one.session] if wants else []
                return _new_self.stands(self._journal, ask, other, one, names)
        found = self._touched(other) if other is not None else None
        if other is None or found is None:
            named = other.model_copy(update={"name": self._called(other)}) if other is not None else None
            called = named.name if named is not None else "It"
            gone = (
                f"{called} was deleted" if self._deleted(other) else f"{called} is retired or has no such job any more"
            )
            return {
                "other": named,
                "look": self._look_of(other.session_id) if other is not None else None,
                "problem": f"{gone}, so nothing would change.",
                "digest": digest_of([ask.digest, None]),
            }
        one, jobs = found
        # It may be called something else by now, and somebody else may have its old name.
        several = other.job_id is not None and len(one.jobs) > 1
        other = other.model_copy(update={"name": one.name, "several": several})
        records: list[JsonValue] = [[each.job.job_id, each.saved, each.paused, str(each.until or "")] for each in jobs]
        said: dict[str, Any] = {
            "other": other,
            "look": one.profile.appearance,
            "touches": [each.job for each in jobs],
            "digest": digest_of([ask.digest, one.name, *records]),
        }
        if other.job is not None:
            now = jobs[0].job
            wanted = changed_in(ask.was or now, other.job)
            try:
                wanted = self._keeping_the_model(one.session, now, wanted)
                self._for_this_ai(one.session, wanted.get("runs_on"))
            except HeinzelError as exc:
                said["problem"] = f"{str(exc).removesuffix('.')}. So nothing would change."
            said |= {"was": now, "other": other.model_copy(update={"job": now.model_copy(update=wanted)})}
            if (on := wanted.get("runs_on")) is not None:
                # The model may be another one by now with no record changed: a yes covers only the one that was seen.
                said["digest"] = digest_of([said["digest"], on.model_dump(mode="json")])
        words = other.job is not None and said["other"].job != said["was"]
        so = other.state is None or _is_so(jobs, other.state, other.until)
        if "problem" in said:
            return said
        if other.until is not None and other.until <= datetime.now(UTC):
            said["problem"] = f"{one.name} would be on again by now, so nothing would change."
        elif not words and other.state != "retire" and other.job_is is None and so:
            said["problem"] = f"{one.name} is like this already, so nothing would change."
        return said

    def _keeping_the_model(self, session: str, now: HeinzelJob, wanted: dict[str, Any]) -> dict[str, Any]:
        """What a card wants, where an effort alone goes with the model the job has got since it was asked (ADR 0227).

        Raises:
            HeinzelError: If that model doesn't take the effort, or hz can't tell now which model it is.
        """
        new, has = wanted.get("runs_on"), now.runs_on
        if new is None or new.model is not None or (now.thinking is None and (has is None or has.model is None)):
            return wanted
        if (with_effort := getattr(self._crud, "with_effort", None)) is None:  # an older hz in memory
            msg = "hz can't tell now which model this job runs on"
            raise HeinzelError(msg)
        return wanted | {"runs_on": with_effort(session, now, new.effort)}

    def carry_out(self, ask: HeinzelAsk) -> ChangedHeinzel:
        """Do what the card says, for the person has pressed yes on it.

        Raises:
            HeinzelError: If the other Heinzel is gone, or somebody changed the same in the last moment.
        """
        other = ask.other
        if other is None or ask.problem is not None:
            msg = ask.problem or "This question changes nobody"
            raise HeinzelError(msg.removesuffix("."))
        if other.state == "retire":
            # hz may have ended before the yes was written down, and the person brought it back: then it goes again.
            events = self._crud.repository.control_read(other.session_id).events
            request = f"card-{ask.ask_id}-{sum(event.kind == RESTORED for event in events)}"
            self._crud.retire(other.session_id, request, origin=self._crud.repository.authentication)
            return ChangedHeinzel(session_id=other.session_id, name=other.name, retired=True)
        if other.itself is not None or other.job_is is not None:
            changes = _new_self.do(self._journal, ask, other)
            return ChangedHeinzel(session_id=other.session_id, name=other.name, changes=changes)
        fields = changed_in(ask.was, other.job) if ask.was is not None and other.job is not None else {}
        author = Author(asked=True, after_reading=ask.after_reading)
        jobs = [
            (job.job_id, before != now)
            for job in ask.touches
            for before, now in [
                self._journal.update(
                    other.session_id,
                    job.job_id,
                    fields,
                    author,
                    paused=_PAUSED.get(other.state),
                    until=other.until,
                    saw=ask.was,
                )
            ]
        ]
        made = Changes(self._crud, other.session_id).seen(limit=len(jobs)).changes if jobs else []
        changed = {job for job, different in jobs if different}
        return ChangedHeinzel(
            session_id=other.session_id,
            name=other.name,
            changes=[each.change_id for each in made if each.job_id in changed],
        )


def _when(job: StandingJob) -> str:
    return paused_for_the_model(job.until) if job.paused else when_in_words(job.job.when)
