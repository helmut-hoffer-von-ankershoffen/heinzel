"""The messages of the Heinzels between two connected workspaces (ADR 0217, ADR 0219).

The journal of the messages is the outbox: it knows every id, on both sides, and how far each one has come. What goes
over is a message without the turn it was written in, and without who else lives where. Who it is from is never taken
from what came: it is from the workspace whose key signed it. The marks go along as they are, and from a workspace that
gets only what is handed over nothing counts as the person's own word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._between_neighbours",
    "heinzel.modules.heinzel._message_journal",
]

import hashlib
import json
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Annotated, Final, Literal, Protocol, Self, override

from pydantic import AwareDatetime, Field, ValidationError, model_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel import _between_rounds, _message_journal
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_models import MOST_PEOPLE, MOST_TAGS, Record, Tag, Taken, Wire
from heinzel.modules.heinzel._between_neighbours import only_a_name
from heinzel.modules.heinzel._between_store import Connection
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import (
    MAX_TEXT,
    Address,
    HeinzelMessage,
    Mark,
    MessageChain,
    Reached,
    State,
)
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

TIMED: Final = "timed-message"
"""A separate record kind prevents an older recipient from ignoring a deadline."""
WRITTEN: Final = "message"
"""A record that is a message; its id is the message's own."""
REACHED: Final = "reached"
"""A record that says how far a message has come with one of its readers."""
DEADLINE_STOP: Final = "Delivery stopped at the deadline. The other Mac may already have received it."
GIVES_UP: Final = timedelta(days=14)
NEW: Final = timedelta(minutes=10)
"""So long what was written into a topic elsewhere is news for whoever follows it here."""
NOBODY: Final = "Nobody here can be written to under this name"
ELSEWHERE: Final = "This Heinzel lives in another workspace now; connect to that one to write to it"
UNREADABLE: Final = "This message can't be read here; update hz on both sides"
Name = Annotated[str, Field(max_length=200)]


class One(Wire):
    """A Heinzel as it is called where the message was written."""

    heinzel: SessionId
    name: Name


class Text(Wire):
    """A message on its way, or news of a note. Who of its readers lives where it goes to, and who where it is from."""

    kind: Literal["message", "update"]
    by: One | None
    """Nobody: the person changed the note, or wrote into a topic."""
    to: Annotated[list[One], Field(max_length=MOST_PEOPLE)]
    """Nobody: it stands in a topic that nobody follows there, as far as its writer knows."""
    also: Annotated[list[One], Field(max_length=MOST_PEOPLE)]
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)]
    at: AwareDatetime
    deadline: AwareDatetime | None = None
    answers: RequestId | None
    waits: bool
    chain: MessageChain
    mark: Mark | None
    topics: Annotated[list[Tag], Field(max_length=MOST_TAGS)] = Field(default_factory=list[str])
    answer_in: Tag | None = None

    @model_validator(mode="after")
    def _is_by_somebody(self) -> Self:
        if self.by is None and self.kind == "message" and not self.topics:
            msg = "A message is by a Heinzel"
            raise ValueError(msg)
        if not self.to and not (self.kind == "message" and self.topics):
            msg = "It is for somebody, or for a topic"
            raise ValueError(msg)
        return self


class Told(Wire):
    """How far a message has come."""

    message: RequestId
    heinzel: SessionId
    state: Literal["arrived", "read", "not-delivered"]
    at: AwareDatetime
    why: Annotated[str, Field(max_length=1_000)]
    over: bool


class Wakes(Protocol):
    """What wakes the readers of what has come."""

    def look(self, readers: Sequence[str]) -> object:
        """Wake each of these, if something waits for it; this returns at once."""
        ...

    def posted(self, message: HeinzelMessage) -> object:
        """The same for what came into a topic."""
        ...


def _read[T: Wire](kind: type[T], record: Record) -> T:
    """What a record says; as JSON, where a time is a text.

    Raises:
        ValidationError: If it says anything else.
    """
    return kind.model_validate_json(json.dumps(record.body))


def _one(address: Address) -> One:
    return One(heinzel=address.heinzel, name=address.name)


