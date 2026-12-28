"""What two connected workspaces say to each other while a Heinzel moves (ADR 0225).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel.modules.heinzel._between_models import Hash, Name, Wire
from heinzel.modules.heinzel._session_models import SessionId

MOST_LUGGAGE: Final = 512 * 1024 * 1024
"""The most bytes a Heinzel may bring along."""
PIECE: Final = 1024 * 1024
"""So many bytes of it go over in one answer."""

MoveId = Annotated[str, Field(pattern=r"^move-[0-9a-f]{32}$")]
Bytes = Annotated[int, Field(ge=1, le=MOST_LUGGAGE)]


class MoveAsk(Wire):
    """One question about one move.

    `offer`: a Heinzel stands still there and wants to come; the other side may fetch its things. `bring`: give me its
    things from `at` on. `settle`: say now whether it lives with you. `end`: it should not come any more. The last two
    are asked a second time at once, with `told`, when the answer holds one.
    """

    step: Literal["offer", "bring", "settle", "end"]
    move: MoveId
    heinzel: SessionId
    name: Name = "A Heinzel"
    sealed: Hash | None = None
    """All its things in one hash, taken after it stood still."""
    size: Bytes | None = None
    at: Annotated[int, Field(ge=0, le=MOST_LUGGAGE)] = 0
    told: float | None = None
    """`told` of the answer just heard: it shows that this question was asked after that answer."""


class MoveWord(Wire):
    """The answer, signed like every answer.

    `here` and `never` are the last words on a move and never change, for the other side acts on them: with `here` the
    old one never works again, with `never` it goes on where it was.
    """

    word: Literal["wait", "here", "never"]
    have: Annotated[int, Field(ge=0, le=MOST_LUGGAGE)] = 0
    """How much of its things is there already."""
    heinzel: SessionId | None = None
    """What it is called where it lives now; only with `here`."""
    why: Annotated[str, Field(max_length=300)] = ""
    piece: Annotated[str, Field(max_length=PIECE * 4 // 3 + 8)] = ""
    """Some of its things, in base64; only for `bring`."""
    told: float | None = None
    """What the clock shows where it comes to, when all is decided there and it only has to begin."""


__all__ = ["MOST_LUGGAGE", "PIECE", "MoveAsk", "MoveId", "MoveWord"]
