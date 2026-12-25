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

from heinzel import Adapters, AiAccess, Module, UsageLog
from heinzel.kernel import CapabilityView
from heinzel.modules.ai._models import EffortChoice, ModelChoice, ModelList
from heinzel.modules.ai._models import models as listed
from heinzel.modules.ai._usage import (
    AiSettings,
    Dimension,
    Period,
    UsageLedger,
    UsageReport,
    UsageRow,
    UsageTotal,
    report,
)

module = Module("ai", "How hz reaches AI, and what it spends: tokens and cost per run.", inspects=["ai-access:read"])
module.settings(AiSettings)
module.service(UsageLedger)
module.service(UsageLog, UsageLedger)  # runs record through the protocol; nothing imports this module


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
def usage(
    ledger: UsageLedger,
    settings: AiSettings,
    period: Annotated[
        Period,
        Field(description="`today` (since local midnight), `week` (the last seven days) or `month` (since the 1st)."),
    ] = "today",
    by: Annotated[
        Dimension, Field(description="Break down by `access`, `model`, `heinzel`, `cause` or `job`.")
    ] = "model",
) -> UsageReport:
    """Show the tokens and cost of AI runs today, this week and this month, by model, Heinzel, job, cause or access."""
    return report(ledger, settings, period, by)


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


__all__ = ["AiSettings", "EffortChoice", "ModelChoice", "ModelList", "UsageLedger", "UsageReport", "module"]
