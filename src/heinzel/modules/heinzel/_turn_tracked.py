"""What each turn of a Heinzel ran on, what it took and how it ended: one record for each, without a word of it.

Most of it has long stood in the journal: the start of a turn, its tool calls, its answer with the model, the effort and
the tokens. A turn that begins now says beside it which hz it is and what it asked for, so that one without an answer is
known too. This file reads all of that into one shape. What a record from before doesn't hold is None, "not recorded",
and is never worked out from something else.

Signs of the person count for the answer they are about: asked for once more in the same words, their question written
anew, a change taken back, a card refused. None of them says why.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._runs_on",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_words",
]

import threading
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Final, Literal, cast, get_args

from pydantic import Field, JsonValue, ValidationError

import heinzel
from heinzel import HeinzelError, SessionEvent
from heinzel.kernel import Effort
from heinzel.modules.heinzel._runs_on import another, takes_one
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_words import steps_of
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._runs_on import RunsOn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import BackendBinding, SessionMessage

Kind = Literal["chat", "job", "helper"]
Ended = Literal["done", "stopped", "limit", "failed", "refused"]
_FAILED: Final = frozenset({"failed", "denied"})
_REFUSALS: Final = ("The provider refused", "The provider rejected", "your Claude subscription reached its usage limit")
"""How hz says, in words of its own, that an AI company did not take a request (`model_failure`, `why_it_failed`)."""
_ASKED: Final = frozenset(
    {
        "heinzel.asked",
        "job.asked",
        "own.asked",
        "talk.asked",
        "skill.asked",
        "profile.asked",
        "search.asked",
        "data.asked",
    }
)
"""The cards with which a Heinzel asks for its person's leave. A search and data have an answer of their own kind; with
`outside.asked` another agent asks, not the Heinzel."""
_ANSWERED: Final = frozenset({"heinzel.answered", "search.answered", "data.answered"})
_REWOUND, _REWIND_UNDONE = "talk.rewound", "talk.rewind-undone"
"""The person took the talk back to before a message of theirs, and took that back again."""


class TurnRan(BaseModel):
    """One turn. What is null was not recorded."""

    turn: str = Field(description="The turn; for a sub-Heinzel its own id.")
    kind: Kind = Field(description="An answer in the chat, a run of a job, or the work of a sub-Heinzel.")
    job: str | None = Field(default=None, description="The job it was a run of, by its id.")
    began: datetime = Field(description="When it began.")
    seconds: float | None = Field(default=None, description="How long it took.")
    first_word_seconds: float | None = Field(
        default=None,
        description="How long until its first word was there; null also where nobody saw it being written.",
    )
    asked_model: str | None = Field(default=None, description="The model hz asked for.")
    model: str | None = Field(default=None, description="The model that answered, by its provider's exact name.")
    effort: Effort | None = Field(default=None, description="How hard it thought.")
    takes_effort: bool | None = Field(default=None, description="False: the model takes no effort.")
    access: str | None = Field(default=None, description="The way to the AI, like `claude-code`.")
    paid: Literal["plan", "api"] | None = Field(default=None, description="A plan, or each answer by use.")
    hz_version: str | None = Field(default=None, description="The hz it ran in.")
    input_tokens: int | None = Field(default=None, description="Tokens read anew.")
    cached_tokens: int | None = Field(default=None, description="Tokens read again from the AI's memory.")
    kept_tokens: int | None = Field(default=None, description="Tokens read and put into the AI's memory.")
    output_tokens: int | None = Field(default=None, description="Tokens written.")
    cost_usd: float | None = Field(default=None, description="The cost at list prices, also on a plan.")
    calls: int = Field(default=0, ge=0, description="How many tools it called.")
    calls_failed: int = Field(default=0, ge=0, description="How many of these failed or were refused.")
    ended: Ended | None = Field(
        default=None,
        description="done; stopped by the person; limit: its time or its steps were used up; failed; refused: its AI "
        "company or a limit in dollars did not take it. Null while it runs, and where nobody wrote its end down.",
    )
    asked_again: bool = Field(default=False, description="The person asked the same once more right after it.")
    question_changed: bool = Field(default=False, description="The person went back and wrote the question anew.")
    undone: int = Field(default=0, ge=0, description="How many of its changes the person took back.")
    refused_cards: int = Field(
        default=0,
        ge=0,
        description="How many cards the person said no to: those that ask for leave to change, make or read "
        "something or to search. A draft that was sent back is none.",
    )

    @property
    def ran_on(self) -> str | None:
        """The model as exactly as it is known."""
        return self.model or self.asked_model

    @property
    def other_answered(self) -> bool:
        """Whether another model answered than the one that was asked for."""
        return another(self.asked_model, self.model)


# Written down -------------------------------------------------------------------------------------------------------


def begins_on(binding: "BackendBinding | None", runs: "RunsOn | None", *, job: bool) -> dict[str, JsonValue]:
    """What the start of a turn says beside whose it is, so that a turn that never answered is known too.

    Whether the model takes an effort is known only now: an answer without one may just have had none chosen.
    """
    said: dict[str, JsonValue] = {"hz": heinzel.__version__, "of": "job" if job else "chat"}
    if binding is not None:
        said |= {"access": binding.backend, "model": binding.model, "effort": binding.effort}
    if runs is not None:
        said["takes_effort"] = runs.takes_effort
    return said


def helper_on(runs: "RunsOn") -> dict[str, JsonValue]:
    """What the start of a sub-Heinzel's work says beside the model's name."""
    return {
        "hz": heinzel.__version__,
        "access": runs.access,
        "asked": runs.model,
        "paid": runs.paid,
        "takes_effort": runs.takes_effort,
    }


# Read ---------------------------------------------------------------------------------------------------------------


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _effort(value: object) -> Effort | None:
    return cast("Effort", value) if value in get_args(Effort) else None


def _paid(value: object) -> Literal["plan", "api"] | None:
    return "plan" if value == "plan" else "api" if value == "api" else None


_BY_STATUS: Final[dict[str, Ended]] = {
    "completed": "done",
    "failed": "failed",
    "interrupted": "failed",
    "timeout": "limit",
    "budget": "limit",
}


def ended_as(reply: "SessionMessage") -> Ended | None:
    """How a turn ended, by its answer; None when that can't be read any more.

    A run whose AI never answered, or that was cut off when the app closed, has no `ending`: only its status says so.
    """
    if reply.ending is None:
        return _BY_STATUS.get(reply.status)
    if reply.ending == "stopped":
        return "stopped"
    if reply.limit is not None or reply.problem.startswith(_REFUSALS):
        return "refused"
    return "failed" if reply.ending in {"provider", "restart"} else "limit"


def of_answer(reply: "SessionMessage") -> dict[str, Any]:
    """What an answer's own record says of its turn."""
    binding, used = reply.backend_binding, getattr(reply, "used", None)
    found: dict[str, Any] = {
        "seconds": reply.seconds,
        "first_word_seconds": getattr(reply, "first_word_seconds", None),  # not every hz records it with the answer
        "paid": getattr(reply, "billing", None),
        "cost_usd": getattr(reply, "cost_usd", None),
        "ended": ended_as(reply),
        "hz_version": getattr(reply, "hz_version", None),
    }  # an hz that began before an update may know a reply without some of these (ADR 0180)
    if binding is not None:
        found |= {"asked_model": binding.model, "effort": binding.effort, "access": binding.backend}
        if binding.effort is not None:
            found["takes_effort"] = True
    return found | (_counts(used.model_dump()) if used is not None else {})


