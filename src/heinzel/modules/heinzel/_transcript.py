"""What was said in a Heinzel's chat and in the runs of its jobs, to look through by word and by time (ADR 0222).

The conversation's journal is the only record. Here it is only read: each message once, with who said it, when, in which
run, and what the turn that wrote it had read. Also what a turn is told only as a summary stands there word for word.

The words are held in memory, so that a second look costs nothing. They are read anew from the journal whenever they
don't fit it, and a message whose text is gone from the disk is gone here too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._turn_activity",
]

import hashlib
import os
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Generator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from threading import RLock
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import BaseModel, TypeAdapter

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._connected_heard import passed_on
from heinzel.modules.heinzel._data_journal import READ, place_in, turns_that_heard_a_stranger
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._rewind import gone
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.core._restart_first import RESTART_FIRST
from heinzel.services.session._session_io import child, directory, identifier, open_file

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRead

Who = Literal["person", "heinzel", "hz"]
SAID: Final = frozenset({"message.accepted", "message.replied", "agent.schedule-failed", "draft.workflow-message"})
"""The records that are messages a person sees in the chat."""
HELD: Final = 64 * 1024 * 1024
"""So many bytes of words are held for all Heinzels together; those of the one that is looked through always stay."""
LONG: Final = 4
"""A word of so many letters is also found inside another one: “choir” in “choirs”, “Chor” in “Kirchenchor”."""
BEGINS: Final = 80
"""So many letters of how a message begins are held as they were written, for the headings of a chat (ADR 0234)."""
_WIDE: Final = "\u2e80"
"""From here on a sign is a word or nearly one, as in Chinese or Japanese, and no blank stands between them."""


@dataclass(frozen=True, slots=True)
class Line:
    """One message, before its words are read."""

    event: SessionEvent
    who: Who
    run: str = ""
    """The job in whose run it was said, by its name then."""
    begins: bool = False
    """It is hz's line that a run began, and says nothing of its own."""
    private: "tuple[DataRead, ...]" = ()
    """What of the person's data its turn had read or heard: it may repeat that."""
    places: tuple[str, ...] = ()
    """The connectors among it, by their names; an empty one is a connector nobody can name any more."""
    stranger: bool = False
    """It may repeat what somebody outside wrote."""
    message: str = ""
    """The id of a message between Heinzels; empty for what stands in the Heinzel's own journal."""
    between: str = ""
    """From whom to whom such a message went."""
    words: str | None = None
    """The text of such a message; that of all others is read from the journal."""

    @property
    def place(self) -> str:
        """Where it stands, as a name that never changes and is told and written down; it says nothing about order."""
        return self.message or f"p{self.event.seq}"

    @property
    def at(self) -> datetime:
        """When it was said."""
        return self.event.ts


class _Body(BaseModel):
    """What of a message's body is looked through."""

    text: str | None = None
    attachment_ids: list[str] = []


_TEXT: Final = TypeAdapter(_Body)


def lines_of(events: Sequence[SessionEvent]) -> list[Line]:
    """Every message of a journal, the oldest first."""
    runs: dict[str | None, str] = {}
    private: dict[str | None, list[DataRead]] = {}
    places: dict[str | None, list[str]] = {}
    for event in events:
        if event.kind == STARTED and event.key:
            runs[f"message-{event.key}"] = runs[interactive_turn_id(event.key)] = str(event.data.get("title") or "")
        elif event.kind == READ and event.turn:
            private.setdefault(event.turn, []).append(kind := cast("DataRead", event.data.get("kind")))
            if kind == "place":
                places.setdefault(event.turn, []).append(place_in(event))
    strangers = turns_that_heard_a_stranger(events)
    return [_line(event, runs, private, places, strangers) for event in events if event.kind in SAID]


def _line(
    event: SessionEvent,
    runs: dict[str | None, str],
    private: "dict[str | None, list[DataRead]]",
    places: dict[str | None, list[str]],
    strangers: frozenset[str],
) -> Line:
    if event.kind == "message.accepted":
        run = runs.get(event.key)
        if run is not None:
            return Line(event, "hz", run, begins=True)
        return Line(event, "hz" if event.data.get("origin") == "daemon" else "person", stranger=passed_on(event))
    if event.kind != "message.replied":
        return Line(event, "hz")
    turn = event.turn or event.key
    kinds, its = tuple(dict.fromkeys(private.get(turn, ()))), tuple(dict.fromkeys(places.get(turn, ())))
    return Line(event, "heinzel", runs.get(turn, ""), private=kinds, places=its, stranger=turn in strangers)


def folded(text: str) -> str:
    """`text` as it is compared: without capitals and marks, so that “Chöre” holds “chor”."""
    low = text.casefold()
    if low.isascii():
        return low
    return "".join(each for each in unicodedata.normalize("NFKD", low) if not unicodedata.combining(each))


