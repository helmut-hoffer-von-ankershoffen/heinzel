"""What answering an invitation says back.

A file of its own: a published hz that has replaced its files holds `CalendarAnswered` from this module's package and
loads `_attention_answers` anew, which must not define the class a second time
(`tests/unit/cross_version_imports_test.py`).
"""

from typing import Literal

from pydantic import Field

from heinzel.spec._model import BaseModel


class CalendarAnswered(BaseModel):
    """The answer an invitation has now."""

    event: str = Field(description="The invitation's id.")
    response: Literal["accepted", "tentative", "declined"] = Field(description="Your answer.")
    written: bool = Field(description="Whether the calendar was written; false when it had this answer already.")
    moved: "MovedTo | None" = Field(
        default=None, description="Its times now, when they are not the ones you saw: nothing was answered."
    )
    checked: bool = Field(
        default=True, description="Whether its time was read again before the answer; false when it couldn't be."
    )


class MovedTo(BaseModel):
    """When an invitation is now."""

    start: int = Field(description="Its start, in epoch seconds.")
    end: int = Field(description="Its end, in epoch seconds.")