def _counts(used: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": _text(used.get("model")),
        "input_tokens": used.get("input_tokens"),
        "cached_tokens": used.get("cache_read_tokens"),
        "kept_tokens": used.get("cache_write_tokens"),
        "output_tokens": used.get("output_tokens"),
    }


@dataclass
class _Read:
    """The turns of one Heinzel, as far as its journal was read; an answer never changes, so each is opened once."""

    answers: dict[int, dict[str, Any] | None] = field(default_factory=dict[int, "dict[str, Any] | None"])
    words: dict[int, str | None] = field(default_factory=dict[int, "str | None"])


_read: dict[tuple[str, str, str], _Read] = {}
_lock = threading.Lock()
_MOST: Final = 64
"""So many Heinzels are kept; one that is asked about again is only read once more."""


def _kept(crud: "SessionCrud", session: str) -> _Read:
    whose = (crud.repository.search_storage_id, crud.repository.principal_id, session)
    with _lock:
        if whose not in _read and len(_read) >= _MOST:
            _read.clear()
        return _read.setdefault(whose, _Read())


def turns_of(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], since: datetime | None = None
) -> list[TurnRan]:
    """Every turn of a Heinzel that began at `since` or later, the oldest first, those of its helpers among them."""
    kept = _kept(crud, session)
    jobs = {
        interactive_turn_id(event.key): str(event.data.get("job_id"))
        for event in events
        if event.kind == "job.started" and event.key
    }
    starts = [
        event
        for event in events
        if event.kind == "interactive.started" and event.key and (since is None or event.ts >= since)
    ]
    by_turn = defaultdict[str, list[SessionEvent]](list)
    for event in events:
        if event.kind == "interactive.tool" and event.turn:
            by_turn[event.turn].append(event)
    replies = {event.key: event for event in events if event.kind == "message.replied" and event.key}
    left = {event.key for event in events if event.kind == "interactive.abandoned"}
    signs = _Signs(crud, session, events, starts, kept)
    found = list[TurnRan]()
    for start in starts:
        turn = str(start.key)
        steps, data = steps_of(by_turn[turn], turn), start.data
        ran: dict[str, Any] = {
            "asked_model": _text(data.get("model")),
            "effort": _effort(data.get("effort")),
            "takes_effort": takes_one(data),
            "access": _text(data.get("access")),
            "paid": _paid(data.get("billing")),
            "hz_version": _text(data.get("hz")),
        }
        if (reply := replies.get(turn)) is not None:
            answer = _opened(crud, session, reply, kept)
            ran |= {name: value for name, value in (answer or {}).items() if value is not None}
        elif turn in left:
            ran["ended"] = "failed"
        job = jobs.get(turn)
        found.append(
            TurnRan(
                turn=turn,
                kind="job" if job is not None or data.get("of") == "job" else "chat",
                job=job,
                began=start.ts,
                calls=len(steps),
                calls_failed=sum(status in _FAILED for _, status in steps),
                **ran,
                **signs.of(turn),
            )
        )
    found += _helpers(events, since)
    return sorted(found, key=lambda each: each.began)


