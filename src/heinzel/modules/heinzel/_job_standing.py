"""How a Heinzel stands: what it is there for, its jobs, what it may use, its open questions, and what an answer did.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass, field
from datetime import datetime

from heinzel.modules.heinzel._job_models import Access, HeinzelAsk, HeinzelJob, NewHeinzel
from heinzel.modules.heinzel._other_models import ChangedHeinzel


@dataclass(frozen=True, slots=True)
class StandingJob:
    """One job as it stands."""

    job: HeinzelJob
    paused: bool
    saved: int = field(default=0, compare=False)
    """The record that holds its words: whoever changes it says which one they saw."""
    until: datetime | None = None
    """When a paused one starts again by itself; none: when somebody starts it."""


@dataclass(frozen=True, slots=True)
class Standing:
    """What a Heinzel is there for, its jobs, what it may use and its open questions."""

    role: str
    jobs: list[StandingJob]
    access: Access
    asks: list[HeinzelAsk]
    retired: bool


@dataclass(frozen=True, slots=True)
class Done:
    """What came of a person's answer."""

    made: str | None = None
    """The Heinzel a yes has made."""
    new: NewHeinzel | None = None
    changed: ChangedHeinzel | None = None
    """The other Heinzel a yes has changed."""


__all__ = ["Done", "Standing", "StandingJob"]
