"""What a person lets one Heinzel read: the questions, their answers and what was taken back, as the journal has them.

Every fact is one short record in the conversation's control journal (ADR 0193). A record holds the kind of data and
the turn, never what was read. The newest word about a kind counts, so an answer given or taken back on one screen
holds in a turn that runs in another process at the next call.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._data_hour",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._step_kinds",
    "heinzel.modules.heinzel._turn_activity",
]

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal, cast

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._came_through import is_from_elsewhere
from heinzel.modules.heinzel._data_hour import begun, clock_words, hours, until
from heinzel.modules.heinzel._move_marks import MOVED, by_a_move
from heinzel.modules.heinzel._rewind import said_still
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._step_kinds import of_this_call
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.spec._private_data import DATA_KINDS, DataKind, DataRead

ASKED: Final = "data.asked"
"""The person was asked whether the Heinzel may read a kind of their data, in the turn the record names."""
ANSWERED: Final = "data.answered"
"""The person pressed an answer; `turn` is the answer it belongs to, the one hz begins with their press."""
TAKEN_BACK: Final = "data.taken-back"
"""The person took their Always back."""
MISSED: Final = "data.missed"
"""A turn nobody watched wanted to read a kind and had no Always for it; it asked nothing."""
READ: Final = "data.read"
"""A turn read a kind, or a draft made from such data, or heard an answer that may repeat it: so may its own."""
STRANGER: Final = "outside.heard"
"""A turn heard words from outside that are not the person's data: a page, a plugin, an MCP server (ADR 0197).

They may be a stranger's, so what the Heinzel then wants to change about itself waits for the person. Nothing private is
in them, so nothing has to stay in: this is not `READ`."""
KEPT_IN: Final = "data.kept-in"
"""A turn nobody watched went without a tool, for what it had read could have gone out with the call."""
RETIRED: Final = "heinzel.retired"

Answer = Literal["always", "hour", "once", "no"]
"""`once` is what the card offered before the hour; what was pressed then means what it meant."""
Standing = Literal["always", "hour", "once", "no", "taken-back"]
WORDS: Final[Mapping[DataKind, str]] = {
    "work-items": "work items",
    "mail": "mail",
    "calendar": "calendar",
    "documents": "documents",
    "messages": "chat messages",
}
"""The kinds in plain words, for the model and in the message a press leaves in the conversation."""
_PRESSED: Final[Mapping[Answer, str]] = {
    "always": "Yes, you may always read my {data}.",
    "hour": "Yes, you may read my {data} in this chat until {until}.",
    "once": "Yes, you may read my {data} this time.",
    "no": "No, please don't read my {data}.",
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def question_id(turn: str, kind: DataKind) -> str:
    """The one question `turn` can ask about `kind`, however often its tools are called."""
    return f"data-{_digest(f'{turn}:{kind}')}"


def follow_up_id(turn: str) -> str:
    """The request that carries the answers to `turn`'s questions back into the conversation."""
    return f"data-answer-{_digest(turn)}"


def turns_that_read(events: Iterable[SessionEvent]) -> frozenset[str]:
    """The turns whose answers may repeat something of the person's data: they read it, or heard such an answer."""
    return frozenset(event.turn for event in events if event.kind == READ and event.turn)


def turns_that_heard_a_stranger(events: Iterable[SessionEvent]) -> frozenset[str]:
    """The turns whose answers may repeat what somebody outside wrote; the person at another computer is nobody else."""
    return frozenset(
        event.turn for event in events if event.kind == STRANGER and event.turn and not is_from_elsewhere(event)
    )


def note_stranger(repository: SessionRepository, session: str, turn: str, where: str) -> None:
    """Record that `turn` heard words from outside; `where` is a word of hz's own. The same again changes nothing."""
    with repository.control_writer(session) as writer:
        writer.append(STRANGER, key=f"outside-heard-{_digest(f'{turn}:{where}')}", turn=turn, data={"where": where})


def read_in(events: Iterable[SessionEvent], turns: frozenset[str]) -> tuple[frozenset[str], bool]:
    """What the answers of `turns` may repeat: the connectors it came from, and whether there is anything else.

    A connector nobody can name any more is the empty name.
    """
    places, other = set[str](), False
    for event in events:
        if event.kind != READ or event.turn not in turns:
            continue
        if event.data.get("kind") == "place":
            places.add(place_in(event))
        else:
            other = True
    return frozenset(places), other


def place_in(event: SessionEvent) -> str:
    """The connector a record of a read names; empty when it names none."""
    place = event.data.get("place")
    return place if isinstance(place, str) else ""


def of_a_connector(events: Iterable[SessionEvent], turn: str | None = None) -> bool:
    """Whether `turn`, or any, read or heard what a connector of the person's Claude account answered (ADR 0216)."""
    return any(
        event.kind == READ and event.data.get("kind") == "place" and (turn is None or event.turn == turn)
        for event in events
    )


