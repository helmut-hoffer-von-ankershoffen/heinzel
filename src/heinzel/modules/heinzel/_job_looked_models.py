"""One thing a run of a job was handed, as its record names it (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180): an hz that updates itself holds the older job models.
"""

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind


class LookedAt(BaseModel):
    """One thing a run was handed: enough to find it again, and none of its text."""

    kind: DataKind = Field(description="What it is.")
    place: str = Field(default="", description="The calendar, project or connector it stands in; empty for the one.")
    id: str = Field(default="", description="Its own id there; empty when not known.")
    subject: str = Field(description="Its subject or title, somebody else's words: show it as plain text.")
    at: AwareDatetime | None = Field(default=None, description="When it begins, came or was changed last.")


__all__ = ["LookedAt"]
