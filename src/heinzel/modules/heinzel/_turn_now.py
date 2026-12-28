"""What code deep in a turn has to know about it: the work it is a part of, and whether anybody watches.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from contextvars import ContextVar
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from heinzel.modules.heinzel._turn_stop import TurnWork

WORK: Final[ContextVar["TurnWork | None"]] = ContextVar("heinzel_turn_work", default=None)
"""Set while one call goes on, on its own thread (`TurnWork.step`), for a tool that takes a while and says so."""
UNSEEN: Final[ContextVar[bool]] = ContextVar("heinzel_turn_unseen", default=False)
"""Set where one turn begins another: what that one does is not shown in the window that waits for the first."""
SAY: Final = "say:"
"""How a name begins that is no activity but the line to show itself, in hz's words (`Titles`)."""


__all__ = ["SAY", "UNSEEN", "WORK"]
