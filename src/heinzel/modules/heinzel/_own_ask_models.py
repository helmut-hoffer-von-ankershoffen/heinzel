"""What a Heinzel asks about its own schedule, for the card (ADR 0206). Words only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Literal

from pydantic import Field

from heinzel.modules.heinzel._rule_models import Rule
from heinzel.spec._model import BaseModel


class WakeWords(BaseModel):
    """One entry in the words its person reads."""

    line: str = Field(description="What it does then, when and until when, in one line.")
    prompt: str = Field(description="The words it wakes with, in full.")
    tell: Literal["needs-you", "every-time", "never"] = Field(description="When it sends a notification.")
    rule: Rule | None = Field(default=None, description="Its trigger, when it runs on one; null: on a schedule.")
    runs_on: str = Field(default="", description="The model and effort it wakes on, by name; empty: hz chooses.")
    why_model: str = Field(default="", description="Why that one, in the Heinzel's own words.")


class WakeAsk(WakeWords):
    """An entry of its own schedule as it would be after a yes.

    It asks for that once it has heard words somebody else may have written; else its schedule counts at once.
    """

    entry_id: str = Field(description="The entry; a new one has its id already.")
    today: WakeWords | None = Field(default=None, description="The same entry as it stands today; null for a new one.")


__all__ = ["WakeAsk", "WakeWords"]