@dataclass(frozen=True, slots=True)
class Term:
    """One thing to look for: all of its words must stand in the same message, in any order."""

    said: str
    words: tuple[str, ...]
    alone: "tuple[re.Pattern[str], ...]"
    """The short words, which count only as words of their own: “red” is not in “shared”."""

    @classmethod
    def of(cls, said: str) -> "Term | None":
        """None when there is no letter and no number in it."""
        bare = [re.sub(r"(?:^\W+)|(?:\W+$)", "", word) for word in folded(said).split()]
        words = [word for word in bare if word]
        if not words:
            return None
        long = tuple(word for word in words if len(word) >= LONG or any(each >= _WIDE for each in word))
        short = tuple(re.compile(rf"(?<!\w){re.escape(word)}(?!\w)") for word in words if word not in long)
        return cls(" ".join(said.split()), long, short)

    def stands_in(self, text: str) -> bool:
        """Whether it is in a text that is `folded`."""
        return all(word in text for word in self.words) and all(word.search(text) for word in self.alone)

    def first_in(self, text: str) -> int:
        """Where the first of its words begins in `text` as it was written; 0 when it is nowhere."""
        low, at = list[str](), list[int]()
        for index, each in enumerate(text):
            for sign in folded(each):
                low.append(sign)
                at.append(index)
        whole = "".join(low)
        begins = [begin for word in self.words if (begin := whole.find(word)) >= 0]
        begins += [found.start() for word in self.alone if (found := word.search(whole)) is not None]
        return at[min(begins)] if begins else 0

    def spans_in(self, text: str) -> list[tuple[int, int]]:
        """Where its words stand in `text` as it was written, from which letter up to which, none over another."""
        low, at = list[str](), list[int]()
        for index, each in enumerate(text):
            for sign in folded(each):
                low.append(sign)
                at.append(index)
        whole = "".join(low)
        every = [re.compile(re.escape(word)) for word in self.words] + list(self.alone)
        found = sorted((at[it.start()], at[it.end() - 1] + 1) for word in every for it in word.finditer(whole))
        spans = list[tuple[int, int]]()
        for begin, end in found:
            if spans and begin <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
            else:
                spans.append((begin, end))
        return spans


@dataclass(slots=True)
class _Words:
    """The folded words of one Heinzel's messages, by their places, and up to where its journal was read."""

    texts: dict[int, str] = field(default_factory=dict[int, str])
    bodies: dict[int, tuple[str, str]] = field(default_factory=dict[int, tuple[str, str]])
    """In which store and body each text stands."""
    begins: dict[int, str] = field(default_factory=dict[int, str])
    """How each message begins, as it was written."""
    files: set[int] = field(default_factory=set[int])
    """The messages that files, photos or folders went along with."""
    folders: dict[str, Any] = field(default_factory=dict[str, Any])
    """How the folder of the bodies of each store looked: another look means that some may be gone."""
    high: int = 0
    last: str | None = None
    size: int = 0

    def drop(self, place: int) -> None:
        self.size -= len(self.texts.pop(place, "")) + len(self.begins.pop(place, ""))
        self.bodies.pop(place, None)
        self.files.discard(place)


_LOCK = RLock()
_HELD: OrderedDict[tuple[str, str, str], _Words] = OrderedDict()


def forget() -> None:
    """Drop all words; the next look reads them anew from the journals."""
    with _LOCK:
        _HELD.clear()