class MessageCargo:
    """What waits in the journal for a workspace, and what comes from there into it."""

    def __init__(self, between: Between, wakes: Callable[[], Wakes], clock: Callable[[], float] = time.time) -> None:
        """`wakes` is asked for only when something has come."""
        self._between, self._wakes, self._clock = between, wakes, clock

    @property
    def _journal(self) -> MessageJournal:
        return MessageJournal(self._between.sessions)

    # What goes there --------------------------------------------------------------------------------------------------

    def waiting(self, connection: Connection) -> list[Record]:
        """The messages for that workspace, and how far its own have come here, oldest first."""
        with self._between.as_owner(connection.id):
            journal = self._journal
            waits: dict[str, HeinzelMessage] = {}
            now = datetime.fromtimestamp(self._clock(), UTC)
            for each in journal.outbox():
                if each.deadline is not None and each.deadline <= now:
                    for reader in _open(each, connection):
                        journal.reach(each.message_id, reader.place, "not-delivered-yet", DEADLINE_STOP, over=True)
                else:
                    waits[each.message_id] = each
            carry = {each.message_id: each for each in self._to_carry(journal, connection)}
            every = sorted((waits | carry).values(), key=lambda each: each.at)
            packed = [self._packed(connection, each, topic=each.message_id in carry) for each in every]
            messages = [record for record in packed if record is not None]
            return messages + [self._told(message, reached) for message, reached in journal.to_tell_back(connection.id)]

    @staticmethod
    def _to_carry(journal: MessageJournal, connection: Connection) -> list[HeinzelMessage]:
        """What was said in the topics and is not there yet; only for the person's own workspaces."""
        return journal.to_carry(connection.id) if connection.shares == "everything" else []

    @staticmethod
    def _packed(connection: Connection, message: HeinzelMessage, *, topic: bool = False) -> Record | None:
        """A message as it goes over; None when nothing of it is for that workspace now. `topic`: it goes for that."""
        to = _open(message, connection)
        everything, kind = connection.shares == "everything", message.kind
        # What goes to all who follow a topic is for the person's own workspaces, like news of notes.
        if (
            not (to or topic)
            or not message.text
            or kind == "ended"
            or ((kind == "update" or message.topics or message.mark is not None) and not everything)
        ):
            return None
        # A workspace that gets only what is handed over hears of nobody it was not told of.
        also = [_one(each) for each in message.to if each.here] if everything else []
        text = Text(
            kind=kind,
            by=_one(message.by) if message.by is not None else None,
            to=[_one(each) for each in to],
            also=also,
            text=message.text,
            at=message.at,
            deadline=message.deadline,
            answers=message.answers,
            waits=message.waits,
            chain=message.chain,
            mark=message.mark,
            topics=message.topics,
            answer_in=message.answer_in or None if everything else None,  # no topic reaches a workspace at work
        )
        # An older hz knows neither of them.
        without = {name for name in ("topics", "answer_in", "deadline") if not getattr(text, name)}
        body = text.model_dump(mode="json", exclude=without)
        return Record(
            id=message.message_id, kind=TIMED if message.deadline else WRITTEN, made=message.at.timestamp(), body=body
        )

    @staticmethod
    def _told(message: str, reached: Reached) -> Record:
        told = Told(
            message=message,
            heinzel=reached.to.heinzel,
            state=reached.state if reached.state in ("read", "not-delivered") else "arrived",
            at=reached.at,
            why=reached.why[:1_000],
            over=reached.over,
        )
        body = told.model_dump(mode="json")
        which = hashlib.sha256(json.dumps([message, told.heinzel, told.state, told.over]).encode()).hexdigest()
        return Record(id=f"reached-{which[:40]}", kind=REACHED, made=reached.at.timestamp(), body=body)

    def took(self, connection: Connection, record: Record, taken: Taken) -> None:
        """Remember what became of it there."""
        with self._between.as_owner(connection.id):
            if record.kind == REACHED:
                told = _read(Told, record)
                to = Address(heinzel=told.heinzel)
                self._journal.told_back(
                    told.message, Reached(to=to, state=told.state, at=told.at, why=told.why, over=told.over)
                )
                return
            text, why = _read(Text, record), _reason(connection, clean_text(taken.why)[:300]) or NOBODY
            for each in text.to:
                gone = taken.fate == "refused" or each.heinzel in taken.left_out
                self._journal.reach(
                    record.id,
                    (connection.id, each.heinzel),
                    "not-delivered" if gone else "arrived",
                    f"{connection.name} says: {why}" if gone else "",
                    over=gone,
                )
            if text.topics and text.kind == "message":
                self._journal.carried(record.id, connection.id)

    def delayed(self, connection: Connection, why: str) -> None:
        """Say with each message that it waits; what has waited too long never goes."""
        if not connection.joined:
            return
        now = datetime.fromtimestamp(self._clock(), UTC)
        self._each(
            connection,
            lambda message: (
                DEADLINE_STOP
                if message.deadline is not None and now >= message.deadline
                else f"{connection.name} was not there for {GIVES_UP.days} days"
                if now - message.at > GIVES_UP
                else None
            ),
            why,
        )

    def given_up(self, connection: Connection, why: str) -> None:
        """What waits never goes: the connection is cut."""
        self._each(connection, lambda _: why, why)

    def _each(self, connection: Connection, over: Callable[[HeinzelMessage], str | None], why: str) -> None:
        """Say it with every message that waits for that workspace; `over`: why this one never goes."""
        with self._between.as_owner(connection.id):
            journal = self._journal
            for message in journal.outbox():
                never = over(message)
                for each in _open(message, connection):
                    if never is not None:
                        state: State = "not-delivered-yet" if never == DEADLINE_STOP else "not-delivered"
                        journal.reach(message.message_id, each.place, state, never, over=True)
                    else:
                        journal.reach(message.message_id, each.place, "not-delivered-yet", why)

    # What comes from there --------------------------------------------------------------------------------------------

    def take(self, connection: Connection, record: Record) -> Taken:
        """Keep it, once for each id. The caller has checked who sent it, and is nobody who could press anything."""
        try:
            if record.kind in {WRITTEN, TIMED}:
                text = _careful(_read(Text, record), record)
                if (record.kind == TIMED) != (text.deadline is not None):
                    return Taken(id=record.id, fate="refused", why=UNREADABLE)
                return self._receive(connection, record.id, text)
            if record.kind == REACHED:
                return self._reached(connection, record.id, _read(Told, record))
        except ValidationError:
            pass
        return Taken(id=record.id, fate="refused", why=UNREADABLE)

    def _receive(self, connection: Connection, message_id: str, text: Text) -> Taken:
        readers = [each for each in text.to if self._may_read(connection, each.heinzel, text.answers)]
        left_out = [each.heinzel for each in text.to if each not in readers]
        own = connection.shares == "everything"
        said_there = text.kind == "message" and bool(text.topics)
        if not readers and not (said_there and own):
            away = own and any(self._between.moved_away(each.heinzel) for each in text.to)
            return Taken(id=message_id, fate="refused", why=ELSEWHERE if away else NOBODY)

        def there(one: One) -> Address:
            name = clean_text(one.name)[:80]
            return Address(heinzel=one.heinzel, name=name, workspace=connection.id, workspace_name=connection.name)

        if text.topics and not own:
            return Taken(id=message_id, fate="refused", why=NOBODY)
        at = min(text.at, datetime.fromtimestamp(self._clock(), UTC))
        new_there = said_there and datetime.fromtimestamp(self._clock(), UTC) - at < NEW
        those = [
            *(Address(heinzel=each.heinzel, name=clean_text(each.name)[:80]) for each in readers),
            *(self._followers(text) if new_there else ()),
        ]
        message = HeinzelMessage(
            message_id=message_id,
            kind=text.kind,
            by=there(text.by) if text.by is not None else None,
            written_in=connection.id,
            to=[*those, *map(there, text.also)],
            text=text.text,
            at=at,
            answers=text.answers,
            waits=text.waits,
            deadline=text.deadline,
            # From a workspace at work nothing is the person's own word here, whatever it says.
            chain=_incoming_chain(text, own=own),
            mark=text.mark,
            topics=text.topics,
            answer_in=text.answer_in or "" if own else "",
        )
        try:
            new = self._journal.receive(message, clock=self._clock)
        except _message_journal.DeadlinePassedError:
            return Taken(id=message_id, fate="refused", why=_message_journal.EXPIRED)
        except HeinzelError:
            return Taken(id=message_id, fate="refused", why="These two have written to each other often enough for now")
        if new and said_there:
            if those or new_there:  # what a workspace brings from long ago when it is connected is no news
                self._wakes().posted(message)
        elif new:  # whoever collects what comes by a topic is not woken by this
            self._wakes().look([each.heinzel for each in readers])
        return Taken(id=message_id, fate="arrived", why=NOBODY if left_out else "", left_out=left_out)

    def _followers(self, text: Text) -> list[Address]:
        """Who follows it here and is not named: they began a moment ago, so its writer could not know."""
        named, topics = {each.heinzel for each in text.to}, {*text.topics}
        return [
            Address(heinzel=heinzel, name=name)
            for heinzel, name, follows in self._between.follow_here()
            if heinzel not in named and topics & {*follows}
        ]

    def _may_read(self, connection: Connection, heinzel: str, answers: str | None) -> bool:
        """Whether this Heinzel gets a message from there: it may be written to, or this answers what it wrote."""
        if self._between.may_be_written_to(connection, heinzel):
            return True
        asked = self._journal.facts().written.get(answers or "")
        return (
            asked is not None
            and asked.is_by(("", heinzel))
            and any(each.workspace == connection.id for each in asked.to)
            and self._between.lives_here(heinzel)
        )

    def _reached(self, connection: Connection, record: str, told: Told) -> Taken:
        """Only for a message that was written here and is for that workspace; anything else changes nothing."""
        why = _reason(connection, clean_text(told.why))
        place = (connection.id, told.heinzel)
        if told.state == "not-delivered":
            facts = self._journal.facts()
            written = facts.written.get(told.message)
            before = facts.reached.get(told.message, {}).get(place)
            if (
                not written
                or not written.event.data.get("deadline")
                or not before
                or before.state == "read"
                or not told.over
                or told.why != _message_journal.EXPIRED
            ):
                return Taken(id=record, fate="refused", why=UNREADABLE)
            why = _message_journal.EXPIRED
        self._journal.reach(told.message, place, told.state, why, over=told.over)
        return Taken(id=record, fate="arrived")


