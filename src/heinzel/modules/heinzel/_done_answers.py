"""For which answer something was done: the message, the job or the wake-up that began it (ADR 0242).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._transcript",
    "heinzel.modules.heinzel._turn_activity",
]

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_models import DoneFor
from heinzel.modules.heinzel._transcript import folded, lines_of
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel.modules.heinzel._session_crud import SessionCrud

_ASKED: Final = 100


class Answers:
    """The answers of one chat, by their turns."""

    def __init__(self, crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> None:
        self._crud, self._session, self._known = crud, session, dict[str, DoneFor]()
        self._begun = {
            interactive_turn_id(str(line.event.data.get("message_id"))): line
            for line in lines_of(events)
            if line.event.kind == "message.accepted"
        }

    def of(self, turn: str) -> DoneFor:
        """What began this turn; one of a sub-Heinzel is named by the turn of its Heinzel."""
        turn = turn.partition(".")[0]
        if turn not in self._known:
            self._known[turn] = self._look(turn)
        return self._known[turn]

    def _look(self, turn: str) -> DoneFor:
        line = self._begun.get(turn)
        if line is None:
            return DoneFor(turn=turn, by="hz")
        if line.run:
            return DoneFor(turn=turn, by="job", job=line.run, at=line.at)
        try:
            text = self._crud.read_message(self._session, line.event).text or ""
        except HeinzelError:
            text = ""
        return DoneFor(turn=turn, by="person" if line.who == "person" else "hz", asked=short(hidden(text)), at=line.at)


def short(text: str, most: int = _ASKED) -> str:
    """The beginning of a text, in one line."""
    line = " ".join(text[: most * 4].split())
    return line if len(line) <= most else line[: most - 1].rstrip() + "…"


def looks_for(words: str) -> "Callable[[str], bool]":
    """Whether a text holds all of the `words`, without regard to capitals and marks."""
    wanted = folded(words).split()

    def holds(text: str) -> bool:
        low = folded(text)
        return all(word in low for word in wanted)

    return holds


__all__ = ["Answers", "looks_for", "short"]
