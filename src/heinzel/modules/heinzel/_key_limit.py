"""What Heinzels may cost when a key pays for each answer: a message, a day of jobs, a month, all together (ADR 0202).

Before each request hz adds up what was paid against `[heinzel]` as it stands then, and writes the request down as the
most it can cost: into the Heinzel's own journal and into the sum of all Heinzels. When the answer comes, its price
takes that place. A request that times out, breaks off or ends with hz itself keeps the most, for it may be billed.
So a limit is passed by one request at most, whichever process asks. The jobs of one Heinzel have a day's limit too,
and what a key pays for them counts there (`_job_limit`).

What a plan covers is no bill and counts nothing here. A plugin that says neither who pays nor whose prices hold can't
be held to dollars; the most tokens of one turn hold it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._key_bills",
    "heinzel.modules.heinzel._key_total",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._turn_stop",
]

import logging
import secrets
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel import Config, SessionEvent
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._chat_access import key_pays
from heinzel.modules.heinzel._key_bills import ASKED, BILLED, billed
from heinzel.modules.heinzel._key_total import KeyTotal
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._turn_stop import stop_wanted
from heinzel.spec._ai_model_types import PluginModelError

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.kernel import AiModelsSource
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionCosts
    from heinzel.modules.heinzel._turn_use import TurnMeter

logger = logging.getLogger(__name__)

MESSAGE_SETTING: Final = "heinzel.message_max_usd"
MONTH_SETTING: Final = "heinzel.session_max_usd"
ALL_SETTING: Final = "heinzel.all_month_max_usd"
NEAR: Final = 0.8
"""From this share of a limit on a turn answers with what it has; the rest is for the answer itself."""
UNCOUNTED: Final = "hz could not keep what this answer costs, so it asks for no more"
_ONE_AT_A_TIME: Final = threading.Lock()
"""Looking at what was spent and writing down what comes are one step: helpers of one Heinzel ask at once."""


class LimitReachedError(PluginModelError):
    """The person's limit is reached; the message is the end of a sentence that says which one."""

    def __init__(self, reason: str, then: str, setting: str | None) -> None:
        """Say `reason`, then how it goes on, and which `setting` holds the limit."""
        super().__init__(reason)
        self.then = then
        self.setting = setting


def first_of_month(now: datetime | None = None) -> datetime:
    """Midnight of the first day of the month, on the clock of this computer."""
    local = (now or datetime.now(UTC)).astimezone()
    return local.replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=None).astimezone()


def limits_now() -> "SessionCosts":
    """The limits as the settings have them at this moment."""
    from heinzel.modules.heinzel._session_models import SessionCosts  # noqa: PLC0415 - most turns ask for no limit

    policy = Config.load(Path.home()).settings(HeinzelSettings, "heinzel")
    return SessionCosts(
        session_max_usd=policy.session_max_usd,
        message_max_usd=min(policy.session_max_usd, policy.all_month_max_usd, policy.message_max_usd),
        all_month_max_usd=policy.all_month_max_usd,
        jobs_day_max_usd=min(policy.session_max_usd, policy.all_month_max_usd, policy.jobs_day_max_usd),
    )


def costs_so_far(costs: "SessionCosts", events: Iterable[SessionEvent], now: datetime) -> "SessionCosts":
    """The limits, what a key paid for this month, and how many turns name no price."""
    events = list(events)
    unknown = sum(e.kind == "interactive.started" and e.data.get("billing") in {"plan", "api"} for e in events)
    return costs.model_copy(
        update={
            "spent_usd": round(billed(events, since=first_of_month(now)), 6),
            "unknown_turns": costs.unknown_turns + unknown,
        }
    )


def reason_for(setting: str, costs: "SessionCosts") -> str:
    """Which limit ended an answer, as the end of a sentence."""
    if setting == ALL_SETTING:
        return f"all Heinzels together reached your limit of ${costs.all_month_max_usd:.2f} a month"
    if setting == MONTH_SETTING:
        return f"it reached your limit of ${costs.session_max_usd:.2f} a month"
    return f"it reached your limit of ${costs.message_max_usd:.2f} for one answer"


def all_used_up(crud: "SessionCrud") -> str | None:
    """Why no Heinzel asks an AI on a key any more this month, as a sentence; None while they may."""
    limit = crud.costs().all_month_max_usd
    if KeyTotal(crud.repository).spent(first_of_month()) < limit:
        return None
    return (
        f"All Heinzels together have reached your limit of ${limit:.2f} a month. "
        "They go on next month, or when you raise it."
    )


def month_used_up(crud: "SessionCrud", session: str) -> str | None:
    """Why this Heinzel asks no AI on a key any more this month, as a sentence; None while it may."""
    limit = crud.costs().session_max_usd
    if billed(crud.repository.control_read(session).events, since=first_of_month()) < limit:
        return None
    return f"This Heinzel has reached your limit of ${limit:.2f} a month. It goes on next month, or when you raise it."


def used_up(crud: "SessionCrud", session: str) -> str | None:
    """Why no turn of this Heinzel starts on a key, as a sentence; None while one may."""
    return all_used_up(crud) or month_used_up(crud, session)


def limit_behind(crud: "SessionCrud", session: str, problem: str | None) -> str | None:
    """The setting that ends this problem, when it is a limit in dollars."""
    if not problem:
        return None
    if problem == all_used_up(crud):
        return ALL_SETTING
    return MONTH_SETTING if problem == month_used_up(crud, session) else None


