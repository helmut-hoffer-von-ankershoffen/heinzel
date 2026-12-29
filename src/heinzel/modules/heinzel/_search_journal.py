"""What a Heinzel searched for in the web, and what it asks to search for, as the journal has it (ADR 0213).

The words stand in private texts beside the journal, like a message; a record names only the turn. A question has the
exact words, the press answers it, and the answer holds in the one turn hz begins with it: there hz searches for these
words, whatever a model says they were.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._step_kinds",
    "heinzel.modules.heinzel._turn_activity",
]

import hashlib
import secrets
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._data_journal import note_stranger, questions
from heinzel.modules.heinzel._rewind import said_still
from heinzel.modules.heinzel._search_models import Kind, PageRead, Searched, SearchQuestion
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._step_kinds import of_this_call
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from pydantic import JsonValue

ASKED: Final = "search.asked"
"""The person was asked whether these words may be searched for; the turn could tell something private with them."""
ANSWERED: Final = "search.answered"
"""The person pressed an answer; `turn` is the one hz begins with their press."""
DONE: Final = "search.done"
"""A turn searched, or tried to."""
READ: Final = "web.read"
"""A turn opened an address, or tried to."""
_YES: Final = {
    "search": "Yes, search the web for “{words}”.",
    "page": "Yes, open {words}.",
    "pages": "Yes, search again for “{words}” and open the pages you need.",
    "pictures": "Yes, show me these pictures:\n{words}",
}
_NO: Final = {
    "search": "No, please don't search the web for that.",
    "page": "No, please don't open that page.",
    "pages": "No, please don't open those pages.",
    "pictures": "No, please don't look for those pictures.",
}
BY_PRESS: Final = "message-search-answer-"
"""How the key of a message begins that hz wrote for such a press: its words are the Heinzel's, never the person's."""

_OPEN_FOR: Final = timedelta(days=1)
"""How long a card waits for the person."""

Answer = Literal["yes", "no"]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def question_id(turn: str) -> str:
    """The one search `turn` can ask for."""
    return f"search-{_digest(turn)}"


def follow_up_id(turn: str) -> str:
    """The request that carries the answer back into the conversation."""
    return f"search-answer-{_digest(turn)}"


def note_asked(  # noqa: PLR0913, PLR0917 - whose turn, and what stands on the card
    crud: SessionCrud, session: str, turn: str, words: str, goes_to: str, kind: Kind = "search"
) -> bool:
    """Ask the person whether `turn` may do `kind` with exactly `words`; False when it has asked already."""
    key = question_id(turn)
    with crud.repository.control_writer(session) as writer:
        if any(event.key == key and event.kind == ASKED for event in crud.repository.control_read(session).events):
            return False
        asked: dict[str, JsonValue] = {"words": words, "goes_to": goes_to}
        body = immutable_body(writer, "search", asked if kind == "search" else asked | {"kind": kind}, control=True)
        writer.append(ASKED, key=key, turn=turn, data=body.model_dump(mode="json") | of_this_call())
    return True


def note_page(crud: SessionCrud, session: str, turn: str, number: str, page: PageRead) -> None:
    """Write down that `turn` opened an address; nothing that stands there is among it."""
    with crud.repository.control_writer(session) as writer:
        body = immutable_body(writer, "search", page.model_dump(mode="json"), control=True)
        writer.append(READ, key=f"web-read-{_digest(f'{turn}:{number}')}", turn=turn, data=body.model_dump(mode="json"))


def note_done(crud: SessionCrud, session: str, turn: str, number: str, searched: Searched) -> None:
    """Write down how the search `number` of `turn` stands now: once it is over, and with each page opened from it.

    Nothing it found is among what is written: the services forbid to keep it (ADR 0226). From then on the turn holds a
    stranger's words, so what it wants to change about itself waits for the person.
    """
    with crud.repository.control_writer(session) as writer:
        body = immutable_body(writer, "search", searched.model_dump(mode="json"), control=True)
        key = f"search-done-{_digest(f'{turn}:{number}:{searched.read}')}"
        writer.append(DONE, key=key, turn=turn, data={**body.model_dump(mode="json"), "number": number})
    note_stranger(crud.repository, session, turn, "web")


def _still_open(events: Sequence[SessionEvent], asked: SessionEvent) -> bool:
    """Whether the turn that asked has its answer, for a day; what the person writes since then closes nothing.

    An answer its person went back from is none any more: the Heinzel no longer knows what it asked.
    """
    answered = any(event.kind == "message.replied" and event.key == asked.turn for event in said_still(events))
    return answered and datetime.now(UTC) - asked.ts < _OPEN_FOR


def waiting(events: Sequence[SessionEvent]) -> SessionEvent | None:
    """The search or the page the person can answer now: the newest one, for a day, also when they wrote on since.

    A question about their data from the same turn comes first: its answer goes on by itself, and the search is asked
    for again when it is still needed.
    """
    if is_retired(list(events)):
        return None
    asked = next((event for event in reversed(events) if event.kind == ASKED), None)
    if asked is None or asked.turn is None or any(e.kind == ANSWERED and e.key == asked.key for e in events):
        return None
    if any(question.turn == asked.turn for question in questions(events)):
        return None
    return asked if _still_open(events, asked) else None


def _question(crud: SessionCrud, session: str, asked: SessionEvent) -> SearchQuestion | None:
    try:
        body = _fields(crud.read_body(session, asked))
        return SearchQuestion.model_validate({**body, "id": asked.key, "asked_at": asked.ts})
    except (ValidationError, FileNotFoundError):  # an old one is not kept for ever
        return None


def _fields(body: "JsonValue") -> "dict[str, JsonValue]":
    return body if isinstance(body, dict) else {}


def open_question(crud: SessionCrud, session: str) -> SearchQuestion | None:
    """The search that waits for the person, if one does."""
    asked = waiting(crud.repository.control_read(session).events)
    return _question(crud, session, asked) if asked is not None else None


def approved(crud: SessionCrud, session: str, turn: str) -> SearchQuestion | None:
    """The card whose words the person's press allows `turn` to search for; None when it answers no such press."""
    events = crud.repository.control_read(session).events
    pressed = next((e for e in events if e.kind == ANSWERED and e.turn == turn), None)
    if pressed is None or pressed.data.get("answer") != "yes":
        return None
    asked = next((event for event in events if event.kind == ASKED and event.key == pressed.key), None)
    return _question(crud, session, asked) if asked is not None else None


