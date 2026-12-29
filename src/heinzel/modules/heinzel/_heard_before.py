"""What was read in a chat before one of its questions was written, for the card's own warning (ADR 0194).

“This may hold a stranger's words” above every card warned of nothing. So hz names where such words could have come
from, by its own records and in its own words: never a name, an address or a title. Where the records can't tell all of
it, the card says it in general; it never says nothing because hz doesn't know.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._data_journal",
]

from collections.abc import Iterable, Sequence
from itertools import takewhile
from typing import Final

from heinzel import SessionEvent
from heinzel.modules.heinzel._came_through import came_through
from heinzel.modules.heinzel._connected_heard import FROM_FILES
from heinzel.modules.heinzel._data_journal import READ, STRANGER, place_in
from heinzel.modules.heinzel._job_models import Heard, HeinzelAsk

_HEARD: Final = "heard"
"""An answer or a note that may repeat what was read before: it says that there was something, never what."""
_READ: Final[dict[str, Heard]] = {
    "work-items": "work-items",
    "mail": "mail",
    "calendar": "calendar",
    "documents": "documents",
    "messages": "messages",
}
_OUTSIDE: Final[dict[str, Heard]] = {
    FROM_FILES: "files",
    "web": "web",
    "heinzel": "heinzel",
    "server": "server",
    "plugin": "plugin",
}


def only_choices(ask: HeinzelAsk) -> bool:
    """Whether a yes sets nothing but values from hz's own fixed lists, in which no words of anybody can stand."""
    itself = ask.other.itself if ask.other is not None else None
    return itself is not None and itself.look is not None and (itself.name, itself.role) == (None, None)


def written_elsewhere(events: Iterable[SessionEvent], ask_id: str) -> bool:
    """Whether the question `ask_id` was asked on a message its person wrote at another computer (ADR 0243)."""
    came, elsewhere = set[object](), False
    for event in events:
        if event.key == ask_id:
            break
        if event.kind == "message.accepted" and came_through(event):
            came.add(event.data.get("message_id"))
        elif event.kind == "interactive.started":
            elsewhere = event.data.get("message_id") in came
    return elsewhere


def _what(event: SessionEvent) -> str | None:
    """What a record says was read or heard; None for one that says nothing of its own.

    What a connector answered is marked as a server's words beside it; one without a name was only heard of.
    """
    if event.kind == READ and event.data.get("kind") == "place":
        return None if place_in(event) else _HEARD
    return str(event.data.get("kind" if event.kind == READ else "where")) if event.kind in {READ, STRANGER} else None


def heard_before(events: Iterable[SessionEvent], ask_id: str) -> list[Heard] | None:
    """Where the words read before the question `ask_id` came from, in their order; None when hz can't name them all.

    Before is by the place in the journal, never by a clock.
    """
    found = list[Heard]()
    marks = list[tuple[str, str, str | None]]()
    for event in events:
        if event.key == ask_id:
            break
        if (what := _what(event)) is not None:
            marks.append((event.kind, what, event.turn))
    else:
        return None  # the question is not in this journal
    for number, (kind, what, turn) in enumerate(marks):
        if what == _HEARD:
            if not any(before[0] == kind and before[1] != _HEARD for before in marks[:number]):
                return None
            continue
        # A file its person gave it is marked as a document and then as a file: it is the file.
        if (kind, what) == (READ, "documents") and marks[number + 1 : number + 2] == [(STRANGER, FROM_FILES, turn)]:
            continue
        name = (_READ if kind == READ else _OUTSIDE).get(what)
        if name is None:
            return None
        if name not in found:
            found.append(name)
    return found or None


def _heard_any(events: Iterable[SessionEvent], ask_id: str) -> bool:
    """Whether anything at all was read before it, also what hz can't name."""
    before = takewhile(lambda event: event.key != ask_id, events)
    return any(event.kind in {READ, STRANGER} for event in before)


def with_what_was_heard(ask: HeinzelAsk, events: Sequence[SessionEvent]) -> HeinzelAsk:
    """The question as its card shows it: what hz says of the words that were read before it."""
    if not ask.after_reading:
        return ask
    if only_choices(ask):
        return ask.model_copy(update={"heard": []})
    heard = heard_before(events, ask.ask_id)
    if written_elsewhere(events, ask.ask_id) and (heard or not _heard_any(events, ask.ask_id)):
        heard = [*(heard or []), "elsewhere"]
    return ask.model_copy(update={"heard": heard})
