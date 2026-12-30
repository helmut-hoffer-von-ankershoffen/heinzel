"""What a person sees when they look inside a chat: what it has cost so far, and what the next answer would cost.

Nothing is asked of an AI for it, and nothing is written down. How full the chat is says `chat-context`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._turn_activity",
]

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Final

from pydantic import Field

from heinzel import SessionEvent
from heinzel.modules.heinzel._levels import Level
from heinzel.modules.heinzel._rewind import gone
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.ai._from_cache import FromCache, told
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_access import TalkModel
    from heinzel.modules.heinzel._turn_use import TurnUse

TYPICAL: Final = (3_000, 12_000, 1_500, 500)
"""What an answer reads anew, reads again from the cache, keeps there and writes, until this chat has answers."""
LAST: Final = 10
"""How many of the newest answers say what the next one will be like."""


class ChatCache(BaseModel):
    """What the answers of a chat read from the token cache of their AI, as far as the AI says it."""

    answers: int = Field(ge=0, description="The answers whose AI says what its cache gave; only these count here.")
    used: int = Field(ge=0, description="How many of them read something from the cache.")
    cached_tokens: int = Field(ge=0, description="Tokens they read from the cache.")
    new_tokens: int = Field(ge=0, description="Tokens they read anew, also those that were stored.")
    stored_tokens: int = Field(ge=0, description="Of the new ones, tokens stored in the cache for the next question.")


class ChatSoFar(BaseModel):
    """What this chat has been so far, without the runs of the Heinzel's jobs."""

    messages: int = Field(ge=0, description="The messages of both.")
    answers: int = Field(ge=0, description="The Heinzel's answers among them.")
    since: datetime | None = Field(description="When the first message came.")
    seconds: int = Field(ge=0, description="How long the Heinzel worked on its answers, in seconds.")
    cost_usd: float = Field(ge=0, description="What the answers cost at list prices, in US dollars.")
    covered_usd: float = Field(ge=0, description="How much of that a plan covers, so nobody is billed for it.")
    unpriced: int = Field(ge=0, description="How many answers name no price.")
    cache: ChatCache | None = Field(
        default=None, description="What came from the token cache; null when no answer says anything of it."
    )


class LevelPrice(BaseModel):
    """What one more answer would cost at one level."""

    level: Level = Field(description="How hard the Heinzel thinks.")
    model: str = Field(description="The model it would run on.")
    title: str = Field(description="Its name for a person, e.g. `Claude Sonnet 5.6`.")
    named: bool = Field(description="Whether set-level needs this model beside the level to get it.")
    about_usd: float | None = Field(description="About what an answer like the last ones costs; none when unknown.")


class ChatInside(BaseModel):
    """What a chat has cost, and what the next answer would cost at each level."""

    session_id: SessionId = Field(description="The Heinzel.")
    so_far: ChatSoFar = Field(description="The chat so far.")
    levels: list[LevelPrice] = Field(description="Quick, as needed and at its best, each with its model and price.")


@dataclass
class _Sum:
    """The answers of one chat that were added up, so that opening the panel again reads only the new ones."""

    upto: int = 0
    so_far: ChatSoFar = field(
        default_factory=lambda: ChatSoFar(
            messages=0, answers=0, since=None, seconds=0, cost_usd=0, covered_usd=0, unpriced=0
        )
    )
    used: list["TurnUse"] = field(default_factory=list["TurnUse"])
    by_ai: dict[str | None, FromCache] = field(default_factory=dict[str | None, FromCache])
    """What the answers of each model read, for only some say what their cache gave."""
    out: frozenset[int] = frozenset()
    """The messages its person went back from: what they cost was spent, and nothing else of them counts."""


class ChatSums:
    """What each chat has cost so far. An answer never changes once it is written, so each is read once."""

    def __init__(self) -> None:
        """Begin with nothing added up."""
        self._sums: dict[tuple[str, str], _Sum] = {}
        self._lock = threading.Lock()

    def of(self, crud: "SessionCrud", session: str, events: list[SessionEvent]) -> _Sum:
        """The sum over all `events` of this chat."""
        with self._lock:
            before = self._sums.get((crud.repository.principal_id, session)) or _Sum()
            out = gone(events)
            now = _added(crud, session, events, before if before.out == out else _Sum(out=out))
            self._sums[crud.repository.principal_id, session] = now
            return now


def _added(crud: "SessionCrud", session: str, events: list[SessionEvent], before: _Sum) -> _Sum:
    runs = {interactive_turn_id(event.key) for event in events if event.kind == "job.started" and event.key}
    so_far, used, by_ai = before.so_far, list(before.used), dict(before.by_ai)
    for event in events:
        if event.seq <= before.upto or event.kind not in {"message.accepted", "message.replied"}:
            continue
        turn = event.key
        if event.kind == "message.accepted":
            turn = interactive_turn_id(str(event.data.get("message_id")))
        if turn in runs:
            continue
        counts = event.seq not in before.out
        change: dict[str, object] = {}
        if counts:
            change |= {"messages": so_far.messages + 1, "since": so_far.since or event.ts}
        if event.kind == "message.replied":
            reply = crud.read_message(session, event)
            usd = reply.cost_usd
            change["answers"] = so_far.answers + counts
            change["seconds"] = so_far.seconds + ((reply.seconds or 0) if counts else 0)
            change["cost_usd"] = so_far.cost_usd + (usd or 0)
            change["covered_usd"] = so_far.covered_usd + ((usd or 0) if reply.billing == "plan" else 0)
            change["unpriced"] = so_far.unpriced + (usd is None)
            if reply.used is not None and counts:
                used.append(reply.used)
                by_ai[reply.used.model] = by_ai.get(reply.used.model, FromCache()).plus(reply.used)
        so_far = so_far.model_copy(update=change)
    so_far = so_far.model_copy(update={"cache": _cache(by_ai)})
    return _Sum(events[-1].seq if events else 0, so_far, used[-LAST:], by_ai, before.out)


def _cache(by_ai: "Mapping[str | None, FromCache]") -> ChatCache | None:
    of = told(by_ai.values())
    if not of.answers:
        return None
    return ChatCache(
        answers=of.answers, used=of.used, cached_tokens=of.cached, new_tokens=of.new, stored_tokens=of.stored
    )


def price_levels(models: "Mapping[Level, TalkModel]", used: list["TurnUse"]) -> list[LevelPrice]:
    """What an answer like the last ones would cost at each level."""
    from heinzel.services.ai._spent import price_of_counts  # noqa: PLC0415 - a heavy import, only for a look inside

    each = max(1, len(used))
    counts = (
        tuple(
            sum(getattr(one, name) for one in used) // each
            for name in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")
        )
        if used
        else TYPICAL
    )
    fresh, again, kept, written = counts
    return [
        LevelPrice(
            level=level,
            model=at.model,
            title=at.title,
            named=at.named,
            about_usd=price_of_counts(at.model, at.prices, fresh, again, kept, written),
        )
        for level, at in models.items()
    ]
