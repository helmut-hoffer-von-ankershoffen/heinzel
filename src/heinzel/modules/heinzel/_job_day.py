"""How hard a job thinks and what a day of jobs may use, as records (ADR 0203).

A file of its own, which no published hz has loaded (ADR 0180): the others take these names from here, and not from
`_job_models`, which an hz that updates itself may still hold from before there was a limit.
"""

from typing import Literal

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel

Thinking = Literal["quick", "normal", "thorough"]
"""How hard a job thinks, in the person's words; the model it means is hz's matter (ADR 0158)."""


class DayLimit(BaseModel):
    """How much the jobs of a Heinzel may use in one day, and how today stands."""

    usd: float | None = Field(description="In US dollars, on a plan at list prices; null: no limit.")
    used_usd: float = Field(description="What today's runs have used so far.")
    counted_usd: float = Field(
        default=0.0,
        description="The part of it that counts against the limit: what they used since the person let them go on.",
    )
    until: AwareDatetime | None = Field(
        default=None, description="When the jobs go on by themselves, if they have used up their day; null otherwise."
    )
    went_on: int = Field(default=0, description="How often the person let them go on today all the same.")
    unpriced: bool = Field(
        default=False,
        description="Whether hz knows no price for the AI that did the latest run: then the limit can't hold the jobs.",
    )


class DayAsk(BaseModel):
    """What a Heinzel asks about the limit of its jobs' day."""

    usd: float | None = Field(default=None, description="So many US dollars a day; null: that stays as it is.")
    no_limit: bool = Field(default=False, description="No limit from then on.")
    go_on: bool = Field(default=False, description="Let the jobs go on today, for as much once more.")
