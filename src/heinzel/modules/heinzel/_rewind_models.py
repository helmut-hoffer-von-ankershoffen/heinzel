"""What the page of a talk is told when its person has gone back in it (ADR 0242).

A file of its own, which no published hz has loaded (ADR 0180): one that updated itself still holds `_session_models`
as it was, without these.
"""

from datetime import datetime

from pydantic import Field

from heinzel.spec._model import BaseModel


class AwayTime(BaseModel):
    """A time of the talk that no longer counts."""

    since: datetime = Field(description="When its first message came.")
    until: datetime = Field(description="When its person went back.")


class RewoundTalk(BaseModel):
    """That the person has gone back in this talk (ADR 0242)."""

    rewind_id: str | None = Field(
        default=None, description="What `undo-rewind` takes; null once something new was written, or it was undone."
    )
    away: list[AwayTime] = Field(description="The times that no longer count, the oldest first.")


__all__ = ["AwayTime", "RewoundTalk"]
