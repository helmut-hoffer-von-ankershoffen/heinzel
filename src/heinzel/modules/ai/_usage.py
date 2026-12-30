"""What runs spent: a local ledger of tokens and cost per run, and the reports `hz ai usage` and the footer read.

One JSON line per run or request in `<state_dir>/ai/usage.jsonl`, readable by this user only: counts, ids, the cause,
and the names of the Heinzel and its job, never prompt or answer text. Lines older than KEEP are dropped when the file
grows past LIMIT bytes. Of a Heinzel deleted for good only the numbers stay (`heinzel.services.ai._usage_gone`).
"""

__lazy_modules__ = [
    "heinzel.modules.ai.access._models",
]

import contextlib
import json
import logging
import os
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import ClassVar, Final, Literal

from pydantic import Field, ValidationError

from heinzel import Config, ModuleSettings, Settings, UsageEntry, UsageLog
from heinzel.kernel._logging import log_event
from heinzel.modules.ai.access._models import Bindings
from heinzel.services.ai._from_cache import FromCache, told
from heinzel.services.ai._usage_gone import FILE, ITS_JOBS, ends_in_half_a_line, put_whole, usage_lock, without_the_gone
from heinzel.services.core._durable_state import StateUnreadableError, read_text, refused_once
from heinzel.services.core._heinzel_news import tell
from heinzel.spec._model import BaseModel

logger = logging.getLogger(__name__)

KEEP = timedelta(days=60)
LIMIT = 4 * 1024 * 1024
Period = Literal["today", "week", "month"]
Dimension = Literal["access", "model", "heinzel", "cause", "job"]
_ON_A_TRIGGER: Final = "A task on a trigger"
DIMENSIONS: tuple[Dimension, ...] = ("access", "model", "heinzel", "cause", "job")


class AiSettings(ModuleSettings):
    """Settings of the ai module: the `[ai]` table or `HZ_AI__*` variables. A project `hz.toml` can't set them."""

    daily_budget_usd: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
        title="Daily AI budget",
        description="What you mean to spend on AI a day, in US dollars: the footer's meter fills against it and turns "
        "amber at 75% and red at 100%. What a subscription covers doesn't count. Nothing is stopped by it; each run "
        "keeps its own cap.",
        json_schema_extra={"x-unit": "usd"},
    )
    on_this_mac: bool = Field(
        default=True,
        title="On this Mac: headings and topics",
        description="Headings, topics and moods are worked out on this computer, by a small model. It costs nothing, "
        "and with Apple's model or hz's own plugin no text leaves this Mac. Switched off, simple rules do it.",
        json_schema_extra={"x-live": True},  # the service is built anew when it changes
    )
    model_on_this_mac: Literal["auto", "apple", "open"] = Field(
        default="auto",
        title="Which model on this Mac",
        description="The better one is the small open model once it is downloaded, until then Apple's. Fix one, and "
        "simple rules do the work while it isn't there.",
        json_schema_extra={
            "x-live": True,
            "x-labels": {"auto": "The better one", "apple": "Apple's model", "open": "Small open model"},
        },
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"daily_budget_usd", "model_on_this_mac", "on_this_mac"})


class UsageRow(BaseModel):
    """What one access option, model, Heinzel, cause or job spent in the period."""

    key: str = Field(
        description="The access option, model or cause; for a Heinzel the id of its chat, for a job that id, `/` and "
        "the job's; `unknown` when not reported."
    )
    name: str = Field(description="What people call it: the latest name of the Heinzel or job, else the key.")
    of: str | None = Field(default=None, description="For a job, the name of its Heinzel.")
    runs: int = Field(description="Runs counted; all requests for one answer are one run.")
    tokens: int = Field(description="Every token moved, cache reads and writes included.")
    input_tokens: int = Field(description="Tokens sent, without cache reads.")
    output_tokens: int = Field(description="Tokens produced.")
    cost_usd: float = Field(description="What the runs that report a cost cost, or are worth on a plan, in US dollars.")
    covered_usd: float = Field(
        description="The part of `cost_usd` that a subscription covers: nobody is billed for it."
    )
    unpriced: int = Field(description="Requests that reported no cost, so the cost is at least `cost_usd`.")


