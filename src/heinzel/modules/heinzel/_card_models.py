"""What came of a card or of hz's Undo button, as every window shows it. Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Literal

from pydantic import AwareDatetime, Field

from heinzel.modules.heinzel._change_models import HeinzelChange
from heinzel.modules.heinzel._session_models import HeinzelAppearance, SessionId
from heinzel.spec._model import BaseModel

About = Literal["heinzel", "job", "role", "other", "wake", "talk", "day", "access", "skill", "hears", "profile", "undo"]


class CardDone(BaseModel):
    """The result of one press: what it did, and whether that still stands."""

    ask_id: str = Field(description="The question that was answered, or the Undo button that was pressed.")
    kind: Literal["card", "undo"] = Field(description="card: a question; undo: the Undo button hz put under an answer.")
    turn_id: str | None = Field(
        default=None, description="The answer it stands under; null for a question you wrote on the Heinzel's page."
    )
    at: AwareDatetime = Field(description="When it was pressed.")
    yes: bool = Field(description="Yes, or no.")
    about: About = Field(description="What it was about.")
    session_id: SessionId = Field(description="The Heinzel that was changed or made, else the one that asked.")
    name: str = Field(description="Its name today.")
    look: HeinzelAppearance | None = Field(
        default=None, description="How it looks today; null when that can't be read, and then nobody draws one."
    )
    did: Literal["made", "changed", "retired", "nothing"] = Field(description="What the press did.")
    says: str = Field(
        default="",
        description="What it did, in hz's own words: of a card without a full stop, of the Undo button a sentence. "
        "Of one that was undone since, what is so again.",
    )
    stands: Literal["so", "undone", "changed", "gone", "deleted"] = Field(
        description="so: it still counts; undone: it was taken back; changed: the same thing was changed again since; "
        "gone: that Heinzel was retired since; deleted: it was deleted for good since."
    )
    changes: list[HeinzelChange] = Field(
        default_factory=list[HeinzelChange],
        description="Its changes as `changes` of that Heinzel has them, each with its Undo.",
    )


__all__ = ["About", "CardDone"]
