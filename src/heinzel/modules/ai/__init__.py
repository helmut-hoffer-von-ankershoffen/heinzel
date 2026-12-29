"""The ai module: how hz reaches AI and what it spends (ADR 0057).

Its submodule `access` lists the AI access options installed on this machine (Claude Code, a company gateway, a model
API through Pydantic AI, ones plugins add), says which one is in use and whether each is signed in, tests one on
request and switches between them. `hz ai models` lists the models and efforts of the one in use, for the chat's
picker. The module itself keeps what every run spent (`UsageLog`) and reports it with `hz ai usage`.
"""

__lazy_modules__ = [
    "heinzel.modules.ai._models",
]

from typing import Annotated

from pydantic import Field
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import Adapters, AiAccess, Check, CurrentUser, Kernel, Module, Progress, UsageLog
from heinzel.kernel import CapabilityView
from heinzel.modules.ai._models import EffortChoice, ModelChoice, ModelList
from heinzel.modules.ai._models import models as listed
from heinzel.modules.ai._on_this_mac import (
    OnThisMac,
    SwitchedMind,
    fetch_and_wait,
    render_on_this_mac,
    the_open_model,
)
from heinzel.modules.ai._on_this_mac import check as mind_check
from heinzel.modules.ai._on_this_mac import on_this_mac as mind_now
from heinzel.modules.ai._usage import (
    AiSettings,
    Dimension,
    Period,
    UsageLedger,
    UsageReport,
    UsageRow,
    UsageTotal,
    report,
    with_titles,
)
from heinzel.services.ai._local_mind import LocalMind
from heinzel.services.ai._who_reads import an_agent_reads
from heinzel.spec._trigger_tasks import TriggerTasks

module = Module("ai", "How hz reaches AI, and what it spends: tokens and cost per run.", inspects=["ai-access:read"])
module.settings(AiSettings)
module.service(UsageLedger)
module.service(UsageLog, UsageLedger)  # runs record through the protocol; nothing imports this module
module.service(LocalMind, SwitchedMind)  # headings, topics and moods, worked out on this computer (ADR 0235)


PERIODS: dict[Period, str] = {"today": "Today", "week": "Last 7 days", "month": "This month"}


def _billed(total: UsageTotal | UsageRow) -> float:
    return max(0.0, total.cost_usd - total.covered_usd)


def _money(total: UsageTotal | UsageRow) -> str:
    """What was billed, and beside it, marked, what a plan covers."""
    billed, more = _billed(total), "+" if total.unpriced else ""
    parts = [f"${billed:.2f}{more}"] if billed or not total.covered_usd else []
    return " and ".join([*parts, *([f"~${total.covered_usd:.2f}"] if total.covered_usd else [])])


def render(result: UsageReport) -> RenderableType:
    """Today, this week and this month, today against the daily budget, and the period by the chosen dimension."""
    of = f" of ${result.budget_usd:.2f}" if _billed(result.today) or not result.today.covered_usd else ""
    head = Text(
        f"Today {result.today.tokens:,} tokens · {_money(result.today)}{of} · "
        f"this week {result.week.tokens:,} tokens · {_money(result.week)} · this month {_money(result.month)}",
        style={"ok": "green", "warn": "yellow", "over": "red"}[result.tone],
    )
    rows = result.breakdowns[result.by]
    table = Table(box=None, pad_edge=False)
    for column in (result.by.title(), "Runs", "Tokens", "In", "Out", "Cost"):
        table.add_column(column, justify="left" if column == result.by.title() else "right")
    for row in rows:
        name = f"{row.name} ({row.of})" if row.of else row.name
        table.add_row(
            name, str(row.runs), f"{row.tokens:,}", f"{row.input_tokens:,}", f"{row.output_tokens:,}", _money(row)
        )
    parts: list[RenderableType] = [head, Text(f"{PERIODS[result.period]} by {result.by}:")]
    parts.append(table if rows else Text("  nothing recorded"))
    totals = (result.today, result.week, result.month)
    if any(total.covered_usd for total in totals):
        parts.append(Text("~ your plan covers it: what it would be worth at list prices.", style="dim"))
    if any(total.unpriced for total in totals):
        parts.append(Text("+ some runs reported no cost, so the cost is at least what is shown.", style="dim"))
    return Group(*parts)


