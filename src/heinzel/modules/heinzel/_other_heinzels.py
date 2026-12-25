"""The other Heinzels of the person, and a change of one of them, said to this one (ADR 0198).

“Anton should only come every two hours” means Anton, whoever hears it. In Anton's own chat it counts at once; said
anywhere else it is a card with how it is and how it would be, and one press changes Anton. The card always shows how
Anton stands now: its digest names his records, so a press after another change is refused and shows the new text.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Final

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld, without_words
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob, different, digest_of
from heinzel.modules.heinzel._job_models import (
    ChangedHeinzel,
    HeinzelAsk,
    HeinzelJob,
    JobWhen,
    NewState,
    OtherHeinzel,
)
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._session_crud import is_retired

_TOO_LONG: Final = "too long to stand here: its words can be changed in its own chat"
_PAUSED: Final[dict[NewState | None, bool]] = {"pause": True, "resume": False}


@dataclass(frozen=True, slots=True)
class Living:
    """One Heinzel that is not retired."""

    session: str
    profile: PersonalProfile
    jobs: list[StandingJob]

    @property
    def name(self) -> str:
        """What the person calls it."""
        return self.profile.name


def _same(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


def _named(names: Iterable[str]) -> str:
    return ", ".join(f"“{name}”" for name in names) or "nobody"


class Others:
    """Every living Heinzel but the one that is spoken to."""

    def __init__(self, journal: JobJournal, session: str) -> None:
        """`session`: the Heinzel the person speaks to."""
        self._journal, self._crud, self._session = journal, journal.crud, session

    def _one(self, session: str) -> Living | None:
        """A Heinzel as it stands; None when it is retired, not finished, or its records can't be read."""
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            if not is_retired(self._crud.repository.control_read(session).events):
                return Living(session, self._crud.profile_of(session), self._journal.jobs(session))
        return None

    def living(self) -> list[Living]:
        """All of them; one whose records are damaged says so on its own page."""
        heads = [each for each in self._crud.repository.heads() if not each.problem and each.session != self._session]
        return [found for head in heads if (found := self._one(head.session)) is not None]

    def as_heard(self, words: int = 0) -> list[dict[str, Any]]:
        """Their names, jobs and times, without what was written after a read: this chat may not hear that.

        `words`: how many letters of their tasks beside it. A task is there whole or not at all, for whoever changes it
        writes all of it anew.
        """
        said = list[dict[str, Any]]()
        for each in self.living():
            jobs = list[dict[str, str]]()
            for job in self._told(each):
                entry = {"title": job.job.title, "runs": _when(job)}
                if words:
                    entry["task"] = job.job.task if len(job.job.task) <= words else _TOO_LONG
                    words = max(words - len(job.job.task), 1)
                jobs.append(entry)
            said.append({"name": each.name, **({"jobs": jobs} if jobs else {})})
        return said

    # Whom, and which job ----------------------------------------------------------------------------------------------

    def named(self, name: str, job: str) -> Living:
        """The one the person means.

        Raises:
            HeinzelError: If nobody or more than one is called so; the text tells the model to ask back.
        """
        living = self.living()
        found = [each for each in living if _same(each.name, name)]
        if not found and (own := self._one(self._session)) is not None and _same(own.name, name):
            msg = "That is you yourself: for your own jobs use job_change"
            raise HeinzelError(msg)
        if not found:
            msg = (
                f"Nobody is called “{name}”. There are: {_named(each.name for each in living)}. Ask your person in one "
                "short sentence whom they mean"
            )
            raise HeinzelError(msg)
        if len(found) > 1 and job:
            found = [each for each in found if any(_same(own.job.title, job) for own in each.jobs)]
        if len(found) != 1:
            titles = _named(own.job.title for each in living if _same(each.name, name) for own in self._told(each))
            msg = (
                f"More than one is called “{name}”; their jobs are {titles}. Ask your person in one short sentence "
                "which one they mean, then name that job in `job`"
            )
            raise HeinzelError(msg)
        return found[0]

    def _told(self, one: Living, jobs: list[StandingJob] | None = None) -> list[StandingJob]:
        """`jobs` of `one`, or all of its, for the model of this chat: without what was written after a read."""
        hidden = withheld(self._crud, one.session)
        return [without_words(each, hidden) for each in (one.jobs if jobs is None else jobs)]

    def _which(self, one: Living, job: str, *, whole: bool) -> list[StandingJob]:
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
        titles = _named(each.job.title for each in self._told(one))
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
    ) -> HeinzelAsk:
        """Put a change of another Heinzel on a card in this chat; `times`: its new times, from those before.

        Words and times on a card about the same job that waits already are the start: "every two hours" and then "never
        at night" make one card with both.

        Raises:
            HeinzelError: If hz can't tell whom or which job, or nothing would be different.
        """
        one = self.named(name, job)
        if state == "retire":
            if fields or times is not None:
                msg = "Retiring is all there is then: leave out the rest"
                raise HeinzelError(msg)
            other = OtherHeinzel(session_id=one.session, name=one.name, state="retire")
            return self._journal.ask(self._session, other, by="heinzel", after_reading=after_reading)
        waits = next(
            (
                ask.other
                for ask in self._journal.standing(self._session).asks
                if ask.other is not None and ask.other.session_id == one.session and ask.other.state != "retire"
            ),
            None,
        )
        meant = self._which(
            one, job or (waits.job_id if waits is not None and waits.job_id else ""), whole=not (fields or times)
        )
        was = meant[0].job if len(meant) == 1 else None
        after = None
        if was is not None:
            begun = waits.job if waits is not None and waits.job is not None and waits.job_id == was.job_id else was
            if times is not None:
                fields = fields | {"when": times(begun.when).model_dump()}
            after = HeinzelJob.model_validate(begun.model_dump() | fields)
            after = after if fields and after != was else None
        if state is not None and all(each.paused is _PAUSED[state] for each in meant):
            state = None
        if after is None and state is None:
            stands = "; ".join(f"“{each.job.title}”, {_when(each)}" for each in self._told(one, meant))
            msg = f"It is so already: {stands}. Say so"
            raise HeinzelError(msg)
        other = OtherHeinzel(
            session_id=one.session,
            name=one.name,
            job=after,
            job_id=was.job_id if was is not None else None,
            state=state,
        )
        return self._journal.ask(self._session, other, by="heinzel", after_reading=after_reading, was=was)

    def _touched(self, other: OtherHeinzel) -> tuple[Living, list[StandingJob]] | None:
        """Whom it is about and which jobs of it, as they stand; None when there is nothing left of it."""
        one = self._one(other.session_id)
        if one is None:
            return None
        jobs = [each for each in one.jobs if other.job_id in {None, each.job.job_id}]
        return (one, jobs) if jobs or other.state == "retire" else None

    def as_it_stands(self, ask: HeinzelAsk) -> dict[str, Any]:
        """What the card shows beside the question: the other Heinzel today, and the change as it would be made now."""
        other = ask.other
        found = self._touched(other) if other is not None else None
        if other is None or found is None:
            gone = f"{other.name if other is not None else 'It'} is retired or has no such job any more"
            return {"problem": f"{gone}, so nothing would change.", "digest": digest_of([ask.digest, None])}
        one, jobs = found
        records: list[JsonValue] = [[each.job.job_id, each.saved, each.paused] for each in jobs]
        said: dict[str, Any] = {
            "look": one.profile.appearance,
            "touches": [each.job for each in jobs],
            "digest": digest_of([ask.digest, one.name, *records]),
        }
        if other.job is not None:
            now = jobs[0].job
            job = now.model_copy(update=different(ask.was or now, other.job))
            said |= {"was": now, "other": other.model_copy(update={"job": job})}
        words = other.job is not None and said["other"].job != said["was"]
        if not words and other.state != "retire" and all(each.paused is _PAUSED.get(other.state) for each in jobs):
            said["problem"] = f"{one.name} is like this already, so nothing would change."
        return said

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
            self._crud.retire(other.session_id, f"card-{ask.ask_id}", origin=self._crud.repository.authentication)
            return ChangedHeinzel(session_id=other.session_id, name=other.name, retired=True)
        fields = different(ask.was, other.job) if ask.was is not None and other.job is not None else {}
        author = Author(asked=True, after_reading=ask.after_reading)
        jobs = [
            (job.job_id, before != now)
            for job in ask.touches
            for before, now in [
                self._journal.update(
                    other.session_id, job.job_id, fields, author, paused=_PAUSED.get(other.state), saw=ask.was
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
    return "paused" if job.paused else when_in_words(job.job.when)
