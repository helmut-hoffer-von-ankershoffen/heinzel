"""A change of one Heinzel as the model says it (ADR 0220). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_schemas",
    "heinzel.modules.heinzel._job_day_tool",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_tool_words",
    "heinzel.modules.heinzel._judged_fields",
    "heinzel.modules.heinzel._one_day",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._with_sound",
]

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import MAX_WHY
from heinzel.modules.heinzel._crew_schemas import JOB, WHEN
from heinzel.modules.heinzel._job_day_tool import named_fields
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._job_setup import with_setup
from heinzel.modules.heinzel._job_tool_words import OtherChange
from heinzel.modules.heinzel._judged_fields import JUDGED
from heinzel.modules.heinzel._one_day import refuse_a_pause_for_one_day
from heinzel.modules.heinzel._other_models import MAX_ROLE
from heinzel.modules.heinzel._task_times import freed
from heinzel.modules.heinzel._with_sound import refuse_unheard
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel.modules.heinzel._other_heinzels import Living, Others


class Wish(BaseModel):
    """What a change says beside the job it is about."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=100)
    new_name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    look: dict[str, JsonValue] | None = None
    role: Annotated[str, Field(min_length=1, max_length=MAX_ROLE)] | None = None
    job: str = Field(default="", max_length=200)
    job_is: Literal["new", "gone"] | None = None
    state: Literal["pause", "resume", "retire"] | None = None
    pause_until: str = Field(default="", max_length=40)
    undo: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    why: str = Field(default="", max_length=MAX_WHY)


def fitting(wish: Wish, about_job: dict[str, JsonValue], words: str) -> Wish:
    """The wish, when what it says goes together, and with the `words` of its person.

    Raises:
        HeinzelError: If it says nothing, or too little or too much of one thing; the text is for the model.
    """
    if not about_job and wish.model_fields_set <= {"name", "job", "why"}:
        msg = "Say what shall be different"
        raise HeinzelError(msg)
    if wish.job_is == "new" and not {"title", "task"} <= set(about_job):
        msg = "A new job needs title, task and its times"
        raise HeinzelError(msg)
    if wish.job_is == "gone" and (about_job or wish.state):
        msg = "The job is gone then: leave out the rest"
        raise HeinzelError(msg)
    if wish.pause_until:
        if wish.state not in {None, "pause"}:
            msg = "pause_until goes with a pause alone"
            raise HeinzelError(msg)
        refuse_a_pause_for_one_day(words)
        wish = wish.model_copy(update={"state": "pause"})
    return wish


def about_a_job(said: "Mapping[str, JsonValue]", job: "HeinzelJob | None") -> dict[str, Any]:
    """What is said about a job but its times, for the one it is about; `auto` is no level, so hz chooses again."""
    return with_setup(job, named_fields(said, *sorted(JOB - WHEN - JUDGED)))


def job_changes(
    others: "Others", one: "Living", wish: Wish, about_job: dict[str, JsonValue]
) -> dict[str, tuple[dict[str, Any], bool | None]]:
    """The fields of each job of another one that would be different, and whether it pauses."""
    paused = {"pause": True, "resume": False}.get(wish.state or "")
    times = OtherChange.model_validate({"name": one.name, **about_job})
    found = dict[str, tuple[dict[str, Any], bool | None]]()
    for job in others.which(one, wish.job, whole=not about_job):
        fields = about_a_job(about_job, job.job)
        if WHEN & set(about_job):
            fields["when"] = times.when(job.job.when).model_dump()
        fields = freed(job.job, fields)
        refuse_unheard(job.job, fields)
        HeinzelJob.model_validate(job.job.model_dump() | fields)
        found[job.job.job_id] = (fields, paused)
    return found


__all__ = ["Wish", "about_a_job", "fitting", "job_changes"]
