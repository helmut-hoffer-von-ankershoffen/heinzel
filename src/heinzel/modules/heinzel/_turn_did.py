"""What a Heinzel said and did for an answer, as the page shows it: one function over the journal (ADR 0252).

An answer is a row of pieces in the order of the journal: words the Heinzel said on the way (`interactive.said`), and
behind them the steps it took, counted by kind. So a window that sent the message, one that was opened later and one
after a reload show the same. A piece holds names, numbers and the Heinzel's own words, never what went into a step or
came back; that is read through `done-calls`. Only the person gets it, no agent, and of a job's run the steps alone.
A message whose answer broke off has the same of its turn: what was done by then is done.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._step_ends",
    "heinzel.modules.heinzel._step_kinds",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_at_rest",
]

import contextlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._said_language import LastLanguage
from heinzel.modules.heinzel._step_ends import CARDS, sent_by_call, that_asked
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
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_at_rest import record_and_running

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage
    from heinzel.modules.heinzel._step_ends import Work
    from heinzel.modules.heinzel._turn_progress import Titles

_STEP: Final = "interactive.tool"
_NO_STEP: Final = "order:again"
"""hz's own word to the AI, written down like a step; nobody called a tool."""
_GOES_ON: Final = "interactive.went-on"
_WRONG: Final = frozenset({"failed", "denied"})
_STARTS: Final = frozenset({"command", "helper"})
"""Steps that start something: one that hz refused started nothing, so it is not counted among them."""


@dataclass(slots=True)
class _Step:
    seq: int
    name: str
    many: int
    """How many commands it was to run."""
    id: str = ""
    where: str = ""
    status: str = "requested"
    asks: bool = False
    ran: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """How its commands went, as `run` wrote it down when it came back."""
    sent: "Work | None" = None
    """The sub-Heinzel it sent."""

    @property
    def wrong(self) -> bool:
        """Whether it did not work, or what it started did not."""
        bad = bool(self.ran.get("wrong")) or (self.sent is not None and self.sent.bad)
        return not self.asks and (self.status in _WRONG or bad)

    @property
    def stopped(self) -> bool:
        """Whether something it started was stopped, and nothing went wrong."""
        halted = bool(self.ran.get("stopped")) or (self.sent is not None and self.sent.state == "stopped")
        return halted and not self.wrong

    @property
    def counts(self) -> int:
        """How many steps it is in the line of its group: as many as began."""
        if self.status in _WRONG and not self.asks and kind_of(self.name) in _STARTS:
            return 0
        missing = self.ran.get("not_begun")
        return self.many - (missing if isinstance(missing, int) else 0)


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
            waits = that_asked(event, [step for step in self.steps.values() if step.status == "requested"])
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
            step.id = str(data.get("id", ""))
            self.steps[key] = step
            if not self.pieces:
                self.pieces.append(_Piece())
            self.pieces[-1].steps.append(step)
        step.status = str(data.get("status"))
        step.asks = step.asks or data.get("proposed") is True
        step.ran = data if step.name == "run" else step.ran
        if step.name == "web:fetch" and isinstance(about := data.get("about"), str):
            step.where = about


def _turns(events: Iterable[SessionEvent], session: str, wanted: "frozenset[str]") -> dict[str, _Turn]:
    found = dict[str, _Turn]()
    helpers = list[SessionEvent]()
    for event in events:
        if event.kind.startswith("helper."):
            helpers.append(event)
        elif event.turn in wanted and event.kind in {SAID, _STEP, _GOES_ON, *CARDS}:
            found.setdefault(str(event.turn), _Turn(event.seq)).hears(event)
    sent = sent_by_call(helpers, session) if helpers else {}
    for turn, its in found.items():
        for step in its.steps.values():
            step.sent = sent.get((turn, step.id)) if step.id else None
    return found


def _piece(crud: "SessionCrud", session: str, piece: _Piece, *, running: bool) -> AnswerPiece:
    counted = Counter[str]()
    for step in piece.steps:
        counted[kind_of(step.name, asks=step.asks)] += step.counts
    return AnswerPiece(
        said=_words(crud, session, piece.said),
        steps=[StepCount(kind=kind, count=counted[kind]) for kind in KINDS if counted[kind]],
        failed=sum(step.wrong for step in piece.steps),
        stopped=sum(step.stopped for step in piece.steps),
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
    at = [each for each in turn.steps.values() if each.status == "requested"]
    if not at:
        return None
    step, kind = at[-1], kind_of(at[-1].name, asks=at[-1].asks)
    count = sum(kind_of(each.name) == "helper" for each in at) if kind == "helper" else 1
    return StepNow(kind=kind, title=titles(step.name, language), where=step.where, count=count)


def _broke_off(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], read: "list[SessionMessage]"
) -> dict[int, str]:
    """The turn of each of these messages that was begun and has no answer, and is not worked on now."""
    asked = {interactive_turn_id(message.id): message.seq for message in read if message.role == "user"}
    begun = {event.key for event in events if event.kind == "interactive.started"}
    replied = {event.key for event in events if event.kind == "message.replied"}
    left = {seq: turn for turn, seq in asked.items() if turn in begun and turn not in replied}
    # Only the answer begun last can still run. To ask takes the chat's writer for a moment, so nothing else is asked.
    last = next((event.key for event in reversed(events) if event.kind == "interactive.started"), None)
    set_aside = any(event.kind == "interactive.abandoned" and event.key == last for event in events)
    if last in left.values() and not set_aside and record_and_running(crud.repository, session, str(last))[1]:
        del left[asked[str(last)]]
    return left


def with_did(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], read: "list[SessionMessage]"
) -> "list[SessionMessage]":
    """These messages, each answer with what was said and done for it, and each that got none with what was begun.

    As they are where the person wants no steps.
    """
    if not switched_on():
        return read
    turns = {message.seq: message.turn_id for message in read if message.role == "assistant" and message.turn_id}
    turns |= _broke_off(crud, session, events, read)
    found = _turns(events, session, frozenset(turns.values())) if turns else {}
    if not found:
        return read
    texts = {message.seq: message.text for message in read if message.role == "user"}
    speaks = LastLanguage(crud, session, events, texts)

    def did(message: "SessionMessage") -> "SessionMessage":
        which = turns.get(message.seq, "")
        turn = found.get(which)
        if turn is None or not turn.pieces:
            return message
        pieces = [_piece(crud, session, piece, running=False) for piece in turn.pieces]
        shown = AnswerDid(turn=which, language=speaks.before(turn.begins), pieces=pieces)
        return message.model_copy(update={"did": shown})

    return [did(message) for message in read]


def did_so_far(crud: "SessionCrud", session: str, turn: str, titles: "Titles") -> AnswerDid:
    """The same of an answer that is being written, and the step it is at; that one alone where no steps are shown."""
    events = crud.repository.control_read(session).events
    began = next((event.seq for event in events if event.kind == "interactive.started" and event.key == turn), 0)
    language = LastLanguage(crud, session, events, {}).before(began)
    found = _turns(events, session, frozenset({turn})).get(turn, _Turn(began))
    pieces = [_piece(crud, session, piece, running=True) for piece in found.pieces] if switched_on() else []
    return AnswerDid(turn=turn, language=language, pieces=pieces, now=_now(found, titles, language))


__all__ = ["did_so_far", "with_did"]
