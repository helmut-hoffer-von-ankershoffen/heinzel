"""How the trial start of a newly installed hz went (ADR 0116).

A file of its own: an older hz that finishes its update loads the new schedule beside the models it already has.
"""

from typing import Literal

from pydantic import Field

from heinzel.spec._model import BaseModel

TrialOutcome = Literal[
    "started", "ended", "wrong-answer", "missing", "stopped", "starved", "slow", "stalled", "unprepared"
]
"""How the trial start of a newly installed hz went; `TrialStart.broken` says which prove that it can't start."""


class TrialStart(BaseModel):
    """The trial start of a newly installed hz on throwaway folders, with what it took (ADR 0116)."""

    outcome: TrialOutcome = Field(
        description="started; ended by itself, a wrong answer or nothing to run (broken); stopped by something else, "
        "starved (ended because the computer lacked room, memory or time), "
        "slow (still starting at the end), stalled (no progress) or unprepared (no room for a trial): tried again."
    )
    exit_code: int | None = Field(default=None, description="Its exit code, when it ended; a signal is negative.")
    seconds: float | None = Field(default=None, description="How long the whole trial took.")
    prepare_seconds: float | None = Field(default=None, description="How much of that went into its throwaway folders.")
    cpu_seconds: float | None = Field(default=None, description="The processor time it used, with its children.")
    load: float | None = Field(default=None, description="The computer's load over the last minute, at its end.")
    cores: int | None = Field(default=None, description="How many processor cores the computer has.")
    error: str | None = Field(
        default=None, description="The type of its error, for one of the system with its code; never what it says."
    )
    where: list[str] = Field(
        default_factory=list[str], description="The last calls inside hz that led there, as `module:line`."
    )

    @property
    def broken(self) -> bool:
        """Whether it proves that this hz doesn't start here; anything but a start is tried again otherwise."""
        return self.outcome in {"ended", "wrong-answer", "missing"}
