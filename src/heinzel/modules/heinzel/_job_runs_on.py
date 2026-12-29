"""What a job runs on, by name, for everyone who tells of a job (ADR 0256).

A model, its version and its effort: “Sonnet 5.6, medium”. What a job runs on without a choice is named as well. Where
the AI tells no version, or takes no effort, that is said in so many words. hz's own lines in a chat say what does the
work, too, and not only what was asked for.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
]

from dataclasses import replace
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld, without_words
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_model import JobModel, JobRunsOn, in_words, runs_line, same_version, with_version
from heinzel.modules.heinzel._model_names import short, title_of
from heinzel.modules.heinzel._said_changes import quoted
from heinzel.modules.heinzel._said_language import language_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel import Kernel
    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_journal import StandingJob
    from heinzel.modules.heinzel._job_models import Access, HeinzelJob
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._own_models import OwnEntry
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._user_chat import UserChatService


def named_fully(ran: "RanOn | None") -> str:
    """“Sonnet 5.6, medium”, and in so many words what its AI does not tell."""
    if ran is None:
        return "a model its AI doesn't name"
    effort = ran.effort_title.lower() if ran.effort_title else "no effort to choose"
    return f"{with_version(ran.model, ran.title)}, {effort}"


class RunsOn:
    """What the jobs of one Heinzel run on; its AI is asked once, and never called."""

    def __init__(self, chat: "UserChatService", crud: "SessionCrud", session: str, may: "Access") -> None:
        self._chat, self._crud, self._session, self._may = chat, crud, session, may

    def of(self, job: "HeinzelJob") -> JobRunsOn:
        """What this job runs on; it never fails for an AI that can't be asked."""
        chosen: JobModel | None = getattr(job, "runs_on", None)
        words, why = in_words(chosen) if chosen is not None else "", chosen.why if chosen is not None else ""
        try:
            choices = JobChoices(self._chat, self._crud, self._session, self._may, job)
            now, instead = choices.runs(job), choices.instead(job)
            words = in_words(choices.pinned(job)) if chosen is not None else ""
        except HeinzelError as exc:
            return JobRunsOn(words=words or "not known now", chosen=words, why=why, problem=str(exc))
        return JobRunsOn(now=now, words=named_fully(now), chosen=words, why=why, instead=instead)

    def as_it_runs(self, job: "HeinzelJob", language: str, *, unchosen: bool = False) -> "HeinzelJob":
        """The job, whose choice says all it runs on, as it runs: “Opus 5.6 (it answers for Sonnet 5.6), low”.

        `unchosen`: also where nobody chose a model or an effort by name. Only for words: its times and all the rest
        are as they were, and nobody keeps this.
        """
        chosen: JobModel | None = getattr(job, "runs_on", None)
        if chosen is None and not unchosen:
            return job
        try:
            choices = JobChoices(self._chat, self._crud, self._session, self._may, job)
            now, asked = choices.runs(job), choices.asks(job)
        except HeinzelError:  # its page says why nothing can run now
            return job
        if now is None or asked is None:
            return job
        german, title = language == "German", now.title
        model = chosen.model if chosen is not None else None
        if model is not None and not same_version(model, asked.model):
            was = short((chosen.title if chosen is not None else "") or title_of(model))
            title += f" ({was} gibt es nicht mehr)" if german else f" ({was} is not offered any more)"
        elif now != asked:
            title += f" (antwortet für {asked.title})" if german else f" (it answers for {asked.title})"
        # Without an `access` it equals no choice that is kept, so hz's line about a change never takes it for the old.
        why = chosen.why if chosen is not None else ""
        named = JobModel(model=now.model, effort=now.effort, title=title, why=why)
        return job.model_copy(update={"runs_on": named})


def runs_on_in(
    kernel: "Kernel | None", crud: "SessionCrud", session: str, may: "Access | None" = None
) -> RunsOn | None:
    """The same for whoever has only the kernel; None outside of an hz."""
    from heinzel.modules.heinzel._job_journal import JobJournal  # noqa: PLC0415 - the journal is asked only here
    from heinzel.modules.heinzel._user_chat import UserChatService  # noqa: PLC0415 - as above

    if kernel is None or not kernel.provides(UserChatService):
        return None
    may = may if may is not None else JobJournal(crud).access(session)
    return RunsOn(kernel.resolve(UserChatService), crud, session, may)


def as_they_run(  # noqa: PLR0913, PLR0917 - whose jobs, how they stood and stand, and for whom that is said
    kernel: "Kernel | None", crud: "SessionCrud", session: str, before: "Stand | None", now: "Stand", language: str
) -> "Stand":
    """How it stands `now` for hz's lines about it: where a job runs on something new, all of that by name."""
    old: Mapping[str, StandingJob] = before.jobs if before is not None else {}
    new = {
        job_id: stands
        for job_id, stands in now.jobs.items()
        if (_on(old[job_id].job) != _on(stands.job) if job_id in old else _on(stands.job)[1] is not None)
    }
    if not new or (runs := runs_on_in(kernel, crud, session)) is None:
        return now
    called = {
        job_id: replace(stands, job=runs.as_it_runs(stands.job, language, unchosen=True))
        for job_id, stands in new.items()
    }
    return replace(now, jobs={**now.jobs, **called})


def _on(job: "HeinzelJob") -> tuple[str | None, JobModel | None]:
    """What a job was given to run on; an older hz in memory has no such fields."""
    return getattr(job, "thinking", None), getattr(job, "runs_on", None)


def change_as_it_runs(  # noqa: PLR0913, PLR0917 - whose job, and how it stood and stands
    kernel: "Kernel | None",
    crud: "SessionCrud",
    session: str,
    name: str,
    before: "StandingJob",
    now: "StandingJob",
) -> "tuple[StandingJob, StandingJob]":
    """What a Heinzel changed of its own job, for hz's line about it: all it runs on by name, where that is new."""
    if _on(before.job) != _on(now.job) and (runs := runs_on_in(kernel, crud, session)) is not None:
        now = replace(now, job=runs.as_it_runs(now.job, language_of(name), unchosen=True))
    return before, now


def wakes_line(kernel: "Kernel | None", crud: "SessionCrud", session: str, entry: "OwnEntry", language: str) -> str:
    """Hz's own line in the chat on what a Heinzel wakes on, and why."""
    job, runs = entry.as_job, runs_on_in(kernel, crud, session)
    called = runs.as_it_runs(job, language) if runs is not None else job
    return runs_line(called.runs_on, language, quoted(entry.what, language))


def titles_heard(crud: "SessionCrud", session: str, before: "Stand", now: "Stand") -> "tuple[Stand, Stand]":
    """Both, without the title of an only job that this chat may not hear.

    hz's lines call such a job by its Heinzel, and only what it runs on is said of the job by name.
    """
    if len(now.jobs) != 1:
        return before, now
    hidden = frozenset(each for each in withheld(crud, session) if each[1] == "title")
    [(job, stands)] = now.jobs.items()
    was = before.jobs.get(job)
    if was is None or was.job.title != stands.job.title:
        return before, now
    return (
        replace(before, jobs={**before.jobs, job: without_words(was, hidden)}),
        replace(now, jobs={job: without_words(stands, hidden)}),
    )


__all__ = [
    "JobRunsOn",
    "RunsOn",
    "as_they_run",
    "change_as_it_runs",
    "named_fully",
    "runs_on_in",
    "titles_heard",
    "wakes_line",
]