class UsageTotal(BaseModel):
    """What a period spent in all."""

    since: datetime = Field(
        description="The start of the period, in UTC: local midnight today, seven days ago, or the first of the month."
    )
    runs: int = Field(description="Runs counted; all requests for one answer are one run.")
    tokens: int = Field(description="Every token moved.")
    cost_usd: float = Field(description="What the priced runs cost, or are worth on a plan, in US dollars.")
    covered_usd: float = Field(
        description="The part of `cost_usd` that a subscription covers: nobody is billed for it."
    )
    unpriced: int = Field(description="Requests that reported no cost.")
    cached_tokens: int = Field(default=0, ge=0, description="Tokens read from the token cache of an AI.")
    new_tokens: int = Field(
        default=0, ge=0, description="Tokens read anew by the AIs that say what came from their cache; the others' not."
    )


class UsageReport(BaseModel):
    """Tokens and cost of today, the week and the month, and one period broken down by each dimension."""

    period: Period = Field(
        description="The period the breakdowns cover: `today`, `week` (the last seven days) or `month` (since the 1st)."
    )
    by: Dimension = Field(description="The breakdown the CLI shows; all of them are in `breakdowns`.")
    today: UsageTotal = Field(description="Since local midnight.")
    week: UsageTotal = Field(description="The last seven days.")
    month: UsageTotal = Field(description="Since the first of this month.")
    budget_usd: float = Field(description="`[ai] daily_budget_usd`, what today's meter fills against.")
    level: float = Field(
        description="What today is billed, without what a plan covers, against the daily budget, 0 to 1, for a meter."
    )
    tone: Literal["ok", "warn", "over"] = Field(description="`ok` below 75% of the budget, `warn` to 100%, `over`.")
    label: str = Field(description="A short label for a status item, e.g. `182k tok`.")
    breakdowns: dict[Dimension, list[UsageRow]] = Field(
        description="The period's rows by access, model, Heinzel, cause and job, most tokens first."
    )


def compact(tokens: int) -> str:
    """`182k tok`, `1.2M tok`, `950 tok`."""
    if tokens >= 1_000_000:  # noqa: PLR2004 - a million
        return f"{tokens / 1_000_000:.1f}M tok"
    if tokens >= 1_000:  # noqa: PLR2004 - a thousand
        return f"{tokens / 1_000:.0f}k tok" if tokens >= 10_000 else f"{tokens / 1_000:.1f}k tok"  # noqa: PLR2004
    return f"{tokens} tok"


