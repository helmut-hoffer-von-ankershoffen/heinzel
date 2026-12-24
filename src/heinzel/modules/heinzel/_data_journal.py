"""What a person lets one Heinzel read: the questions, their answers and what was taken back, as the journal has them.

Every fact is one short record in the conversation's control journal (ADR 0193). A record holds the kind of data and
the turn, never what was read. The newest word about a kind counts, so an answer given or taken back on one screen
holds in a turn that runs in another process at the next call.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._turn_activity",
]

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.spec._private_data import DATA_KINDS, DataKind

if TYPE_CHECKING:
    from pydantic import JsonValue

ASKED: Final = "data.asked"
"""The person was asked whether the Heinzel may read a kind of their data, in the turn the record names."""
ANSWERED: Final = "data.answered"
"""The person pressed an answer; `turn` is the answer it belongs to, the one hz begins with their press."""
TAKEN_BACK: Final = "data.taken-back"
"""The person took their Always back."""
MISSED: Final = "data.missed"
"""A turn nobody watched wanted to read a kind and had no Always for it; it asked nothing."""

Answer = Literal["always", "once", "no"]
Standing = Literal["always", "once", "no", "taken-back"]
WORDS: Final[Mapping[DataKind, str]] = {
    "work-items": "work items",
    "mail": "mail",
    "calendar": "calendar",
    "documents": "documents",
}
"""The kinds in plain words, for the model and in the message a press leaves in the conversation."""
_PRESSED: Final[Mapping[Answer, str]] = {
    "always": "Yes, you may always read my {data}.",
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


def _kind(event: SessionEvent) -> DataKind | None:
    kind = event.data.get("kind")
    return next((known for known in DATA_KINDS if known == kind), None)


def standing(events: Iterable[SessionEvent], turn: str, kind: DataKind) -> Standing | None:
    """What the person's newest word about `kind` says for `turn`; None when they said nothing that holds in it.

    Always holds in every turn, This time and No in the one answer they belong to. What was taken back while the turn
    ran is told apart, for then the person is not asked again at once.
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
        elif event.kind == TAKEN_BACK and _kind(event) == kind:
            said = "taken-back" if begun else None
    return said


@dataclass(frozen=True, slots=True)
class Question:
    """One question that waits for the person's press."""

    id: str
    kind: DataKind
    turn: str
    asked: datetime


def _replied_and_last(events: Sequence[SessionEvent], turn: str) -> bool:
    """Whether `turn` has its answer and the person has written nothing since the message it answers."""
    start = next((e for e in events if e.kind == "interactive.started" and e.key == turn), None)
    if start is None or not any(e.kind == "message.replied" and e.key == turn for e in events):
        return False
    accepted = f"message-{start.data.get('message_id')}"
    own = [e.key for e in events if e.kind == "message.accepted" and e.data.get("origin") != "daemon"]
    return bool(own) and own[-1] == accepted


def questions(events: Sequence[SessionEvent]) -> list[Question]:
    """The questions the person can answer now, oldest first: those of the last answer they have not answered yet.

    A retired Heinzel asks nothing.
    """
    if is_retired(list(events)):
        return []
    answered = {e.key for e in events if e.kind == ANSWERED}
    asked = [
        Question(event.key, kind, event.turn, event.ts)
        for event in events
        if event.kind == ASKED and event.key and event.turn and event.key not in answered and (kind := _kind(event))
    ]
    turns = {turn: _replied_and_last(events, turn) for turn in {question.turn for question in asked}}
    return [question for question in asked if turns[question.turn]]


def always_since(events: Iterable[SessionEvent]) -> dict[DataKind, datetime]:
    """The kinds with an Always that holds, with the time it was pressed."""
    since: dict[DataKind, datetime] = {}
    for event in events:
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


def note(repository: SessionRepository, session: str, turn: str, kind: DataKind, what: str) -> None:
    """Record that `turn` asked for `kind`, or went without it; the same call again changes nothing."""
    with repository.control_writer(session) as writer:
        writer.append(what, key=question_id(turn, kind), turn=turn, data={"kind": kind})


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
        answers: dict[str | None, Answer] = {
            e.key: cast("Answer", e.data.get("answer")) for e in events if e.kind == ANSWERED
        }
        if answers.get(question, answer) != answer:
            msg = "This question has another answer already; you can change it on the Heinzel's page"
            raise HeinzelError(msg)
        request = follow_up_id(asked.turn)
        if question not in answers:
            if not any(open_.id == question for open_ in questions(events)):
                msg = "The conversation went on, so this question is closed; the Heinzel asks again when it needs to"
                raise HeinzelError(msg)
            writer.append(
                ANSWERED,
                key=question,
                turn=interactive_turn_id(request),
                data={"kind": kind, "answer": answer, **who},
            )
            answers[question] = answer
        together = [e for e in events if e.kind == ASKED and e.turn == asked.turn]
        if any(e.key not in answers for e in together):
            return None
        said = [_PRESSED[answers[e.key]].format(data=WORDS[k]) for e in together if (k := _kind(e))]
        message = MessageRequest(request_id=request, text=" ".join(said))
        crud.accept_within(session, message, writer)
        return message


def take_back(repository: SessionRepository, session: str, kind: DataKind) -> None:
    """Take an Always back; nothing when there is none."""
    who: dict[str, JsonValue] = {"owner": repository.principal_id, "origin": repository.authentication}
    with repository.control_writer(session) as writer:
        if kind in always_since(repository.control_read(session).events):
            writer.append(TAKEN_BACK, data={"kind": kind, **who})
