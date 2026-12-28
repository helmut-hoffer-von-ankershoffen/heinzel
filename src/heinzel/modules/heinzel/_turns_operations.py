"""How the answers of a Heinzel went by model, version and effort, for people, commands, the API and agents over MCP.

The Heinzel itself has the same as a tool of its turns (`_turns_compared`). An agent sees the numbers and no title of a
job, for that is somebody's words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_tracked",
    "heinzel.modules.heinzel._turns_compared",
]

from typing import Annotated, Final

from pydantic import Field
from rich.console import RenderableType

from heinzel import CurrentUser, Module
from heinzel.modules.heinzel._job_operations import Identity
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_tracked import Kind
from heinzel.modules.heinzel._turns_compared import DAYS, MOST_DAYS, TurnsAlike, TurnsCompared, compare

HEADS: Final = frozenset({"cli", "web", "api-private", "mcp-stdio"})
_KINDS: Final[dict[Kind, str]] = {"chat": "In the chat", "job": "Job", "helper": "Sub-Heinzels"}

_NO_EFFORT: Final = {False: "takes no effort", True: "no effort chosen", None: "effort not recorded"}


def _lines(group: TurnsAlike) -> list[str]:
    where = f"{_KINDS[group.kind]}{f' “{group.job}”' if group.job else ''}"
    effort = group.effort or _NO_EFFORT[group.takes_effort]
    version = f" ({group.version})" if group.version and group.version != group.model else ""
    lines = [f"{where}: {group.model}{version}, {effort}", f"  {group.turns} turn{'s' if group.turns != 1 else ''}"]
    if group.seconds is not None:
        lines[-1] += f", {group.seconds.middle:.0f} s in the middle, {group.seconds.slow:.0f} s for a slow one"
    if group.input_tokens is not None and group.output_tokens is not None:
        lines.append(f"  {group.input_tokens.middle:.0f} tokens read, {group.output_tokens.middle:.0f} written")
    if group.cost_usd is not None:
        lines.append(f"  ${group.cost_usd.middle:.2f} each at list prices")
    lines.append(f"  {group.calls} tool calls, {group.calls_failed} failed")
    lines.append("  Ended: " + ", ".join(f"{how} {count}" for how, count in sorted(group.ended.items())))
    signs = {
        "another model answered": group.other_answered,
        "asked again": group.asked_again,
        "question changed": group.question_changed,
        "taken back": group.undone,
        "card refused": group.refused_cards,
    }
    if any(signs.values()):
        lines.append("  " + ", ".join(f"{what} {count}" for what, count in signs.items() if count))
    return lines


def _render(result: TurnsCompared) -> RenderableType:
    from rich.text import Text  # noqa: PLC0415 - only a terminal needs it

    return Text("\n".join([*(line for group in result.groups for line in _lines(group)), *result.notes]))


def register_turns_operations(module: Module) -> None:
    """Declare the one operation; it only reads."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def turns_compare(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        days: Annotated[int, Field(ge=1, le=MOST_DAYS, description="How many days back.")] = DAYS,
        kind: Annotated[Kind | None, Field(description="Only chat, job or helper; empty: all of them.")] = None,
    ) -> TurnsCompared:
        """Compare how a Heinzel's turns went by model, version and effort: time, tokens, cost, failures."""
        return compare(service, session_id, days=days, kind=kind, names_jobs=is_the_owner(current))


__all__ = ["register_turns_operations"]
