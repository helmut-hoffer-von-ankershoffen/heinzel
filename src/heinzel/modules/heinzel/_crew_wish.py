"""A change of one Heinzel as the model says it (ADR 0220). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._one_day"]

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import MAX_WHY
from heinzel.modules.heinzel._one_day import refuse_a_pause_for_one_day
from heinzel.modules.heinzel._other_models import MAX_ROLE
from heinzel.spec._model import BaseModel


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


__all__ = ["Wish", "fitting"]