# What you spent is yours: the CLI, MCP and the web head (behind its session token), never the unauthenticated REST
# head (ADR 0039).
@module.operation(render=render, heads={"cli", "mcp", "web"})
def usage(  # noqa: PLR0913, PLR0917 - the ledger, whose words go to whom, and what is asked
    ledger: UsageLedger,
    settings: AiSettings,
    current: CurrentUser,
    kernel: Kernel,
    period: Annotated[
        Period,
        Field(description="`today` (since local midnight), `week` (the last seven days) or `month` (since the 1st)."),
    ] = "today",
    by: Annotated[
        Dimension, Field(description="Break down by `access`, `model`, `heinzel`, `cause` or `job`.")
    ] = "model",
) -> UsageReport:
    """Show what AI runs used and cost today, this week and this month, by model, Heinzel, job or cause."""
    whole = not an_agent_reads(current)
    said = report(ledger, settings, period, by, whole=whole)
    return with_titles(said, kernel.resolve(TriggerTasks).titles()) if whole and kernel.provides(TriggerTasks) else said


def render_models(result: ModelList) -> RenderableType:
    """The AI access in use, its models and its efforts."""
    plan = " · uses your plan" if result.billing == "plan" else ""
    parts: list[RenderableType] = [Text(f"{result.title or 'No AI access'}{plan}", style="bold")]
    if result.models:
        parts.append(Text("Models: " + ", ".join(model.name for model in result.models)))
    if result.efforts:
        table = Table(box=None, pad_edge=False, show_header=False)
        for effort in result.efforts:
            extra = " (recommended)" if effort.recommended else (f" ({effort.warning})" if effort.warning else "")
            table.add_row(Text(effort.name), Text(effort.title + extra, style="dim"))
        parts += [Text("Efforts:"), table]
    if result.note:
        parts.append(Text(result.note, style="yellow"))
    return Group(*parts)


# What is installed and how it is billed is the person's own: the CLI, MCP and the web head, never the
# unauthenticated REST head (ADR 0039).
@module.operation(render=render_models, heads={"cli", "mcp", "web"})
def models(options: Adapters[AiAccess], view: CapabilityView) -> ModelList:
    """List the models and efforts of the AI access in use, to pick from with `hz chat send --model`."""
    return listed(options, view)


Metered = Annotated[bool, Field(description="Download on a phone's connection too, which may cost you.")]


@module.operation(render=render_on_this_mac, heads={"cli", "web"}, audience="everyday")
def on_this_mac(kernel: Kernel, mind: LocalMind, settings: AiSettings) -> OnThisMac:
    """Say which model on this Mac makes headings and topics, or why rules do, and how far a download is."""
    return mind_now(kernel, mind, settings)


@module.operation(read_only=False, heads={"cli"}, audience="everyday", agents="never", render=render_on_this_mac)
def get_model(
    kernel: Kernel, mind: LocalMind, settings: AiSettings, progress: Progress, metered: Metered = False
) -> OnThisMac:
    """Download the small open model to this Mac, or go on where it stopped, and wait until it is ready.

    Raises:
        HeinzelError: If no plugin brings one, or it can't be made ready; the message says why.
    """
    fetch_and_wait(the_open_model(kernel), progress, metered=metered)
    return mind_now(kernel, mind, settings)


@module.operation(read_only=False, heads={"web"}, audience="everyday", agents="never")
def fetch_model(kernel: Kernel, mind: LocalMind, settings: AiSettings, metered: Metered = False) -> OnThisMac:
    """Begin to download the small open model, or go on with it; `on-this-mac` says how far it is.

    Raises:
        HeinzelError: If no plugin brings one.
    """
    the_open_model(kernel).fetch(metered=metered)
    return mind_now(kernel, mind, settings)


@module.operation(read_only=False, heads={"cli", "web"}, audience="everyday", agents="never", render=render_on_this_mac)
def remove_model(kernel: Kernel, mind: LocalMind, settings: AiSettings) -> OnThisMac:
    """Remove the small open model from this Mac and give its space back; a download that runs is stopped.

    Raises:
        HeinzelError: If no plugin brings one.
    """
    the_open_model(kernel).remove()
    return mind_now(kernel, mind, settings)


@module.health
def health(mind: LocalMind) -> list[Check]:
    """Who makes headings and topics on this computer; the rules do the same work, so it is never a fault."""
    return [mind_check(mind)]


__all__ = [
    "AiSettings",
    "EffortChoice",
    "ModelChoice",
    "ModelList",
    "OnThisMac",
    "UsageLedger",
    "UsageReport",
    "module",
]