def _all_reached(costs: "SessionCosts") -> LimitReachedError:
    then = "Your Heinzels go on next month, or when you raise the limit."
    return LimitReachedError(reason_for(ALL_SETTING, costs), then, ALL_SETTING)


@dataclass(frozen=True)
class Asked:
    """A request that is written down: its price takes the place of the most it can cost."""

    request: str
    month: datetime


@dataclass
class KeyLimit:
    """The limits of one turn whose answers a key pays for."""

    crud: "SessionCrud"
    session: str
    turn: str
    job: bool = False
    """Nobody wrote for this turn: it is a run of a job, or of a schedule."""
    run: str = ""
    """Which run of a job it is."""

    def ask(self, most: float) -> Asked:
        """Write down that the next request goes out and may cost `most`; without this it must not be sent.

        Raises:
            LimitReachedError: If a limit is reached, or hz can't keep what the request costs.
        """
        try:
            with _ONE_AT_A_TIME:
                costs = self.crud.costs()
                self._check(costs)
                asked = Asked(secrets.token_hex(16), first_of_month())
                self._add_to_all(costs, asked, most)
                self._keep(ASKED, asked, most)
        except LimitReachedError:
            raise
        except Exception as exc:  # noqa: BLE001 - what can't be written down is not sent
            log_event(logger, "heinzel.key_limit.uncounted", level=logging.WARNING, error=type(exc).__name__)
            raise LimitReachedError(UNCOUNTED, 'Say "Go on" to carry on from here.', None) from None
        return asked

    def near(self) -> bool:
        """Whether the turn should end with words now: most of what it may cost is gone, or one step more would pass it.

        The next step costs about what the last one did. False when hz can't tell.
        """
        try:
            costs = self.crud.costs()
            events = self.crud.repository.control_read(self.session).events
            spent = billed(events, turn=self.turn)
            last = next((e.data.get("usd") for e in reversed(events) if e.kind == BILLED and e.turn == self.turn), None)
            left = min(
                costs.message_max_usd - spent,
                costs.session_max_usd - billed(events, since=first_of_month()),
                costs.all_month_max_usd - KeyTotal(self.crud.repository).spent(first_of_month()),
            )
        except Exception as exc:  # noqa: BLE001 - the limit itself holds all the same
            log_event(logger, "heinzel.key_limit.not_told", level=logging.WARNING, error=type(exc).__name__)
            return False
        if not isinstance(last, int | float):
            return False
        return spent >= NEAR * costs.message_max_usd or last >= left

    def paid(self, asked: Asked, usd: float) -> None:
        """The price of a request is known; when it can't be kept, the most it can have cost goes on counting."""
        try:
            self._keep(BILLED, asked, usd)
            KeyTotal(self.crud.repository).paid(asked.month, asked.request, usd)
        except Exception as exc:  # noqa: BLE001 - the answer is there; the sum is too high, never too low
            log_event(logger, "heinzel.key_limit.price_not_kept", level=logging.WARNING, error=type(exc).__name__)

    def stopped(self) -> bool:
        """Whether the person pressed Stop on this turn, by the conversation's own record; False when hz can't tell."""
        try:
            return (
                not self.job and stop_wanted(self.crud.repository.control_read(self.session).events, self.turn) is True
            )
        except Exception as exc:  # noqa: BLE001 - then the most goes on counting
            log_event(logger, "heinzel.key_limit.stop_not_read", level=logging.WARNING, error=type(exc).__name__)
            return False

    def _check(self, costs: "SessionCosts") -> None:
        if KeyTotal(self.crud.repository).spent(first_of_month()) >= costs.all_month_max_usd:
            raise _all_reached(costs)
        events = self.crud.repository.control_read(self.session).events
        if billed(events, since=first_of_month()) >= costs.session_max_usd:
            then = "It goes on next month, or when you raise the limit."
            raise LimitReachedError(reason_for(MONTH_SETTING, costs), then, MONTH_SETTING)
        if billed(events, turn=self.turn) >= costs.message_max_usd:
            then = 'Say "Go on" and it carries on from here, for as much again.'
            raise LimitReachedError(reason_for(MESSAGE_SETTING, costs), then, MESSAGE_SETTING)

    def _add_to_all(self, costs: "SessionCosts", asked: Asked, most: float) -> None:
        limit, whose = costs.all_month_max_usd, {"session": self.session}
        if not KeyTotal(self.crud.repository).ask(asked.month, asked.request, most, limit, whose):
            raise _all_reached(costs)  # another Heinzel was faster

    def _keep(self, kind: str, asked: Asked, usd: float) -> None:
        with self.crud.repository.control_writer(self.session) as writer:
            whose = {"job": True} if self.job else {}
            data: dict[str, JsonValue] = {"usd": usd, **whose, **({"run_id": self.run} if self.run else {})}
            writer.append(kind, turn=self.turn, key=asked.request, data=data)


def key_limit_of(
    crud: "SessionCrud", meter: "TurnMeter", source: "AiModelsSource", job: "JobTurn | None"
) -> KeyLimit | None:
    """The limits of one turn; None where no key pays, or the plugin doesn't say so."""
    if not key_pays(source):
        return None
    run = job.run_id if job is not None else ""
    return KeyLimit(crud, meter.session, meter.turn, job=meter.cause == "scheduled", run=run)