def _opened(crud: "SessionCrud", session: str, reply: SessionEvent, kept: _Read) -> dict[str, Any] | None:
    if reply.seq not in kept.answers:
        try:
            kept.answers[reply.seq] = of_answer(crud.read_message(session, reply))
        except (HeinzelError, OSError, ValidationError):  # its body is gone or damaged: then nothing is known of it
            return None
    return kept.answers[reply.seq]


_HELPERS: Final[dict[str, Ended]] = {
    "done": "done",
    "stopped": "stopped",
    "ended-by-hz": "limit",
    "failed": "failed",
    "cut-off": "failed",
}


def _helpers(events: Sequence[SessionEvent], since: datetime | None) -> list[TurnRan]:
    """The work of its sub-Heinzels."""
    found, steps = dict[str, dict[str, Any]](), defaultdict[str, dict[str, str]](dict)
    for event in events:
        data, one = event.data, str(event.data.get("id"))
        if event.kind == "helper.started" and (since is None or event.ts >= since):
            found[one] = {"turn": one, "kind": "helper", "began": event.ts}
        elif one not in found:
            continue
        elif event.kind == "helper.ran":
            exact = "asked" in data  # before that was kept, a name for people may stand there and not an id
            found[one] |= {
                "asked_model": _text(data.get("asked")) if exact else _text(data.get("model")),
                "effort": _effort(data.get("effort")),
                "access": _text(data.get("access")),
                "paid": _paid(data.get("paid")),
                "hz_version": _text(data.get("hz")),
                "takes_effort": takes_one(data),
            }
        elif event.kind == "helper.step":
            steps[one][(event.key or "").rsplit("-", 1)[0]] = str(data.get("status"))
        elif event.kind == "helper.ended" and "ended" not in found[one]:
            used = data.get("used")
            found[one] |= {
                "seconds": round((event.ts - found[one]["began"]).total_seconds(), 1),
                "ended": _HELPERS.get(str(data.get("state", "done"))),
                "cost_usd": cost if isinstance(cost := data.get("cost_usd"), int | float) else None,
                **({"paid": paid} if (paid := _paid(data.get("billing"))) else {}),
                **(_counts(cast("dict[str, Any]", used)) if isinstance(used, dict) else {}),
            }
    return [
        TurnRan(**each, calls=len(steps[one]), calls_failed=sum(how in _FAILED for how in steps[one].values()))
        for one, each in found.items()
    ]


