"""What one turn used: every request goes into the ledger with whose it was, and their sum stands with the answer.

A turn asks its model several times, and a request that failed was used all the same. So each one is written down at
once, by the bridge to Claude Code or by the guard of a plugin's model, and the sum is made from what was written.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._rule_marks",
]

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from heinzel import UsageEntry
from heinzel.kernel import UsageCause
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._rule_marks import is_ruled
from heinzel.spec._agent_models import Billing
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import BackendBinding
    from heinzel.services.core._claude_wire import ClaudeUse

logger = logging.getLogger(__name__)


class TurnUse(BaseModel):
    """What the AI read and wrote for one answer, all its requests together."""

    requests: int = Field(ge=1, description="How often the AI was asked.")
    model: str | None = Field(default=None, description="The model that wrote most of it, when reported.")
    input_tokens: int = Field(default=0, ge=0, description="Tokens it read anew.")
    cache_read_tokens: int = Field(default=0, ge=0, description="Tokens it read again from its cache, at a tenth.")
    cache_write_tokens: int = Field(default=0, ge=0, description="Tokens it read and kept in its cache.")
    output_tokens: int = Field(default=0, ge=0, description="Tokens it wrote.")


@dataclass
class TurnMeter:
    """Counts the requests of one turn, for `write` and for the answer."""

    session: str
    turn: str
    cause: UsageCause
    write: Callable[[UsageEntry], None] | None = None
    heinzel: str | None = None
    job: str | None = None
    job_title: str | None = None
    counted: Callable[[float | None], None] | None = None
    """Hears what each request was worth, for the day's limit of a Heinzel's jobs (ADR 0203)."""
    asked: str | None = None
    """The model that was chosen of a plugin's; the one that answers may call itself otherwise."""
    gone: str | None = field(default=None, init=False)
    """The model that was asked for, once the AI has answered that there is none (ADR 0256)."""
    entries: list[UsageEntry] = field(default_factory=list[UsageEntry], init=False)
    own: list[UsageEntry] = field(default_factory=list[UsageEntry], init=False)
    """Those of the answer itself. A search runs on a small model of its own, so only these say which model answers."""
    read: int = field(default=0, init=False)
    """How many tokens the AI had before it when it answered last, whatever its cache held of them."""
    searches_usd: float = field(default=0.0, init=False)
    """What a search service bills for this answer; no request to an AI (ADR 0226)."""

    def record(self, entry: UsageEntry, *, beside: bool = False) -> None:
        """Keep one request; a ledger that fails is logged, never a failed answer.

        `beside`: it was not for the answer itself, such as a search the AI made, so it says nothing about `read`
        and `own`.
        """
        entry = self._ours(entry)
        self.entries.append(entry)
        if not beside:
            self.own.append(entry)
            self.read = entry.input_tokens + entry.cache_read_tokens + entry.cache_write_tokens
        self._write(entry)
        if self.counted is not None:
            self.counted(entry.cost_usd)

    def searched(self, service: str, usd: float) -> None:
        """Keep what a search service bills for one search: a line in the ledger, and no request to an AI."""
        self.searches_usd += usd
        at = datetime.now(UTC)
        self._write(self._ours(UsageEntry(at=at, cause=self.cause, access=service, billing="api", cost_usd=usd)))

    def _ours(self, entry: UsageEntry) -> UsageEntry:
        """The entry with whose it is."""
        whose = {
            "session": self.session,
            "turn": self.turn,
            "heinzel": self.heinzel,
            "job": self.job,
            "job_title": self.job_title,
        }
        # A process that began before an update holds an entry without some of these fields (ADR 0180).
        return entry.model_copy(update={key: value for key, value in whose.items() if key in UsageEntry.model_fields})

    def _write(self, entry: UsageEntry) -> None:
        try:
            if self.write is not None:
                self.write(entry)
        except Exception as exc:  # noqa: BLE001 - the answer is worth more than its line in the ledger
            log_event(logger, "ai.usage.record_failed", level=logging.WARNING, error=type(exc).__name__)

    def claude(self, use: "ClaudeUse", *, beside: bool = False) -> None:
        """Keep one request of the Claude Code bridge, which works only with a plan's login; `beside` as `record`."""
        self.record(
            UsageEntry(
                at=datetime.now(UTC),
                cause=self.cause,
                access="claude-code",
                billing="plan",
                model=use.model,
                input_tokens=use.input_tokens,
                output_tokens=use.output_tokens,
                cache_read_tokens=use.cache_read_tokens,
                cache_write_tokens=use.cache_write_tokens,
                cost_usd=use.cost_usd,
            ),
            beside=beside,
        )
        if not beside:
            self.read = use.at_once or self.read

    @property
    def used(self) -> TurnUse | None:
        """The sum so far; None when no request said what it used."""
        if not self.entries:
            return None
        return TurnUse(
            requests=len(self.entries),
            model=max(self.own, key=lambda entry: entry.output_tokens).model if self.own else None,
            input_tokens=sum(entry.input_tokens for entry in self.entries),
            cache_read_tokens=sum(entry.cache_read_tokens for entry in self.entries),
            cache_write_tokens=sum(entry.cache_write_tokens for entry in self.entries),
            output_tokens=sum(entry.output_tokens for entry in self.entries),
        )

    @property
    def cost_usd(self) -> float | None:
        """What it cost, or is worth on a plan; None when that isn't known of every request.

        A search service sends a bill of its own, which is no part of what a plan's answer is worth.
        """
        costs = [entry.cost_usd for entry in self.entries]
        if not costs or None in costs:
            return None
        billed = self.searches_usd if self.billing == "api" else 0
        return round(sum(cost for cost in costs if cost is not None) + billed, 6)

    @property
    def known_usd(self) -> float | None:
        """What the requests that name a price come to; None when none of them does."""
        costs = [entry.cost_usd for entry in self.entries if entry.cost_usd is not None]
        return round(sum(costs), 6) if costs else None

    @property
    def billing(self) -> Billing | None:
        """How the way that answered is paid, when it says so."""
        return next((entry.billing for entry in reversed(self.entries) if entry.billing is not None), None)


