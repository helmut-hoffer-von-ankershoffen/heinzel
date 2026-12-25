"""What a Heinzel may cost when a key pays for each answer: one message, and a calendar month (ADR 0202).

Each priced answer of the AI is written into the Heinzel's own journal at once, and before the next one is asked for,
hz adds them up against `[heinzel]` as it stands then. So a limit is passed by one answer of the AI at most, whichever
process asks for it. What a plan covers is no bill and counts nothing here. An AI that names no price can't be held to
dollars; the most tokens of one turn hold it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel import SessionEvent
from heinzel.kernel._logging import log_event
from heinzel.spec._ai_model_types import PluginModelError

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionCosts

logger = logging.getLogger(__name__)

BILLED: Final = "ai.billed"
"""One answer of an AI that a key pays for: `usd` at list prices, in the turn the record names."""
MESSAGE_SETTING: Final = "heinzel.message_max_usd"
MONTH_SETTING: Final = "heinzel.session_max_usd"
UNCOUNTED: Final = "hz could not keep what this answer costs, so it asks for no more"


class LimitReachedError(PluginModelError):
    """The person's limit is reached; the message is the end of a sentence that says which one."""

    def __init__(self, reason: str, then: str, setting: str | None) -> None:
        """Say `reason`, then how it goes on, and which `setting` holds the limit."""
        super().__init__(reason)
        self.then = then
        self.setting = setting


def billed(events: Iterable[SessionEvent], *, turn: str | None = None, since: datetime | None = None) -> float:
    """What a key paid for: in one `turn`, or `since` a moment."""
    return sum(
        float(usd)
        for event in events
        if event.kind == BILLED
        and (turn is None or event.turn == turn)
        and (since is None or event.ts >= since)
        and isinstance(usd := event.data.get("usd"), int | float)
    )


def first_of_month(now: datetime | None = None) -> datetime:
    """Midnight of the first day of the month, on the clock of this computer."""
    local = (now or datetime.now(UTC)).astimezone()
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=None).astimezone()


def reason_for(setting: str, costs: "SessionCosts") -> str:
    """Which limit ended an answer, as the end of a sentence."""
    if setting == MONTH_SETTING:
        return f"it reached your limit of ${costs.session_max_usd:.2f} a month"
    return f"it reached your limit of ${costs.message_max_usd:.2f} for one answer"


def month_used_up(crud: "SessionCrud", session: str) -> str | None:
    """Why this Heinzel asks no AI on a key any more this month, as a sentence; None while it may."""
    limit = crud.costs().session_max_usd
    if billed(crud.repository.control_read(session).events, since=first_of_month()) < limit:
        return None
    return f"This Heinzel has reached your limit of ${limit:.2f} a month. It goes on next month, or when you raise it."


def limit_behind(crud: "SessionCrud", session: str, problem: str | None) -> str | None:
    """The setting that ends this problem, when it is the month's limit."""
    return MONTH_SETTING if problem and problem == month_used_up(crud, session) else None


@dataclass
class KeyLimit:
    """The limits of one turn whose answers a key pays for."""

    crud: "SessionCrud"
    session: str
    turn: str
    uncounted: bool = field(default=False, init=False)

    def check(self) -> None:
        """Let the next answer be asked for, or not.

        Raises:
            LimitReachedError: If the message or the month has reached its limit, or the last answer wasn't counted.
        """
        if self.uncounted:
            raise LimitReachedError(UNCOUNTED, 'Say "Go on" to carry on from here.', None)
        costs, events = self.crud.costs(), self.crud.repository.control_read(self.session).events
        if billed(events, since=first_of_month()) >= costs.session_max_usd:
            then = "It goes on next month, or when you raise the limit."
            raise LimitReachedError(reason_for(MONTH_SETTING, costs), then, MONTH_SETTING)
        if billed(events, turn=self.turn) >= costs.message_max_usd:
            then = 'Say "Go on" and it carries on from here, for as much again.'
            raise LimitReachedError(reason_for(MESSAGE_SETTING, costs), then, MESSAGE_SETTING)

    def add(self, usd: float) -> None:
        """Keep what one answer cost. When that fails the answer still counts for the person, but it is the last one."""
        try:
            with self.crud.repository.control_writer(self.session) as writer:
                writer.append(BILLED, turn=self.turn, data={"usd": usd})
        except Exception as exc:  # noqa: BLE001 - whatever it was, nobody knows any more what this turn costs
            self.uncounted = True
            log_event(logger, "heinzel.key_limit.uncounted", level=logging.WARNING, error=type(exc).__name__)