class UsageLedger(UsageLog):
    """The usage log hz keeps on this machine (ADR 0057)."""

    def __init__(self, settings: Settings, config: Config) -> None:
        """Keep the ledger in the state directory; `config` is the kernel's, which names the AI access in use."""
        self.path = settings.state_dir / "ai" / FILE
        self._config = config

    def _access(self) -> str | None:
        """The AI access in use, as the kernel's configuration says (the daemon's or web head's, not the cwd's)."""
        try:
            return self._config.settings(Bindings, "capabilities").ai_access
        except Exception:  # noqa: BLE001 - a broken value never fails a run's recording
            return None

    def record(self, entry: UsageEntry) -> None:
        """Append `entry`, with the AI access in use when it doesn't name one; never raises."""
        try:
            if entry.access is None:
                entry = entry.model_copy(update={"access": self._access()})
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with usage_lock(self.path.parent):  # a lock file of its own: the cut replaces the file itself
                line = without_the_gone(self.path.parent, entry.session, _line(entry)) + "\n"
                if ends_in_half_a_line(self.path):
                    line = "\n" + line
                descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                with os.fdopen(descriptor, "a", encoding="utf-8") as file:
                    file.write(line)
                if self.path.stat().st_size > LIMIT:
                    self._prune()
            if (
                entry.session
            ):  # told when it can be read: the end of the answer or run is told on its own, before or after
                tell(self.path.parent.parent, entry.session, "cost")
        except StateUnreadableError as refused:  # the cut waits for the next record; said once
            refused_once(refused, self.path)
        except Exception as exc:  # noqa: BLE001 - recording never fails the run it records
            log_event(logger, "ai.usage.record_failed", level=logging.WARNING, error=type(exc).__name__)

    def _prune(self) -> None:
        cutoff = datetime.now(UTC) - KEEP
        # The newest lines within KEEP, and never more than half the limit, so a busy ledger isn't rewritten each run.
        text = read_text(self.path, "The AI cost file")  # unreadable: no cut now, the file only grows until it is
        kept = [_line(e) for e in self._parsed(text or "") if e.at >= cutoff]
        kept += self._foreign(text or "")
        while kept and sum(len(line) + 1 for line in kept) > LIMIT // 2:
            kept = kept[len(kept) // 4 or 1 :]
        put_whole(self.path, "".join(f"{line}\n" for line in kept).encode())

    def entries(self, since: datetime | None = None) -> list[UsageEntry]:
        """The entries since `since` (all when none); unreadable lines are skipped."""
        try:
            text = self.path.read_text(encoding="utf-8", errors="replace")  # a line may end inside a letter
        except OSError:
            return []
        return self._parsed(text, since)

    @staticmethod
    def _foreign(text: str) -> list[str]:
        """The lines that are JSON but don't fit this version (a cost line of a newer hz): they stay, as they are."""
        found: list[str] = []
        for line in text.split("\n"):  # a text in it may hold other line breaks as they are
            try:
                row = json.loads(line)
            except ValueError:
                continue  # a torn line is no entry
            try:
                UsageEntry.model_validate(row)
            except ValidationError:
                found.append(line)  # valid JSON, other fields: a newer hz wrote it
        return found

    @staticmethod
    def _parsed(text: str, since: datetime | None = None) -> list[UsageEntry]:
        found: list[UsageEntry] = []
        for line in text.split("\n"):
            with contextlib.suppress(ValidationError, ValueError):
                entry = UsageEntry.model_validate_json(line)
                if since is None or entry.at >= since:
                    found.append(entry)
        return found


def _line(entry: UsageEntry) -> str:
    """The entry without what it doesn't say: a Heinzel that works every hour writes many of them."""
    return entry.model_dump_json(exclude_defaults=True)


def _key(entry: UsageEntry, dimension: Dimension) -> str:
    """A Heinzel is told by its chat, for it can be renamed; its jobs too, for two Heinzels can have the same one."""
    key: str = getattr(entry, dimension) or "unknown"
    if entry.session is None or dimension not in {"heinzel", "job"}:
        return key
    return entry.session if dimension == "heinzel" else f"{entry.session}/{key}"


def for_an_agent(entries: Iterable[UsageEntry]) -> list[UsageEntry]:
    """The entries without those of tasks on a trigger, which have a job and no title (ADR 0264).

    When and how often such a one ran says when something turned, such as that somebody came home.
    """
    return [entry for entry in entries if not entry.job or entry.job_title]


def _name(entry: UsageEntry, dimension: Dimension) -> str:
    if dimension == "job" and entry.job not in {"", ITS_JOBS} and not entry.job_title:
        return _ON_A_TRIGGER
    return (entry.job_title if dimension == "job" else getattr(entry, dimension)) or _key(entry, dimension)


def with_titles(said: UsageReport, titles: Mapping[str, str]) -> UsageReport:
    """The report for the person, with what their tasks on a trigger are called now; the file doesn't hold that."""
    jobs = [
        row.model_copy(update={"name": titles[row.key]}) if row.name == _ON_A_TRIGGER and row.key in titles else row
        for row in said.breakdowns["job"]
    ]
    return said.model_copy(update={"breakdowns": {**said.breakdowns, "job": jobs}})


def _runs(entries: Iterable[UsageEntry]) -> int:
    return len({e.turn or id(e) for e in entries})


def _dollars(entries: Iterable[UsageEntry]) -> float:
    return round(sum(e.cost_usd or 0.0 for e in entries), 6)


def _covered(entries: Iterable[UsageEntry]) -> float:
    return _dollars(e for e in entries if e.billing == "plan")


def total(entries: Iterable[UsageEntry], since: datetime) -> UsageTotal:
    """The sum of `entries` from `since`."""
    chosen = [e for e in entries if e.at >= since]
    by_ai: dict[tuple[str | None, str | None], FromCache] = defaultdict(FromCache)
    for entry in chosen:
        by_ai[entry.access or entry.runner, entry.model] = by_ai[entry.access or entry.runner, entry.model].plus(entry)
    cache = told(by_ai.values())
    return UsageTotal(
        since=since,
        runs=_runs(chosen),
        tokens=sum(e.tokens for e in chosen),
        cost_usd=_dollars(chosen),
        covered_usd=_covered(chosen),
        unpriced=sum(1 for e in chosen if e.cost_usd is None),
        cached_tokens=cache.cached,
        new_tokens=cache.new,
    )


def breakdown(entries: Iterable[UsageEntry], dimension: Dimension) -> list[UsageRow]:
    """`entries` summed by `dimension`, most tokens first; what was no run of a job isn't in that breakdown."""
    groups: dict[str, list[UsageEntry]] = defaultdict(list)
    for entry in entries:
        if dimension != "job" or entry.job:
            groups[_key(entry, dimension)].append(entry)
    rows = [
        UsageRow(
            key=key,
            name=_name(group[-1], dimension),
            of=group[-1].heinzel if dimension == "job" else None,
            runs=_runs(group),
            tokens=sum(e.tokens for e in group),
            input_tokens=sum(e.input_tokens for e in group),
            output_tokens=sum(e.output_tokens for e in group),
            cost_usd=_dollars(group),
            covered_usd=_covered(group),
            unpriced=sum(1 for e in group if e.cost_usd is None),
        )
        for key, group in groups.items()
    ]
    return sorted(rows, key=lambda row: (-row.tokens, row.key))


def midnight(now: datetime) -> datetime:
    """Local midnight of `now`'s day, in UTC."""
    local = now.astimezone()
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def first_of_month(now: datetime) -> datetime:
    """Local midnight of the first day of `now`'s month, in UTC."""
    return midnight(now.astimezone().replace(day=1))


def report(  # noqa: PLR0913 - what is asked, and who asks when
    ledger: UsageLedger,
    settings: AiSettings,
    period: Period,
    by: Dimension,
    now: datetime | None = None,
    *,
    whole: bool = True,
) -> UsageReport:
    """The totals of each period, the chosen one's breakdowns, and today's level against the daily budget.

    `whole`: with the tasks on a trigger, for the person.
    """
    now = now or datetime.now(UTC)
    starts = {"today": midnight(now), "week": now - timedelta(days=7), "month": first_of_month(now)}
    entries = ledger.entries(since=min(starts.values()))
    entries = entries if whole else for_an_agent(entries)
    today, week, month = (total(entries, start) for start in starts.values())
    chosen = [e for e in entries if e.at >= starts[period]]
    ratio = (today.cost_usd - today.covered_usd) / settings.daily_budget_usd
    tone: Literal["ok", "warn", "over"] = "over" if ratio >= 1 else "warn" if ratio >= 0.75 else "ok"  # noqa: PLR2004
    return UsageReport(
        period=period,
        by=by,
        today=today,
        week=week,
        month=month,
        budget_usd=settings.daily_budget_usd,
        level=min(ratio, 1.0),
        tone=tone,
        label=compact(today.tokens),
        breakdowns={dimension: breakdown(chosen, dimension) for dimension in DIMENSIONS},
    )


__all__ = ["AiSettings", "UsageLedger", "UsageReport", "UsageRow", "UsageTotal", "compact", "report", "with_titles"]
