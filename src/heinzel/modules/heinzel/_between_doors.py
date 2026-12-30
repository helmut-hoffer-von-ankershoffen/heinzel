"""What another workspace can ask of this one, and nothing else (ADR 0219).

Nine doors, each by its name. What is asked is read only after its signature fits a connection the person made, its
time is now and its nonce is new. An answer is signed too. What isn't signed gets one and the same refusal, whatever is
wrong with it: which connections there are is nobody's business.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_lets",
    "heinzel.modules.heinzel._this_workspace",
]

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from http import HTTPStatus
from typing import TYPE_CHECKING, Final, Protocol

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, __version__
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import place
from heinzel.modules.heinzel._between_keys import (
    CONNECTION,
    NONCE,
    SIGNATURE,
    TIMESTAMP,
    Keys,
    Signer,
    proves,
    request_fits,
    sign_answer,
)
from heinzel.modules.heinzel._between_lets import lets_chats
from heinzel.modules.heinzel._between_models import (
    MOST_ANSWER,
    MOST_BODY,
    Connect,
    Hello,
    NoteName,
    NoteNames,
    NoteText,
    NoteTexts,
    Nothing,
    Person,
    Record,
    Shares,
    Taken,
    WantNotes,
    Who,
    Wire,
)
from heinzel.modules.heinzel._between_skills import LinkedSkills, SkillPart, SkillStates, WantSkill
from heinzel.modules.heinzel._between_store import Connection, Store
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_places import DOOR as PLACES
from heinzel.modules.heinzel._move_places import PlacesAsk, PlacesWord
from heinzel.modules.heinzel._this_workspace import as_folder
from heinzel.modules.heinzel._workspace_known import KnownFacts
from heinzel.spec._between import DoorAnswer

if TYPE_CHECKING:
    from heinzel.modules.heinzel._between_models import Behind
    from heinzel.modules.heinzel._move_between import Moving

_EVENTS = get_logger("heinzel.between")
WINDOW: Final = 300.0
"""How far the time of a request may be from the clock here, either way."""
ANSWER_PRESS: Final = 86_400.0
"""How long the press at the side that made the code may take after the code was used."""
MOST_WRONG: Final = 5
"""Wrong proofs before a code ends."""
_ROOM: Final = MOST_ANSWER * 3 // 4
"""Bytes of notes in one answer; what has no room is asked for again."""
_FORMS: Final = {
    CONNECTION: re.compile(r"^ws-[0-9a-f]{32}$"),
    TIMESTAMP: re.compile(r"^[0-9]{1,12}$"),
    NONCE: re.compile(r"^[A-Za-z0-9_-]{22,64}$"),
    SIGNATURE: re.compile(r"^[A-Za-z0-9_-]{86}$"),
}
REFUSED: Final = "Refused"
STILL_WAITS: Final = "This connection still waits for a press"
CLOCKS: Final = "The clocks of the two computers differ by more than five minutes"
NOT_SHARED: Final = "The skills are not shared with this workspace"
TOO_MANY: Final = "Too many requests; it goes on in a few minutes"
_LOG_EVERY: Final = 60.0


class Inside(Protocol):
    """What the doors may see of this workspace. There is no more to it, so there is no more to get."""

    @property
    def name(self) -> str:
        """What this workspace is called."""
        ...

    @property
    def known(self) -> KnownFacts:
        """How this workspace is."""
        ...

    def people(self, connection: Connection) -> list[Person]:
        """The Heinzels this connection may know of."""
        ...

    def nameless(self, connection: Connection) -> list[str]:
        """The ids of those among them whose names were written after a read."""
        ...

    def notes(self, connection: Connection) -> dict[str, NoteName]:
        """The notes this connection shares, by path.

        Raises:
            HeinzelError: If they can't be read now; that is not the same as none.
        """
        ...

    def all_notes(self, connection: Connection) -> str | None:
        """The same in one hash; None when they can't be read now."""
        ...

    def text(self, note: NoteName) -> str | None:
        """What stands in one of them."""
        ...

    def take(self, connection: Connection, record: Record) -> Taken:
        """Keep a record, once for each id."""
        ...

    def lets_move(self, connection: Connection) -> bool:
        """Whether a Heinzel can move here from there."""
        ...

    def move(self, connection: Connection, asked: MoveAsk) -> MoveWord:
        """What this workspace says about a Heinzel that moves."""
        ...

    @property
    def moves(self) -> "Moving | None":
        """The Heinzels that move, for the places that go with them."""
        ...

    def visited(self, connection: Connection, hello: Hello) -> None:
        """This workspace was heard, with what its notes and skills are now. Returns at once."""
        ...

    def behind(self, connection: Connection) -> "list[Behind]":
        """The other Macs that get the skills of this one."""
        ...

    @property
    def skills(self) -> LinkedSkills:
        """The skills, for each connection that shares them."""
        ...

    def ended(self, connection: Connection) -> None:
        """The other side cut the connection."""
        ...


