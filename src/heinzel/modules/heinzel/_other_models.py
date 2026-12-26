"""What a Heinzel is there for, and what it wants to change about another one (ADR 0198). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180): the files that need these words would not find them in
a `_job_models` that a running hz holds from before.
"""

from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, Field, model_validator

from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import HeinzelJob  # it completes `OtherHeinzel` when it is loaded

MAX_ROLE = 2000


class HeinzelRole(BaseModel):
    """What a Heinzel is there for: the words it works by, in its chat and in each of its runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    words: str = Field(min_length=1, max_length=MAX_ROLE, description="In plain words.")


NewState = Literal["pause", "resume", "retire"]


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

    @model_validator(mode="after")
    def something(self) -> "OtherHeinzel":
        """It changes something, and a retired Heinzel gets no new words.

        Raises:
            ValueError: If it changes nothing, or a job of a Heinzel that would be retired.
        """
        if self.job is None and self.state is None:
            msg = "Say what would be different"
            raise ValueError(msg)
        if (self.state == "retire" and (self.job, self.job_id) != (None, None)) or (
            self.job is not None and self.job.job_id != self.job_id
        ):
            msg = "It is about one job, or the whole Heinzel is retired"
            raise ValueError(msg)
        return self


class ChangedHeinzel(BaseModel):
    """Another Heinzel that a yes has changed."""

    session_id: SessionId = Field(description="The one that changed.")
    name: str = Field(description="Its name.")
    changes: list[str] = Field(
        default_factory=list[str], description="What changed about it, as `changes` names it, each with an Undo."
    )
    retired: bool = Field(default=False, description="Whether it is retired now; `restore` brings it back.")
