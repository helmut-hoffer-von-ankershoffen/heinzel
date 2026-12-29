"""What hz tells the model when its person pressed a button on a card about their data or the web (ADR 0193, 0213).

A press goes on with the talk as a message in the person's words, and a model is told that words are no yes. So it
twice asked for the press it had. This line says that there was one. It comes from hz's own record of the press for the
turn of exactly this message, never from what the message says or how it is called: the same words typed have no such
record. It gives no right: each tool looks for the right itself. Nothing a stranger may have written stands in it, so
not the words of a search and not an address.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._data_hour",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._two_places",
]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel import _data_journal as data
from heinzel.modules.heinzel import _search_journal as search
from heinzel.modules.heinzel._data_hour import clock_words, until
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._two_places import differ_at
from heinzel.spec._private_data import DATA_KINDS

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

PRESSED: Final = "Your person has just pressed "
"""How the line begins; the instructions name it (`_data_rights.INSTRUCTIONS`)."""
_GO_ON: Final = "Do what they had asked; don't ask for a press again in this answer."
_WITHOUT: Final = "Answer without it, and don't ask for a press again in this answer."
_FOR_NOW: Final = {"always": ", and always from now on", "once": ", for this answer"}
_YES: Final = frozenset({"always", "hour", "once", "yes"})
_THE_WEB: Final = {
    "search": "you may search the web now for exactly the words in their message",
    "page": "you may open exactly the address in their message now",
    "pages": "you may search again now for exactly the words in their message and open the pages you need",
    "pictures": "you may look for exactly the pictures in their message now: call web_pictures with the same list",
}
_OF_THE_WEB: Final = "you may do now what their message names"


def press_told(crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", message: str) -> str:
    """The line for the message with this id; empty when hz wrote down no press for it."""
    accepted = next((e.seq for e in events if e.kind == "message.accepted" and e.key == f"message-{message}"), None)
    if accepted is None:
        return ""
    turn = interactive_turn_id(message)
    pressed = [e for e in events if e.kind in {data.ANSWERED, search.ANSWERED} and e.turn == turn and e.seq < accepted]
    yes = [_yes_to(crud, session, turn, each) for each in pressed if each.data.get("answer") in _YES]
    no = [_no_to(each) for each in pressed if each.data.get("answer") == "no"]
    said = [f"{PRESSED}{word} on hz's card: {'; '.join(whats)}." for word, whats in (("Yes", yes), ("No", no)) if whats]
    return " ".join([*said, _GO_ON if yes else _WITHOUT]) if said else ""


def _what(event: "SessionEvent") -> str:
    return next((data.WORDS[known] for known in DATA_KINDS if known == event.data.get("kind")), "data")


def _yes_to(crud: "SessionCrud", session: str, turn: str, event: "SessionEvent") -> str:
    if event.kind == search.ANSWERED:
        card = search.approved(crud, session, turn)
        return _THE_WEB[card.kind] if card is not None else _OF_THE_WEB
    answer, ends = event.data.get("answer"), until(event.data)
    whose = " on their clock" if ends is not None and differ_at(ends) is not None else ""
    how_long = f", in this chat until {clock_words(ends)}{whose}" if answer == "hour" and ends is not None else ""
    return f"you may read their {_what(event)} now{how_long or _FOR_NOW.get(str(answer), '')}"


def _no_to(event: "SessionEvent") -> str:
    return "don't do that in the web" if event.kind == search.ANSWERED else f"don't read their {_what(event)}"


__all__ = ["PRESSED", "press_told"]