class _Why(StrEnum):
    """Why somebody was turned away: for the log, never for them."""

    MALFORMED = "malformed"
    UNKNOWN = "unknown connection"
    SIGNATURE = "signature"
    NO_KEY = "no key"
    REPLAY = "replay"
    NO_CODE = "no open code"
    BAD_CODE = "malformed code"
    WRONG_CODE = "wrong code"


class _TurnedAwayError(Exception):
    """Not signed as it has to be."""

    def __init__(self, why: _Why) -> None:
        super().__init__(why.value)


class _SaidNoError(Exception):
    """A no to a workspace that is connected, in words it can show."""

    def __init__(self, status: HTTPStatus, why: str) -> None:
        super().__init__(why)
        self.status, self.why = status, why


def _well_formed(headers: Mapping[str, str]) -> None:
    """Look at the signed headers before anything is looked up with them.

    Raises:
        _TurnedAwayError: If one is missing or is not what hz sends.
    """
    if any(form.fullmatch(headers.get(name, "")) is None for name, form in _FORMS.items()):
        raise _TurnedAwayError(_Why.MALFORMED)


def _json(value: JsonValue) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _shared[T](told: T | None) -> T:
    """What the person shares.

    Raises:
        _SaidNoError: If they don't share it.
    """
    if told is None:
        raise _SaidNoError(HTTPStatus.FORBIDDEN, NOT_SHARED)
    return told


def narrower(one: Shares, other: Shares) -> Shares:
    """What both sides agreed to."""
    return "everything" if one == other == "everything" else "handed-over"


class _Log:
    """One line for each reason and minute, however often somebody knocks."""

    def __init__(self) -> None:
        self._lock, self._last = threading.Lock(), dict[str, float]()

    def turned_away(self, reason: str) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last.get(reason, -_LOG_EVERY) < _LOG_EVERY:
                return
            self._last[reason] = now
        log_event(_EVENTS, "between.refused", level=logging.WARNING, problem=reason)