def note_heard(repository: SessionRepository, session: str, turn: str, *, connector: bool = False) -> None:
    """Record for a turn without rights that it heard what may repeat private data; `connector`: also a connector's.

    What says no more than that it is private may be a connector's as soon as one has answered this Heinzel.
    """
    known = connector or of_a_connector(repository.control_read(session).events)
    note_read(repository, session, turn, "place" if known else "heard")


def note_read(repository: SessionRepository, session: str, turn: str, what: DataRead, place: str = "") -> None:
    """Record that `turn` has read `what`, at `place` if a connector answered; the same call again changes nothing."""
    said = f"{turn}:{what}:{place}" if place else f"{turn}:{what}"
    data: dict[str, JsonValue] = {"kind": what, **({"place": place} if place else {})}
    with repository.control_writer(session) as writer:
        writer.append(READ, key=f"data-read-{_digest(said)}", turn=turn, data=data)


def _ends_all(event: SessionEvent) -> bool:
    """Whether nothing the person had allowed before holds any more: it was retired, or came from another workspace."""
    return event.kind == MOVED or (event.kind == RETIRED and not by_a_move(event))


def _kind(event: SessionEvent) -> DataKind | None:
    kind = event.data.get("kind")
    return next((known for known in DATA_KINDS if known == kind), None)


def standing(events: Iterable[SessionEvent], turn: str, kind: DataKind) -> Standing | None:
    """What the person's newest word about `kind` says for `turn`; None when they said nothing that holds in it.

    Always holds in every turn, This time and No in the one answer they belong to. An hour is told only in the answer it
    was pressed for: whether it covers a turn is `_data_hour.covers`, which looks at more. Retiring the Heinzel takes
    all of it back. What was taken back while the turn ran is told apart: the person is not asked again at once.
    """
    said: Standing | None = None
    begun = False
    for event in events:
        if event.kind == "interactive.started" and event.key == turn:
            begun = True
        elif event.kind == ANSWERED and _kind(event) == kind:
            answer = cast("Answer", event.data.get("answer"))
            if answer == "always" or event.turn == turn:
                said = answer
        elif _ends_all(event) or (event.kind == TAKEN_BACK and _kind(event) == kind):
            said = "taken-back" if begun else None
    return said


@dataclass(frozen=True, slots=True)
class Question:
    """One question that waits for the person's press."""

    id: str
    kind: DataKind
    turn: str
    asked: datetime


_ON_HZ: Final = frozenset({"unknown", "cli", "mcp-stdio", "api-bearer", "web-session", "web-device"})
"""Where a message comes from that goes on with the conversation the card is in.

A schedule's and one from the person's connected chat go past the card: they leave its question open.
"""


def _written_since(events: Sequence[SessionEvent], turn: str) -> bool | None:
    """Whether the person has written here since the message `turn` answers; None while `turn` has no answer."""
    start = next((e for e in events if e.kind == "interactive.started" and e.key == turn), None)
    if start is None or not any(e.kind == "message.replied" and e.key == turn for e in events):
        return None
    answers = f"message-{start.data.get('message_id')}"
    accepted = [e for e in events if e.kind == "message.accepted"]
    asked = next((e.seq for e in accepted if e.key == answers), None)
    if asked is None:
        return None
    return any(e.seq > asked and e.data.get("origin", "unknown") in _ON_HZ for e in accepted)


def questions(events: Sequence[SessionEvent]) -> list[Question]:
    """The questions the person can answer now, oldest first: those of the last answer they have not answered yet.

    A retired Heinzel asks nothing, nor does an answer its person went back from: the Heinzel knows it no longer.
    """
    return _unanswered(events, written_since=False)


def closed_questions(events: Sequence[SessionEvent], most: int = 40) -> list[Question]:
    """The newest `most` questions nobody answered and nobody can any more: the person wrote something else."""
    return _unanswered(events, written_since=True)[-most:]


def _unanswered(events: Sequence[SessionEvent], *, written_since: bool) -> list[Question]:
    if is_retired(list(events)):
        return []
    events = said_still(events)
    answered = {e.key for e in events if e.kind == ANSWERED}
    asked = [
        Question(event.key, kind, event.turn, event.ts)
        for event in events
        if event.kind == ASKED and event.key and event.turn and event.key not in answered and (kind := _kind(event))
    ]
    turns = {turn: _written_since(events, turn) for turn in {question.turn for question in asked}}
    return [question for question in asked if turns[question.turn] is written_since]


def always_since(events: Iterable[SessionEvent]) -> dict[DataKind, datetime]:
    """The kinds with an Always that holds, with the time it was pressed; none is left once the Heinzel was retired."""
    since: dict[DataKind, datetime] = {}
    for event in events:
        if _ends_all(event):
            since.clear()
        if (kind := _kind(event)) is None:
            continue
        if event.kind == ANSWERED and event.data.get("answer") == "always":
            since[kind] = event.ts
        elif event.kind == TAKEN_BACK:
            since.pop(kind, None)
    return since


