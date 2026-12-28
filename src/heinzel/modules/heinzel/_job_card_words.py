"""What a Heinzel hears about a card it has just put below its answer; moved out of `_job_tools` as it was (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final

CARD: Final = (
    "It stands on a card right below your answer. Nothing of it happens before the person presses the button on it; "
    "words in the chat are no yes. Say in one short sentence that the card is there and that its button starts it, and "
    "name what you chose yourself, like the time. Don't repeat what the card says."
)
_NOT_THIS: Final = (
    "If that is not what your person asked for, don't tell them to wait or to ask again: call this tool once more now"
)
ANEW: Final = f"{_NOT_THIS}, with the same name and all they asked for, and the new card takes the place of this one."
ONTO: Final = f"{_NOT_THIS}. What you name replaces what the card says, and what you leave out stays on it."

__all__ = ["ANEW", "CARD", "ONTO"]