class Doors:
    """The ten doors."""

    def __init__(self, store: Store, keys: Keys, inside: Inside, clock: Callable[[], float] = time.time) -> None:
        """Keep what they check with."""
        self._store, self._keys, self._inside, self._clock = store, keys, inside, clock
        self._log = _Log()
        self._doors: dict[str, Callable[[Connection, bytes], Wire]] = {
            "who": self._who,
            "message": self._message,
            "notes": self._notes,
            "note": self._note,
            "move": self._move,
            PLACES: self._places,
            "skills": self._skills,
            "skill": self._skill,
            "cut": self._cut,
        }

    def has(self, door: str) -> bool:
        """Whether there is such a door now: without a connection or an open code there is none at all."""
        return (door == "connect" or door in self._doors) and self._store.begun and bool(self._store.connections())

    def knock(self, door: str, headers: Mapping[str, str], body: bytes) -> DoorAnswer:
        """Answer one request; `headers` by their names in lower case."""
        try:
            if not self.has(door):
                return DoorAnswer(HTTPStatus.NOT_FOUND, _json({"error": "Not found"}))
            _well_formed(headers)
            return self._connect(headers, body) if door == "connect" else self._known(door, headers, body)
        except _TurnedAwayError as refused:
            self._log.turned_away(str(refused))
            return DoorAnswer(HTTPStatus.UNAUTHORIZED, _json({"error": REFUSED}))
        except Exception as exc:  # noqa: BLE001 - fail closed: what can't be checked is not answered
            self._log.turned_away(type(exc).__name__)
            return DoorAnswer(HTTPStatus.SERVICE_UNAVAILABLE, _json({"error": "Not now"}))

    # Whoever is connected ---------------------------------------------------------------------------------------------

    def _signer(self, door: str, headers: Mapping[str, str], body: bytes) -> tuple[Connection, Signer]:
        """The connection that signed a request, and the key its answer is signed with.

        Raises:
            _TurnedAwayError: If it is not signed with the key of one.
        """
        connection = self._store.connection(headers[CONNECTION])
        if connection is None or not connection.peer_key or connection.state == "ended":
            raise _TurnedAwayError(_Why.UNKNOWN)
        if connection.until is not None and connection.until < self._clock():
            raise _TurnedAwayError(_Why.UNKNOWN)  # the press that was missing never came
        if not request_fits(connection.peer_key, headers, door, body):
            raise _TurnedAwayError(_Why.SIGNATURE)
        if (key := self._keys.get(connection.id)) is None:
            raise _TurnedAwayError(_Why.NO_KEY)
        return connection, key

    def visitor(self, door: str, headers: Mapping[str, str], body: bytes) -> tuple[Connection, Signer] | DoorAnswer:
        """Who knocks at a door that answers by itself, once it is sure who that is; else what goes back at once."""
        try:
            _well_formed(headers)
            connection, key = self._signer(door, headers, body)
            try:
                self._let_in(connection, door, headers)
            except _SaidNoError as no:
                return self._signed(key, headers, door, no.status, _json({"error": no.why}))
        except _TurnedAwayError as refused:
            self._log.turned_away(str(refused))
            return DoorAnswer(HTTPStatus.UNAUTHORIZED, _json({"error": REFUSED}))
        except Exception as exc:  # noqa: BLE001 - fail closed: what can't be checked is not answered
            self._log.turned_away(type(exc).__name__)
            return DoorAnswer(HTTPStatus.SERVICE_UNAVAILABLE, _json({"error": "Not now"}))
        return connection, key

    def no(self, key: Signer, headers: Mapping[str, str], door: str, status: HTTPStatus, why: str) -> DoorAnswer:
        """A signed no to somebody who was let in."""
        return self._signed(key, headers, door, status, _json({"error": why}))

    def _known(self, door: str, headers: Mapping[str, str], body: bytes) -> DoorAnswer:
        connection, key = self._signer(door, headers, body)
        try:
            self._let_in(connection, door, headers)
            told, status = _json(self._doors[door](connection, body).model_dump(mode="json")), HTTPStatus.OK
        except _SaidNoError as no:
            told, status = _json({"error": no.why}), no.status
        except ValidationError:
            told, status = _json({"error": "This can't be read", "hz": __version__}), HTTPStatus.UNPROCESSABLE_ENTITY
        except HeinzelError:
            told, status = _json({"error": "Not now"}), HTTPStatus.SERVICE_UNAVAILABLE
        return self._signed(key, headers, door, status, told)

    @staticmethod
    def _signed(key: Signer, headers: Mapping[str, str], door: str, status: HTTPStatus, told: bytes) -> DoorAnswer:
        signature = sign_answer(key, headers[CONNECTION], door, headers[NONCE], status, told)
        return DoorAnswer(status, told, signature)

    def _let_in(self, connection: Connection, door: str, headers: Mapping[str, str]) -> None:
        """Let a signed request count now, and once.

        Raises:
            _SaidNoError: If its time is not now, there are too many, or a press is missing for this door.
            _TurnedAwayError: If it was here before.
        """
        now, stamp = self._clock(), int(headers[TIMESTAMP])
        if abs(now - stamp) > WINDOW:
            raise _SaidNoError(HTTPStatus.CONFLICT, CLOCKS)
        new = self._store.claim(connection.id, headers[NONCE], stamp + WINDOW + 1, now)
        if new is None:
            raise _SaidNoError(HTTPStatus.TOO_MANY_REQUESTS, TOO_MANY)
        if not new:
            raise _TurnedAwayError(_Why.REPLAY)
        self._store.heard(connection.id, now)
        if not connection.joined and door not in {"who", "cut"}:
            raise _SaidNoError(HTTPStatus.FORBIDDEN, STILL_WAITS)

    def _who(self, connection: Connection, body: bytes) -> Who:
        hello = Hello.model_validate_json(body)
        if connection.state == "asked" and hello.state == "joined":
            self._store.change(connection.id, "asked", state="joined", until=None)
        now = self._store.connection(connection.id) or connection
        if not now.joined:
            return Who(name=self._inside.name, state="waits", shares=now.shares)
        self._store.set_chats(now.id, there=hello.chats)
        self._inside.visited(now, hello)
        return Who(
            name=self._inside.name,
            state="joined",
            shares=now.shares,
            people=self._inside.people(now),
            nameless=self._inside.nameless(now),
            notes=self._inside.all_notes(now),
            hz=__version__,
            facts=self._inside.known.told_to(now),
            chats=lets_chats(now, self._store.chats(now.id)),
            moves=self._inside.lets_move(now),
            places=self._inside.moves.takes_places() if self._inside.moves is not None else "",
            skills=self._inside.skills.digest(now),
            behind=self._inside.behind(now),
        )

    def _message(self, connection: Connection, body: bytes) -> Taken:
        return self._inside.take(connection, Record.model_validate_json(body))

    def _notes(self, connection: Connection, body: bytes) -> NoteNames:
        Nothing.model_validate_json(body)
        return NoteNames(notes=list(self._inside.notes(connection).values()))

    def _note(self, connection: Connection, body: bytes) -> NoteTexts:
        """Only what this connection shares now, whatever hashes somebody knows."""
        wanted = {*WantNotes.model_validate_json(body).want}
        found, room = list[NoteText](), _ROOM
        for note in self._inside.notes(connection).values():
            if note.sha256 not in wanted or (text := self._inside.text(note)) is None:
                continue
            size = len(json.dumps(text, ensure_ascii=False).encode()) + 100
            if found and size > room:
                break
            wanted.discard(note.sha256)
            found.append(NoteText(sha256=note.sha256, text=text))
            room -= size
        return NoteTexts(notes=found)

    def _move(self, connection: Connection, body: bytes) -> MoveWord:
        """A Heinzel moves to here or from here; only between two that share everything."""
        return self._inside.move(connection, MoveAsk.model_validate_json(body))

    def _places(self, connection: Connection, body: bytes) -> PlacesWord:
        """The places that the triggers of a Heinzel use that came from there; it is read only for one that did."""
        asked = PlacesAsk.model_validate_json(body)
        return self._inside.moves.take_places(connection, asked) if self._inside.moves is not None else PlacesWord()

    def _skills(self, connection: Connection, body: bytes) -> SkillStates:
        Nothing.model_validate_json(body)
        return _shared(self._inside.skills.states(connection))

    def _skill(self, connection: Connection, body: bytes) -> SkillPart:
        return _shared(self._inside.skills.part(connection, WantSkill.model_validate_json(body)))

    def _cut(self, connection: Connection, body: bytes) -> Nothing:
        Nothing.model_validate_json(body)
        self._inside.ended(connection)
        return Nothing()

    # Whoever has the code ---------------------------------------------------------------------------------------------

    def _connect(self, headers: Mapping[str, str], body: bytes) -> DoorAnswer:
        """Somebody used the code: from now on it waits for the press here.

        Raises:
            _TurnedAwayError: If there is no such code open, or this is not who has it.
        """
        connection, now = self._store.connection(headers[CONNECTION]), self._clock()
        if connection is None or connection.state != "invited" or (connection.until or 0) < now:
            raise _TurnedAwayError(_Why.NO_CODE)
        try:
            asks = Connect.model_validate_json(body)
            place(asks.address)
            name = as_folder(asks.name)
        except (ValidationError, HeinzelError):
            self._store.wrong_proof(connection.id, MOST_WRONG)
            raise _TurnedAwayError(_Why.BAD_CODE) from None
        told: Sequence[str] = (asks.key, asks.name, asks.address, asks.shares)
        if not (
            name
            and proves(connection.code_key, asks.proof, connection.id, *told)
            and request_fits(asks.key, headers, "connect", body)
        ):
            self._store.wrong_proof(connection.id, MOST_WRONG)
            raise _TurnedAwayError(_Why.WRONG_CODE)
        if (key := self._keys.get(connection.id)) is None:
            raise _TurnedAwayError(_Why.NO_KEY)
        used = self._store.change(
            connection.id,
            "invited",
            state="asks",
            name=name,
            address=asks.address,
            shares=narrower(connection.shares, asks.shares),
            peer_key=asks.key,
            code_key="",
            until=now + ANSWER_PRESS,
            heard=now,
            there=1,
        )
        if not used:
            raise _TurnedAwayError(_Why.NO_CODE)
        said = Who(name=self._inside.name, state="waits", shares=narrower(connection.shares, asks.shares))
        return self._signed(key, headers, "connect", HTTPStatus.OK, _json(said.model_dump(mode="json")))


__all__ = ["ANSWER_PRESS", "MOST_BODY", "WINDOW", "Doors", "Inside", "narrower"]