def missed(events: Iterable[SessionEvent]) -> dict[DataKind, datetime]:
    """The kinds an unwatched turn went without since the person last said anything about them, with the last time."""
    last: dict[DataKind, datetime] = {}
    for event in events:
        if (kind := _kind(event)) is None:
            continue
        if event.kind == MISSED:
            last[kind] = event.ts
        elif event.kind in {ANSWERED, TAKEN_BACK}:
            last.pop(kind, None)
    return last


def kept_in(events: Iterable[SessionEvent]) -> datetime | None:
    """When an unwatched turn last went without a tool to keep in what was read, since the person last decided."""
    last: datetime | None = None
    for event in events:
        if event.kind == KEPT_IN:
            last = event.ts
        elif event.kind in {ANSWERED, TAKEN_BACK}:
            last = None
    return last


def note_kept_in(repository: SessionRepository, session: str, turn: str) -> None:
    """Record that `turn` went without a tool; the same call again changes nothing."""
    with repository.control_writer(session) as writer:
        writer.append(KEPT_IN, key=f"data-kept-in-{_digest(turn)}", turn=turn)


def note(  # noqa: PLR0913, PLR0917 - whose turn asked for what
    repository: SessionRepository,
    session: str,
    turn: str,
    kind: DataKind,
    what: str,
    over: Mapping[str, JsonValue] | None = None,
) -> None:
    """Record that `turn` asked for `kind`, or went without it; the same call again changes nothing.

    `over`: what a yes for an hour would be about beside the kind (`_data_hour.Around`).
    """
    key = question_id(turn, kind)
    with repository.control_writer(session) as writer:
        if not any((each.kind, each.key) == (what, key) for each in repository.control_read(session).events):
            writer.append(what, key=key, turn=turn, data={**(over or {}), "kind": kind, **of_this_call()})


def _said(answer: Answer, kind: DataKind, kept: Mapping[str, JsonValue]) -> str:
    """The press in words; an hour names the time it ends, as it was kept."""
    ends = until(kept) if answer == "hour" else None
    return _PRESSED[answer].format(data=WORDS[kind], until=clock_words(ends) if ends is not None else "")


def press(crud: SessionCrud, session: str, question: str, answer: Answer) -> MessageRequest | None:
    """Keep the person's answer, and leave it in the conversation once no question of that turn is open.

    Both happen under one lock, so no crash and no second screen can leave an answer without its message or answer one
    question twice. The caller has checked that a person pressed.

    Raises:
        HeinzelError: If there is no such question, it has another answer already, or the conversation went on.
    """
    repository = crud.repository
    who: dict[str, JsonValue] = {"owner": repository.principal_id, "origin": repository.authentication}
    with repository.control_writer(session) as writer:
        events = repository.control_read(session).events
        asked = next((e for e in events if e.kind == ASKED and e.key == question), None)
        if asked is None or asked.turn is None or (kind := _kind(asked)) is None:
            msg = "This Heinzel asked no such question"
            raise HeinzelError(msg)
        kept: dict[str | None, Mapping[str, Any]] = {e.key: e.data for e in events if e.kind == ANSWERED}
        answers: dict[str | None, Answer] = {key: cast("Answer", data.get("answer")) for key, data in kept.items()}
        if answers.get(question, answer) != answer:
            msg = "This question has another answer already; you can change it inside the Heinzel, under Customize"
            raise HeinzelError(msg)
        request = follow_up_id(asked.turn)
        if question not in answers:
            if not any(open_.id == question for open_ in questions(events)):
                msg = "The conversation went on, so this question is closed; the Heinzel asks again when it needs to"
                raise HeinzelError(msg)
            hour = begun(asked, crud.clock()) if answer == "hour" else {}
            kept[question] = data = {**hour, "kind": kind, "answer": answer, **who}
            writer.append(ANSWERED, key=question, turn=interactive_turn_id(request), data=data)
            answers[question] = answer
        together = [e for e in events if e.kind == ASKED and e.turn == asked.turn]
        if any(e.key not in answers for e in together):
            return None
        said = [_said(answers[e.key], k, kept[e.key]) for e in together if (k := _kind(e))]
        message = MessageRequest(request_id=request, text=" ".join(said))
        crud.accept_within(session, message, writer)
        return message


def take_back(repository: SessionRepository, session: str, kind: DataKind, now: datetime | None = None) -> None:
    """Take an Always or an hour back; nothing when there is none."""
    who: dict[str, JsonValue] = {"owner": repository.principal_id, "origin": repository.authentication}
    with repository.control_writer(session) as writer:
        events = repository.control_read(session).events
        if kind in always_since(events) or kind in hours(events, now or datetime.now(UTC)):
            writer.append(TAKEN_BACK, data={"kind": kind, **who})