# Signs of the person ------------------------------------------------------------------------------------------------


def _said_no(answer: SessionEvent) -> bool:
    return answer.data.get("yes") is False or answer.data.get("answer") == "no"


class _Signs:
    """What the person did about each turn."""

    def __init__(
        self,
        crud: "SessionCrud",
        session: str,
        events: Sequence[SessionEvent],
        starts: Sequence[SessionEvent],
        kept: _Read,
    ) -> None:
        self._crud, self._session, self._kept = crud, session, kept
        self._found = defaultdict[str, dict[str, Any]](dict)
        if not starts:
            return
        self._questions(events, {str(each.key) for each in starts})
        self._undone(events)
        self._cards(events)

    def of(self, turn: str) -> dict[str, Any]:
        """The signs for this turn, as fields of its record."""
        return self._found.get(turn, {})

    def _count(self, turn: str, what: str) -> None:
        self._found[turn][what] = self._found[turn].get(what, 0) + 1

    def _questions(self, events: Sequence[SessionEvent], turns: set[str]) -> None:
        """Which question the person asked once more right after its answer, or went back to and wrote anew."""
        runs = {event.key for event in events if event.kind == "job.started"}
        mine = [
            event
            for event in events
            if event.kind == "message.accepted"
            and event.data.get("origin") != "daemon"
            and event.data.get("message_id") not in runs
        ]
        held = {event.key: event for event in events if event.kind == _REWOUND}
        for event in events:
            if event.kind == _REWIND_UNDONE:
                held.pop(_text(event.data.get("rewind")), None)
        back = {event.data.get("start"): event.seq for event in held.values()}
        answered = {event.key: event.seq for event in events if event.kind == "message.replied"}
        for asked, after in pairwise(mine):
            turn = interactive_turn_id(str(asked.data.get("message_id")))
            if turn not in turns:
                continue
            following: SessionEvent | None = after
            if asked.seq in back:  # the first words behind the place they went back from take its place
                following = next((each for each in mine if each.seq > back[asked.seq]), None)
            elif after.seq < answered.get(turn, after.seq + 1):
                continue  # it was sent before the answer was there, so it says nothing about it
            if following is None:
                continue
            same = self._same(asked, following)
            if same:
                self._found[turn]["asked_again"] = True
            elif asked.seq in back and same is not None:
                self._found[turn]["question_changed"] = True

    def _same(self, one: SessionEvent, other: SessionEvent) -> bool | None:
        words = self._words(one), self._words(other)
        return None if None in words else words[0] == words[1]

    def _words(self, event: SessionEvent) -> str | None:
        if event.seq not in self._kept.words:
            try:
                text = self._crud.read_message(self._session, event).text
            except (HeinzelError, OSError, ValidationError):
                return None
            # Only whether two are the same is asked, so a mark of them is enough and no words are kept.
            self._kept.words[event.seq] = str(hash(" ".join(text.split()).casefold())) if text.strip() else None
        return self._kept.words[event.seq]

    def _undone(self, events: Sequence[SessionEvent]) -> None:
        """Which turns made a change that the person took back; an Undo that was itself taken back is none."""
        gone = set[str]()
        by_id = {f"change-{event.seq}": event for event in events if event.turn}
        for event in reversed(events):
            undoes = event.data.get("undoes")
            if not isinstance(undoes, list) or f"change-{event.seq}" in gone:
                continue
            gone |= set(map(str, undoes))
            if event.data.get("by") == "heinzel":
                continue
            for turn in {str(by_id[each].turn) for each in map(str, undoes) if each in by_id}:
                self._count(turn, "undone")

    def _cards(self, events: Sequence[SessionEvent]) -> None:
        """Which turns left a card the person said no to. Most name no turn: they lie between a start and its end."""
        now, whose = "", dict[str, str]()
        for event in events:
            if event.kind == "interactive.started":
                now = event.key or ""
            elif event.kind in {"message.replied", "interactive.abandoned"} and event.key == now:
                now = ""
            elif event.kind in _ASKED and event.key and (turn := event.turn or now):
                whose[event.key] = turn
            elif event.kind in _ANSWERED and event.key in whose and _said_no(event):
                self._count(whose[event.key], "refused_cards")


__all__ = ["Ended", "Kind", "TurnRan", "begins_on", "ended_as", "helper_on", "of_answer", "turns_of"]
