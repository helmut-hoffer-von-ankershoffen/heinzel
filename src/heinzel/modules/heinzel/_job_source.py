"""Where one kind of a person's data comes from, as a record (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180): `_job_sources` takes it from here, and not from
`_job_models`, which an hz that updates itself may still hold from before there was such a record.
"""

from pydantic import Field

from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind


class JobSource(BaseModel):
    """Where one kind of data comes from, as far as hz knows without asking the service."""

    data: DataKind = Field(description="The kind of data.")
    provider: str | None = Field(default=None, description="The connector it is read from; null when there is none.")
    beside: list[str] = Field(
        default_factory=list[str],
        description="The connectors it is read from too, when several serve it at once; empty for one.",
    )
    accounts: list[str] = Field(
        default_factory=list[str],
        description="Every account it is read from, by the person's names, when a connector reads several; else empty.",
    )
    others: list[str] = Field(
        default_factory=list[str], description="Other connectors installed here for it, which are not read."
    )
    problem: str = Field(
        default="",
        description="Why none of it can be read now and what to do, in one line; empty while some of it can.",
    )
    partly: str = Field(
        default="",
        description="Which of several connectors or accounts can't be read now, and what to do; empty while all can.",
    )
