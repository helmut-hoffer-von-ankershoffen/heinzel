"""What a job runs on, by name, for everyone who tells of a job (ADR 0256).

A model, its version and its effort: “Sonnet 5.6, medium”. What a job runs on without a choice is named as well. Where
the AI tells no version, or takes no effort, that is said in so many words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._model_versions",
]

from dataclasses import replace
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld, without_words
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_model import JobModel, JobRunsOn, in_words
from heinzel.modules.heinzel._model_versions import version_of

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._crew_words import Stand
    from heinzel.modules.heinzel._job_models import Access, HeinzelJob
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._user_chat import UserChatService


def named_fully(ran: "RanOn | None", access: str | None) -> str:
    """“Sonnet 5.6, medium”, and in so many words what its AI does not tell."""
    if ran is None:
        return "a model its AI doesn't name"
    title = ran.title if version_of(ran.model).number else f"{ran.title} (its version is not known yet)"
    if ran.effort_title:
        return f"{title}, {ran.effort_title.lower()}"
    return f"{title}, {'the effort Claude Code sets itself' if access == CLAUDE_CODE else 'no effort to choose'}"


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
        except HeinzelError as exc:
            return JobRunsOn(words=words or "not known now", chosen=words, why=why, problem=str(exc))
        return JobRunsOn(now=now, words=named_fully(now, choices.access), chosen=words, why=why, instead=instead)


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


__all__ = ["JobRunsOn", "RunsOn", "named_fully", "runs_on_in", "titles_heard"]
