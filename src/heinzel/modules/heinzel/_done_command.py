"""One command of a call as its person sees it, and how much of a text they can ask for.

A file of its own, which no published hz has loaded (ADR 0180): `_done_models` of an older hz, still
in memory after an update, lacks these.
"""

from typing import Final

from pydantic import Field

from heinzel.modules.heinzel._command_models import How, State
from heinzel.spec._model import BaseModel

ALL: Final = 1_000_000
"""The most letters of one text its person asks for all of."""


class DoneCommand(BaseModel):
    """One command of a call, and how it stands."""

    id: str = Field(description="Which one it is, as `done-work` takes it.")
    state: State = Field(description="Whether it is at work, and else how it ended.")
    how: How | None = Field(default=None, description="What ended it; none while it is at work.")
    code: int = Field(default=0, description="The number it ended with; 0 says that it worked.")
    by_you: bool = Field(default=False, description="Whether you stopped it, and not its Heinzel or hz.")
