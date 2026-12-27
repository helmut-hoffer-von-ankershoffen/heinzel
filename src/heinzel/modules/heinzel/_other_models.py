"""What a Heinzel is there for, and what it wants to change about another one (ADR 0198). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180): the files that need these words would not find them in
a `_job_models` that a running hz holds from before.
"""

from typing import TYPE_CHECKING, Literal

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, model_validator

from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId, SessionId
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import HeinzelJob  # it completes `OtherHeinzel` when it is loaded

MAX_ROLE = 2000


class HeinzelRole(BaseModel):
    """What a Heinzel is there for: the words it works by, in its chat and in each of its runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    words: str = Field(min_length=1, max_length=MAX_ROLE, description="In plain words.")


NewState = Literal["pause", "resume", "retire"]


class NewSelf(BaseModel):
    """How a Heinzel itself would be different, beside its jobs; what is null stays (ADR 0220)."""

    name: str | None = Field(default=None, min_length=1, max_length=100, description="What it would be called.")
    look: HeinzelAppearance | None = Field(default=None, description="How it would look, all of it.")
    was_look: HeinzelAppearance | None = Field(
        default=None, description="How it looked when this was asked; what is the same in both stays as it is today."
    )
    looks: str = Field(default="", description="What is different about that look, in words; hz fills it in.")
    role: str | None = Field(
        default=None, min_length=1, max_length=MAX_ROLE, description="What it would be there for, all of it."
    )

    @model_validator(mode="after")
    def something(self) -> "NewSelf":
        """It says something, and a look comes with the one before.

        Raises:
            ValueError: If it changes nothing, or a look stands alone.
        """
        if (self.name, self.look, self.role) == (None, None, None) or (self.look is None) != (self.was_look is None):
            msg = "Say what would be different"
            raise ValueError(msg)
        return self


class OtherHeinzel(BaseModel):
    """A change of another Heinzel that its person said to this one."""

    session_id: SessionId = Field(description="The Heinzel that would change.")
    name: str = Field(description="Its name.")
    job: "HeinzelJob | None" = Field(
        default=None, description="Its job as it would be after a yes; null when only its state changes."
    )
    job_id: RequestId | None = Field(default=None, description="The one job it is about; null for all of them.")
    several: bool = Field(default=False, description="Whether it has other jobs too, so the card says which one it is.")
    state: NewState | None = Field(
        default=None, description="Whether it pauses, goes on or is retired; null when that stays as it is."
    )

    until: AwareDatetime | None = Field(
        default=None, description="When it starts again by itself; null when a pause has no end, and for all else."
    )
    itself: NewSelf | None = Field(
        default=None, description="Its new name, look or what it is there for; null when that stays."
    )
    job_is: Literal["new", "gone"] | None = Field(
        default=None, description="new: `job` is one more job; gone: the job `job_id` goes; null: neither."
    )

    @model_validator(mode="after")
    def something(self) -> "OtherHeinzel":
        """It changes something, and a retired Heinzel gets no new words.

        Raises:
            ValueError: If it changes nothing, or a job of a Heinzel that would be retired.
        """
        if self.job is None and self.state is None and self.itself is None and self.job_is is None:
            msg = "Say what would be different"
            raise ValueError(msg)
        if (self.state == "retire" and (self.job, self.job_id) != (None, None)) or (
            self.job is not None and self.job.job_id != self.job_id
        ):
            msg = "It is about one job, or the whole Heinzel is retired"
            raise ValueError(msg)
        if self.job_is is not None and (
            self.state is not None or self.job_id is None or (self.job is not None) is not (self.job_is == "new")
        ):
            msg = "A job comes with its words and times, or goes without any"
            raise ValueError(msg)
        if self.itself is not None and (self.job, self.job_id, self.state) != (None, None, None):
            msg = "Its name, look and what it is there for stand on a card of their own"
            raise ValueError(msg)
        if self.until is not None and self.state != "pause":
            msg = "Only a pause has an end"
            raise ValueError(msg)
        return self

    def in_the_record(self) -> dict[str, JsonValue]:
        """What the record of the question says of it, so that a later one about the same takes its place."""
        about: dict[str, JsonValue] = {"job_id": self.session_id, "their_job": self.job_id}
        if self.itself is not None or self.job_is is not None:
            return about | {"what": self.job_is or "itself"}
        return about | ({"ends": True} if self.state == "retire" else {} if self.job else {"state_only": True})


class ChangedHeinzel(BaseModel):
    """Another Heinzel that a yes has changed."""

    session_id: SessionId = Field(description="The one that changed.")
    name: str = Field(description="Its name.")
    changes: list[str] = Field(
        default_factory=list[str], description="What changed about it, as `changes` names it, each with an Undo."
    )
    retired: bool = Field(default=False, description="Whether it is retired now; `restore` brings it back.")