def searches(crud: SessionCrud, session: str, most: int = 40) -> dict[str, list[Searched]]:
    """What each of the newest `most` turns that searched has searched for, by the turn, oldest first."""
    newest = dict[str, dict[str, SessionEvent]]()
    for event in crud.repository.control_read(session).events:
        if event.kind == DONE and event.turn is not None:
            newest.setdefault(event.turn, {})[str(event.data.get("number"))] = event
    found = dict[str, list[Searched]]()
    for turn in list(newest)[-most:]:
        for event in newest[turn].values():
            with suppress(ValidationError, FileNotFoundError):  # an old one is not kept for ever
                found.setdefault(turn, []).append(Searched.model_validate(crud.read_body(session, event)))
    return found


def pages(crud: SessionCrud, session: str, most: int = 40) -> dict[str, list[PageRead]]:
    """What each of the newest `most` turns that opened an address has opened, by the turn, oldest first."""
    found = dict[str, list[SessionEvent]]()
    for event in crud.repository.control_read(session).events:
        if event.kind == READ and event.turn is not None:
            found.setdefault(event.turn, []).append(event)
    said = dict[str, list[PageRead]]()
    for turn in list(found)[-most:]:
        for event in found[turn]:
            with suppress(ValidationError, FileNotFoundError):  # an old one is not kept for ever
                said.setdefault(turn, []).append(PageRead.model_validate(crud.read_body(session, event)))
    return said


class JournalNotes:
    """What one turn, or one of its helpers, writes down of its searches."""

    def __init__(self, crud: SessionCrud, session: str, turn: str) -> None:
        self._crud, self._session, self._turn = crud, session, turn
        self._whose = secrets.token_hex(4)  # helpers search at the same time, and each counts from one

    def ask(self, words: str, goes_to: str) -> bool:
        """Put a card with exactly these words before the person; False when this turn has one already."""
        return note_asked(self._crud, self._session, self._turn, words, goes_to)

    def done(self, number: int, searched: Searched) -> None:
        """Write one search down as it stands now."""
        note_done(self._crud, self._session, self._turn, f"{self._whose}-{number}", searched)

    def approved(self) -> SearchQuestion | None:
        """The card whose words the person's press allows this turn to search for."""
        return approved(self._crud, self._session, self._turn)


class PageNotes:
    """What one turn, or one of its helpers, writes down of the addresses it opens."""

    def __init__(self, crud: SessionCrud, session: str, turn: str) -> None:
        self._crud, self._session, self._turn = crud, session, turn

    def ask(self, address: str) -> bool:
        """Put a card with exactly this address before the person; False when this turn has one already."""
        site = urlsplit(address).hostname or ""
        return note_asked(self._crud, self._session, self._turn, address, site, "page")

    def ask_for_pages(self, words: str, goes_to: str) -> bool:
        """Put one card before the person for all pages of a search for exactly these words; False as above."""
        return note_asked(self._crud, self._session, self._turn, words, goes_to, "pages")

    def read(self, page: PageRead) -> None:
        """Write one address down."""
        note_page(self._crud, self._session, self._turn, secrets.token_hex(8), page)

    def approved(self) -> str:
        """The address the person's press allows this turn to open; empty for none."""
        card = approved(self._crud, self._session, self._turn)
        return card.words if card is not None and card.kind == "page" else ""


def press(crud: SessionCrud, session: str, question: str, answer: Answer) -> MessageRequest:
    """Keep the person's answer, and leave it in the conversation as their message.

    Both happen under one lock, as for a question about their data (`_data_journal.press`). The caller has checked that
    a person pressed.

    Raises:
        HeinzelError: If there is no such question, it has another answer already, or the conversation went on.
    """
    repository = crud.repository
    with repository.control_writer(session) as writer:
        events = repository.control_read(session).events
        asked = next((e for e in events if e.kind == ASKED and e.key == question), None)
        text = _question(crud, session, asked) if asked is not None else None
        if asked is None or asked.turn is None or text is None:
            msg = "This Heinzel asked no such question"
            raise HeinzelError(msg)
        request = follow_up_id(asked.turn)
        given = next((e.data.get("answer") for e in events if e.kind == ANSWERED and e.key == question), None)
        if given not in {None, answer}:
            msg = "This question has another answer already"
            raise HeinzelError(msg)
        if given is None:
            open_ = waiting(events)
            if open_ is None or open_.key != question:
                msg = "This question is closed by now; the Heinzel asks again when it needs to"
                raise HeinzelError(msg)
            who: dict[str, JsonValue] = {"owner": repository.principal_id, "origin": repository.authentication}
            writer.append(ANSWERED, key=question, turn=interactive_turn_id(request), data={"answer": answer, **who})
        message = MessageRequest(
            request_id=request, text=(_YES if answer == "yes" else _NO)[text.kind].format(words=text.words)
        )
        crud.accept_within(session, message, writer)
        return message