def meter_of(  # noqa: PLR0913, PLR0917 - whose turn it is, and where its requests are written down
    crud: "SessionCrud",
    session: str,
    turn: str,
    cause: UsageCause,
    write: Callable[[UsageEntry], None] | None,
    job: "JobTurn | None",
) -> TurnMeter:
    """The meter of one turn, with the Heinzel's name; a run of a `job` keeps it too, for a failed run has used some."""
    helper = notice_helper(crud, session, "what a turn used")
    meter = TurnMeter(session, turn, cause, write, heinzel=helper.name if helper is not None else None)
    if job is not None:
        from heinzel.modules.heinzel._job_limit import keep_use  # noqa: PLC0415 - only a run counts for the day

        # No title says that it was a task on a trigger: an agent then hears of no such run (`_usage.for_an_agent`).
        meter.job, meter.job_title = job.job_id, None if is_ruled(crud, session, job.run_id) else job.title
        meter.counted = partial(keep_use, crud, session, job.job_id, job.run_id)
        job.meters.append(meter)
    return meter


def paid_by(binding: "BackendBinding") -> Literal["plan", "api"]:
    """What the way to the AI says; else a plugin's models (mode `api`) bill per token and a CLI model is a plan."""
    return getattr(binding, "billing", None) or ("api" if binding.mode == "api" else "plan")


def price_of(meter: TurnMeter | None, binding: "BackendBinding | None") -> dict[str, Any]:
    """What the answer says of its price: `billing`, `used` and `cost_usd`."""
    billing = paid_by(binding) if binding is not None else None
    if meter is None:
        return {"billing": billing}
    return {"billing": meter.billing or billing, "used": meter.used, "cost_usd": meter.cost_usd}