class Transcript:
    """The messages of one Heinzel."""

    def __init__(self, crud: "SessionCrud", session: str, *, before: str | None = None) -> None:
        """`before`: a turn of this chat; what was said from the message it answers on is left out.

        Raises:
            HeinzelError: If the journal is damaged or belongs to somebody else.
        """
        self._crud, self._session = crud, session
        self._journal = crud.repository.control_read(session)
        events = self._journal.events
        end = next((e.seq for e in events if _asks(e, before)), None) if before is not None else None
        out = gone(events)
        self.lines = [
            line for line in lines_of(events) if line.event.seq not in out and (end is None or line.event.seq < end)
        ]
        """Every message that counts, the oldest first."""

    def with_messages(self, messages: Sequence[Line]) -> None:
        """Put what the Heinzels wrote to each other between what was said in the chat, by their time."""
        if messages:
            self.lines = sorted([*self.lines, *messages], key=lambda line: line.at)  # equal times stay in their order

    def text(self, line: Line) -> str | None:
        """What was said; None when it is no longer kept."""
        if line.message:
            return line.words
        message = self._crud.read_message(self._session, line.event)
        return None if message.status == "expired" else message.text

    def with_words(self, lines: Iterable[Line], terms: Sequence[Term]) -> list[Line]:
        """Those of `lines` that hold one of the `terms`."""
        words = self._words().texts

        def said(line: Line) -> str | None:
            return folded(line.words) if line.words is not None else words.get(line.event.seq)

        return [
            line for line in lines if (text := said(line)) is not None and any(term.stands_in(text) for term in terms)
        ]

    def gone(self) -> int:
        """How many messages are no longer kept, so nobody can find anything in them."""
        words = self._words().texts
        its = [line for line in self.lines if not line.message]
        return sum(line.event.seq not in words for line in its if "body_id" in line.event.data)

    def begins(self) -> dict[int, str]:
        """How each message begins, by its number in the journal; one that is no longer kept is not in it."""
        return self._words().begins

    def with_files(self, lines: Iterable[Line]) -> list[Line]:
        """Those of `lines` that files, photos or folders went along with."""
        files = self._words().files
        return [line for line in lines if not line.message and line.event.seq in files]

    def _words(self) -> _Words:
        """The words by their places, read from the journal as far as they are not held yet; a copy of its own."""
        repository = self._crud.repository
        key = (repository.search_storage_id, repository.principal_id, self._session)
        events, hashes = self._journal.events, self._journal.hashes
        with _LOCK:
            held = _HELD.pop(key, None)
            if held is None or held.high > len(events) or (held.high and hashes[held.high - 1] != held.last):
                held = _Words()
            self._drop_what_is_gone(held)
            self._read_on(held, [event for event in events[held.high :] if event.kind in SAID])
            held.high, held.last = len(events), hashes[-1] if hashes else None
            _HELD[key] = held
            while len(_HELD) > 1 and sum(each.size for each in _HELD.values()) > HELD:
                _HELD.popitem(last=False)
            return _Words(dict(held.texts), begins=dict(held.begins), files=set(held.files))

    def _drop_what_is_gone(self, held: _Words) -> None:
        for source in {source for source, _ in held.bodies.values()}:
            looks, there = self._crud.repository.search_body_inventory(
                self._session, source, known=held.folders.get(source)
            )
            held.folders[source] = looks
            if there is not None:
                for place in [at for at, (its, body) in held.bodies.items() if its == source and body not in there]:
                    held.drop(place)

    def _read_on(self, held: _Words, events: Sequence[SessionEvent]) -> None:
        by_source: dict[str, list[SessionEvent]] = {}
        for event in events:
            if (source := event.data.get("source")) in {"main", "control"} and "body_id" in event.data:
                by_source.setdefault(str(source), []).append(event)
        for source, its in by_source.items():
            root = _root(self._crud, source)
            for event, said in _texts(root, self._session, its):
                text, begins = folded(said.text or ""), _begin(said.text or "")
                held.texts[event.seq], held.bodies[event.seq] = text, (source, str(event.data["body_id"]))
                held.size += len(text) + len(begins)
                held.begins[event.seq] = begins
                if said.attachment_ids:
                    held.files.add(event.seq)


def _nothing(_before: "dict[str, JsonValue]", _event: SessionEvent) -> "dict[str, JsonValue]":
    return {}


def _root(crud: "SessionCrud", source: str) -> "Path":
    """Where the bodies of one store are. The owner was checked with the journal; again for each body takes a minute.

    Raises:
        HeinzelError: If this process still holds the classes of an hz from before.
    """
    if not hasattr(crud.repository, "owner_store"):
        raise HeinzelError(RESTART_FIRST)
    return crud.repository.owner_store(source, _nothing, "bodies-only").root


def _asks(event: SessionEvent, turn: str) -> bool:
    asked = event.data.get("message_id")
    return event.kind == "message.accepted" and isinstance(asked, str) and interactive_turn_id(asked) == turn


def _texts(root: "Path", session: str, events: Iterable[SessionEvent]) -> Generator[tuple[SessionEvent, _Body]]:
    """What is looked through of each message whose body is still there, and is the one its record names.

    Yields:
        The record of the message, and what it holds.

    Raises:
        HeinzelError: If the folder is not private to its owner.
    """
    try:
        with directory(root) as top, child(top, session) as folder, child(folder, "turns") as turns:
            for event in events:
                raw = _raw(turns, str(event.data["body_id"]))
                if raw is None or hashlib.sha256(raw).hexdigest() != event.data.get("body_hash"):
                    continue
                if (said := _TEXT.validate_json(raw)).text is not None:
                    yield event, said
    except FileNotFoundError:
        return


def _begin(text: str) -> str:
    """The first words of `text`, on one line and without a word cut in half."""
    line = " ".join(text[: 4 * BEGINS].split())
    if len(line) <= BEGINS:
        return line
    return line[: line.rfind(" ", BEGINS // 2, BEGINS) if " " in line[BEGINS // 2 : BEGINS] else BEGINS] + "…"


def _raw(folder: int, body: str) -> bytes | None:
    try:
        descriptor = open_file(folder, f"{identifier(body)}.jsonl", os.O_RDONLY)
    except (FileNotFoundError, HeinzelError):
        return None
    with os.fdopen(descriptor, "rb") as handle:
        return handle.read()
