"""What a job runs on and what it could run on, read by its page and its card before anything is saved (ADR 0227).

One read answers all the page asks: the models there are, what the job runs on now, what it would run on with the
choice somebody is looking at, and in one plain sentence whether that costs clearly more. Nothing is changed by it;
`save-job` keeps the choice. No agent has this call.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_choice",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._talk_operations",
    "heinzel.modules.heinzel._user_chat",
]

from typing import Annotated, Final, get_args

from pydantic import Field

from heinzel import HeinzelError, Module
from heinzel.kernel import Effort
from heinzel.modules.heinzel._job_choice import JobChoices
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_model import JobModel
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._levels import asked_as
from heinzel.modules.heinzel._model_names import RanOn
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._talk_operations import TalkOffer, talk_offers
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._model import BaseModel

_NEW: Final = "job-new"

ModelName = Annotated[
    str | None,
    Field(
        max_length=200,
        description="The model of every run, as job-model names it, e.g. `haiku`; empty: none; null leaves it. "
        "Without `effort` it thinks at its usual one, also where another was chosen before.",
    ),
]
JobEffort = Annotated[
    Effort | None, Field(description="How hard it thinks in every run, low to max; goes with `model`, or alone.")
]


class SimpleRuns(BaseModel):
    """What one of the simple choices means for this job."""

    thinking: Thinking | None = Field(description="quick, normal or thorough; null: hz chooses by the job.")
    runs_on: RanOn | None = Field(description="The model and effort of a run then; none when none can start.")


class JobModelView(BaseModel):
    """What a job runs on, and what it would run on with the choice that was asked about."""

    models: list[TalkOffer] = Field(description="The models to choose from, in the order to show them.")
    simple: list[SimpleRuns] = Field(description="What quick, normal, thorough and hz's own choice mean here.")
    now: RanOn | None = Field(description="What it runs on as it is saved; for a new job what hz chooses.")
    would: RanOn | None = Field(description="What it would run on with this choice.")
    costs_more: bool = Field(description="Whether it will clearly cost more than now, or hz can't tell.")
    warning: str = Field(
        description="What more it costs, and which model answers where hz asks for another one; else empty."
    )
    instead: str = Field(description="Why it runs on something else than was chosen for it; empty when it does not.")
    problem: str | None = Field(description="Why no job of this Heinzel can run now; none when one can.")


def chosen_for(  # noqa: PLR0913, PLR0917 - what was asked, and what it is written over
    chat: UserChatService,
    crud: SessionCrud,
    session: str,
    model: str | None,
    effort: Effort | None,
    before: HeinzelJob | None,
    thinking: Thinking | None,
) -> JobModel | None:
    """The model and effort a job has once this is saved; a caller that names neither leaves what is there.

    Raises:
        HeinzelError: If this AI has no such model, or the model doesn't take the effort.
    """
    had: JobModel | None = getattr(before, "runs_on", None)
    if model is None and effort is None:
        return had if thinking is None else None
    if not model and effort is None:
        return None
    wanted = had.model if model is None and had is not None else model or None
    same = had is not None and (wanted, effort) == (had.model, had.effort)
    if had is not None and thinking is None and same and had.access in {None, chat.access_of(session)}:
        return had  # also one that is not offered any more: only another choice takes its place
    choices = JobChoices(chat, crud, session, JobJournal(crud).access(session), before)
    if model is not None or effort is None:
        return choices.chosen(model, effort)
    job = before or HeinzelJob(job_id=_NEW, title="New", task="New")
    simple = {"thinking": thinking, "runs_on": None} if thinking is not None else {}
    return choices.with_effort(job.model_copy(update=simple), effort)


def job_model_view(  # noqa: PLR0913, PLR0917 - a job, and what somebody would choose for it
    chat: UserChatService,
    crud: SessionCrud,
    session: str,
    job_id: str,
    thinking: Thinking | None,
    model: str | None,
    effort: Effort | None,
) -> JobModelView:
    """What the page of a job shows; it never fails for a Heinzel that can't work now.

    Raises:
        HeinzelError: If there is no such job, or the choice is none this AI has.
    """
    journal = JobJournal(crud)
    jobs = {each.job.job_id: each.job for each in journal.jobs(session)}
    if job_id and job_id not in jobs:
        msg = "This Heinzel has no such job"
        raise HeinzelError(msg)
    saved = jobs[job_id] if job_id else HeinzelJob(job_id=_NEW, title="New", task="New")
    try:
        choices = JobChoices(chat, crud, session, journal.access(session), saved)
        now = choices.runs(saved)
    except HeinzelError as exc:
        return JobModelView(
            models=[], simple=[], now=None, would=None, costs_more=False, warning="", instead="", problem=str(exc)
        )
    if model is None and effort is None and thinking is None:
        asked, would, weighed = saved, now, choices.weigh(now, now)
    else:
        runs_on = chosen_for(chat, crud, session, model, effort, saved, thinking)
        asked = saved.model_copy(update={"thinking": None if runs_on is not None else thinking, "runs_on": runs_on})
        would, weighed = choices.compared(now, asked)
    plain = [saved.model_copy(update={"thinking": each, "runs_on": None}) for each in (None, *get_args(Thinking))]
    return JobModelView(
        models=talk_offers(choices.offers, asked_as(crud.intelligence(session)[0].level)[0]),
        simple=[SimpleRuns(thinking=each.thinking, runs_on=choices.runs(each)) for each in plain],
        now=now,
        would=would,
        costs_more=weighed.clearly,
        warning=weighed.line,
        instead=choices.instead(saved),
        problem=None,
    )


def register_job_model_operations(module: Module) -> None:
    """Declare the one read behind the choice on a job's page."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def job_model(  # noqa: PLR0913, PLR0917 - flat private query
        chat: UserChatService,
        service: SessionCrud,
        session_id: Annotated[SessionId, Field(description="The Heinzel, as new-chat or sessions names it.")],
        job_id: Annotated[str, Field(max_length=128, description="The job; empty: one it doesn't have yet.")] = "",
        thinking: Annotated[Thinking | None, Field(description="Look at this simple choice for it.")] = None,
        model: ModelName = None,
        effort: JobEffort = None,
    ) -> JobModelView:
        """Show what a job runs on, what else it could run on, and whether a choice would cost clearly more."""
        return job_model_view(chat, service, session_id, job_id, thinking, model, effort)


__all__ = ["JobEffort", "JobModelView", "ModelName", "chosen_for", "job_model_view", "register_job_model_operations"]
