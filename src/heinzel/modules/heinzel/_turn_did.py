"""What a Heinzel said and did for an answer, as the page shows it: one function over the journal (ADR 0252).

An answer is a row of pieces in the order of the journal: words the Heinzel said on the way (`interactive.said`), and
behind them the steps it took, counted by kind. So a window that sent the message, one that was opened later and one
after a reload show the same. A piece holds names, numbers and the Heinzel's own words, never what went into a step or
came back; that is read through `done-calls`. Only the person gets it, no agent, and of a job's run the steps alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._step_kinds",
]

import contextlib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._said_language import LastLanguage
from heinzel.modules.heinzel._step_kinds import (
    KINDS,
    SAID,
    AnswerDid,
    AnswerPiece,
    StepCount,
    StepNow,
    kind_of,
    switched_on,
)

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage
    from heinzel.modules.heinzel._turn_progress import Titles

_STEP: Final = "interactive.tool"
_NO_STEP: Final = "order:again"
"""hz's own word to the AI, written down like a step; nobody called a tool."""
CARDS: Final = frozenset({"search.asked", "data.asked"})
"""What stands in the journal when a step had to ask its person first."""
_GOES_ON: Final = "interactive.went-on"
_WRONG: Final = frozenset({"failed", "denied"})


@dataclass(slots=True)
class _Step:
    seq: int
    name: str
    many: int
    """How many commands it runs."""
    where: str = ""
    status: str = "requested"
    wrong: bool = False
    asks: bool = False


@dataclass(slots=True)
class _Piece:
    said: SessionEvent | None = None
    steps: list[_Step] = field(default_factory=list[_Step])


@dataclass(slots=True)
class _Turn:
    """What the journal has of one answer."""

    begins: int
    pieces: list[_Piece] = field(default_factory=list[_Piece])
    steps: dict[str, _Step] = field(default_factory=dict[str, _Step])

    def hears(self, event: SessionEvent) -> None:
        """Take the next event of this answer."""
        if event.kind == SAID:
            self.pieces.append(_Piece(event))
        elif event.kind == _GOES_ON:
            for step in self.steps.values():  # hz was cut off in it: it never ends, and the AI calls again
                step.status = "dropped" if step.status == "requested" else step.status
        elif event.kind in CARDS:
            waits = next((step for step in reversed(self.steps.values()) if step.status == "requested"), None)
            if waits is not None:
                waits.asks = True
        elif event.kind == _STEP and event.key is not None and event.data.get("tool") != _NO_STEP:
            self._step(event, event.key.rsplit("-", 1)[0])

    def _step(self, event: SessionEvent, key: str) -> None:
        data = event.data
        step = self.steps.get(key)
        if step is None:
            many = data.get("commands")
            step = _Step(event.seq, str(data.get("tool")), many if isinstance(many, int) else 1)
            self.steps[key] = step
            if not self.pieces:
                self.pieces.append(_Piece())
            self.pieces[-1].steps.append(step)
        step.status = str(data.get("status"))
        step.asks = step.asks or data.get("proposed") is True
        step.wrong = not step.asks and (step.status in _WRONG or bool(data.get("wrong")))
        if step.name == "web:fetch" and isinstance(about := data.get("about"), str):
            step.where = about


def _turns(events: Iterable[SessionEvent], wanted: "frozenset[str]") -> dict[str, _Turn]:
    found = dict[str, _Turn]()
    for event in events:
        if event.turn in wanted and event.kind in {SAID, _STEP, _GOES_ON, *CARDS}:
            found.setdefault(str(event.turn), _Turn(event.seq)).hears(event)
    return found


def _piece(crud: "SessionCrud", session: str, piece: _Piece, *, running: bool) -> AnswerPiece:
    counted = Counter[str]()
    for step in piece.steps:
        counted[kind_of(step.name, asks=step.asks)] += step.many
    return AnswerPiece(
        said=_words(crud, session, piece.said),
        steps=[StepCount(kind=kind, count=counted[kind]) for kind in KINDS if counted[kind]],
        failed=sum(step.wrong for step in piece.steps),
        running=sum(step.status == "requested" for step in piece.steps) if running else 0,
        first=piece.steps[0].seq if piece.steps else 0,
        last=piece.steps[-1].seq if piece.steps else 0,
    )


def _words(crud: "SessionCrud", session: str, said: SessionEvent | None) -> str:
    if said is None:
        return ""
    with contextlib.suppress(HeinzelError, OSError):  # it is no longer kept: the steps still are
        text = crud.read_body(session, said)  # without keys since it was written
        return text if isinstance(text, str) else ""
    return ""


def _now(turn: _Turn, titles: "Titles", language: str) -> StepNow | None:
    step = next((each for each in reversed(turn.steps.values()) if each.status == "requested"), None)
    if step is None:
        return None
    return StepNow(kind=kind_of(step.name, asks=step.asks), title=titles(step.name, language), where=step.where)


def with_did(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], read: "list[SessionMessage]"
) -> "list[SessionMessage]":
    """These messages, each answer with what was said and done for it; as they are where the person wants no steps."""
    wanted = frozenset(message.turn_id for message in read if message.role == "assistant" and message.turn_id)
    found = _turns(events, wanted) if wanted and switched_on() else {}
    if not found:
        return read
    texts = {message.seq: message.text for message in read if message.role == "user"}
    speaks = LastLanguage(crud, session, events, texts)

    def did(message: "SessionMessage") -> "SessionMessage":
        turn = found.get(message.turn_id or "")
        if turn is None or message.role != "assistant" or not turn.pieces:
            return message
        pieces = [_piece(crud, session, piece, running=False) for piece in turn.pieces]
        return message.model_copy(update={"did": AnswerDid(language=speaks.before(turn.begins), pieces=pieces)})

    return [did(message) for message in read]


def did_so_far(crud: "SessionCrud", session: str, turn: str, titles: "Titles") -> AnswerDid:
    """The same of an answer that is being written, and the step it is at; that one alone where no steps are shown."""
    events = crud.repository.control_read(session).events
    began = next((event.seq for event in events if event.kind == "interactive.started" and event.key == turn), 0)
    language = LastLanguage(crud, session, events, {}).before(began)
    found = _turns(events, frozenset({turn})).get(turn, _Turn(began))
    pieces = [_piece(crud, session, piece, running=True) for piece in found.pieces] if switched_on() else []
    return AnswerDid(language=language, pieces=pieces, now=_now(found, titles, language))


__all__ = ["did_so_far", "with_did"]
