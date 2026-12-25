"""The run of a job a chat message belongs to (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from heinzel.spec._model import BaseModel


class MessageJobRun(BaseModel):
    """What the chat shows of the run a message belongs to, so that it needs to read no text for it."""

    run_id: str = Field(description="The run.")
    job_id: str = Field(description="The job.")
    title: str = Field(description="The job's name when it ran.")
    meant_for: datetime | None = Field(default=None, description="The time it was due; null for Try it now.")
    outcome: Literal["running", "done", "failed", "skipped"] = Field(description="How it stands.")