def _incoming_chain(text: Text, *, own: bool) -> MessageChain:
    # A request to do work is never its sender's authority to act on this Mac.
    if not own:
        return text.chain.model_copy(update={"own_word": False, "outside": True})
    return text.chain if text.deadline is None else text.chain.model_copy(update={"own_word": False})


def cancel_delivery(between: Between, connection: str, message: str) -> None:
    """Stop delivery while waiting for a Mac, serialized with the actual handover.

    Raises:
        HeinzelError: If delivery is already under way or this message no longer waits for this Mac.
    """
    peer = between.store.connection(connection)
    if peer is not None and peer.joined:
        with _between_rounds.delivery_lock(between.store, peer.id, wait=False), between.as_owner(peer.id):
            journal = MessageJournal(between.sessions)
            for item in journal.outbox():
                if item.message_id != message or item.kind != "message" or item.topics:
                    continue
                pending = _open(item, peer)
                if not pending:
                    break
                for reader in pending:
                    journal.reach(message, reader.place, "not-delivered-yet", "Further delivery stopped", over=True)
                return
    msg = "This message is no longer waiting for that Mac"
    raise HeinzelError(msg)


def _careful(text: Text, record: Record) -> Text:
    """The message, where a word about trust that is not known here counts against it: a newer hz may have added one."""

    def more(part: str, known: type[BaseModel]) -> bool:
        said = record.body.get(part)
        return isinstance(said, dict) and not said.keys() <= known.model_fields.keys()

    mark = more("mark", Mark)
    if mark and text.mark is not None:
        text = text.model_copy(update={"mark": text.mark.model_copy(update={"company": None})})
    if mark or more("chain", MessageChain):
        text = text.model_copy(update={"chain": text.chain.model_copy(update={"outside": True})})
    return text


