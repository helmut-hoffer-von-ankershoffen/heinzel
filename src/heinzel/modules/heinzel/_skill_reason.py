"""Why a version of a skill came about: whose idea it was, the yes it had, and where the person said it (ADR 0237).

Apart from the records and models of the skills: hz since 0.9.99rc88 holds older ones of those in memory when its files
are replaced beneath it, and the new files it still loads take these from here (ADR 0180). No published hz has loaded
this file.
"""

from dataclasses import dataclass
from typing import Final, Literal

from heinzel.spec._model import BaseModel

SkillHow = Literal["", "asked", "own", "night"]
"""Whose idea a version was: `asked`: the person wanted a skill; `own`: the Heinzel's; `night`: suggested at night."""
MOST_SAID: Final = 3
"""So many messages of the person a version can rest on."""


class SkillSaid(BaseModel):
    """Where the person said what a version rests on: the place of the message, never its words."""

    session: str
    seq: int


@dataclass(frozen=True, slots=True)
class Reason:
    """Whose idea a version was, whether it had the person's yes on a card, and where they said what it rests on."""

    how: SkillHow = ""
    yes: bool = False
    said: tuple[SkillSaid, ...] = ()


NO_REASON: Final = Reason()

__all__ = ["MOST_SAID", "NO_REASON", "Reason", "SkillHow", "SkillSaid"]
