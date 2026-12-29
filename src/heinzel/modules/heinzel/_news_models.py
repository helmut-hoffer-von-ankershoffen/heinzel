"""What hz says of a Heinzel that changed: how it stands now, so that a window need not ask for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pydantic import Field

from heinzel.modules.heinzel._levels import HeinzelIntelligence
from heinzel.modules.heinzel._session_models import SessionSummary
from heinzel.spec._model import BaseModel


class HeinzelNow(BaseModel):
    """One Heinzel as it stands, and what about it was told."""

    number: int = Field(ge=0, description="The number of the last change of it that this has.")
    parts: list[str] = Field(description="What changed about it: read these anew, and nothing else.")
    now: SessionSummary = Field(description="Its row, the same as in the list of all.")
    profile_revision: int = Field(ge=1, description="The revision of its name and look.")
    intelligence: HeinzelIntelligence = Field(
        description="Its level, provider and exact model: a new look has the same, and nothing about them is read then."
    )
    role: str | None = Field(
        default=None, description="What it is there for; null for one who may not read it, or when it can't be read."
    )
    tags: list[str] | None = Field(default=None, description="The tags on its page; null as for the role.")
    asks: list[str] | None = Field(
        default=None, description="The questions that are open now, by their ids; null as for the role."
    )
    presses: list[str] = Field(
        default_factory=list[str],
        description="The last requests that changed its name, look or level, by their ids: these are counted in here.",
    )


class HeinzelNews(BaseModel):
    """What changed since a number: every Heinzel once, as it stands now."""

    number: int = Field(
        ge=0, description="Everything up to here is in this; 0 in the answer of a press, which has only its own."
    )
    all: bool = Field(
        default=False, description="hz can't say what was missed: everything that is on the screen is read anew."
    )
    heinzels: list[HeinzelNow] = Field(
        default_factory=list[HeinzelNow], description="The Heinzels that changed, the one that changed last at the end."
    )
    gone: list[str] = Field(
        default_factory=list[str], description="The Heinzels that were deleted for good, by their ids."
    )
    shared: list[str] = Field(
        default_factory=list[str], description="What changed that belongs to no one Heinzel, such as the notes."
    )


__all__ = ["HeinzelNews", "HeinzelNow"]