def _reason(connection: Connection, why: str) -> str:
    """Why something did not arrive, in the words of the other side; none of a workspace at work.

    A Heinzel hears the reason beside its own message, so nothing marks its turn: a stranger's words must not be in it.
    """
    return why if connection.shares == "everything" else ""


def _open(message: HeinzelMessage, connection: Connection) -> list[Address]:
    """The readers in that workspace whom it has not reached yet."""
    return [
        each.to
        for each in message.reached
        if not each.over and each.to.workspace == connection.id and each.state in {"sent", "not-delivered-yet"}
    ]


class BetweenRoad(MessageRoad):
    """The way to the workspaces this one is connected to."""

    def __init__(self, between: Between) -> None:
        """Ask the connections."""
        self._between = between

    @override
    def there(self) -> Sequence[Address]:
        """Every Heinzel of the other workspaces, as they were heard of last."""
        return [
            Address(heinzel=each.id, name=each.name, workspace=each.connection, workspace_name=each.workspace)
            for each in self._between.neighbours()
        ]

    @override
    def who_wrote(self, heinzel: str, *, hears_all: bool) -> Sequence[Address]:
        """Those whose name their workspace holds back, but who told it to this Heinzel in a message of their own."""
        nameless = self._between.store.nameless()
        if not nameless:
            return []
        joined = {each.id: each.name for each in self._between.store.connections() if each.joined}
        found = dict[tuple[str, str], Address]()
        for each in MessageJournal(self._between.sessions).facts().written.values():
            by = each.by
            if by is None or by.place not in nameless or by.workspace not in joined:
                continue
            if any(reader.place == ("", heinzel) for reader in each.to):
                there = joined[by.workspace]
                name = only_a_name(by.name) if hears_all else f"a Heinzel on {there} [{by.heinzel[-4:]}]"
                found[by.place] = by.model_copy(update={"name": name, "workspace_name": there})
        return [*found.values()]

    @override
    def crew(self) -> Sequence[Address]:
        """Those of workspaces that share everything; one at work is written to only by its name."""
        shares = {each.id for each in self._between.store.connections() if each.shares == "everything"}
        return [each for each in self.there() if each.workspace in shares]

    @override
    def away(self) -> Sequence[tuple[str, datetime | None]]:
        """Those that share everything and did not answer when they were asked last."""
        return [
            (each.name, datetime.fromtimestamp(each.heard, UTC) if each.heard is not None else None)
            for each in self._between.store.connections()
            if each.joined and each.shares == "everything" and not each.there
        ]

    @override
    def nudge(self) -> None:
        """Something stands in the outbox: the web server takes it there now."""
        self._between.rounds.nudge()


__all__ = ["BetweenRoad", "MessageCargo", "cancel_delivery"]
