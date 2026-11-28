"""A registered job and a slot to handle: what the tick, the resident service and `run-job` share (ADR 0020, 0169)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._models",
]

from dataclasses import dataclass
from datetime import datetime

from heinzel import JobLet
from heinzel.modules.system.daemon._models import Wake


@dataclass(frozen=True, slots=True)
class Job:
    """A registered job under its id, `<module>:<job>`."""

    id: str
    let: JobLet


@dataclass(frozen=True, slots=True)
class Due:
    """A slot to handle in this tick: run it, or record why it is skipped."""

    slot: datetime
    wake: Wake
    skip: str | None = None
