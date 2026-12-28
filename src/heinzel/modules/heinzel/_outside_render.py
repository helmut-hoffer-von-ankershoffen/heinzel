"""How the terminal shows the outside agents that work with the Heinzels (ADR 0247).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_render"]

from typing import TYPE_CHECKING

from rich.text import Text

from heinzel.modules.heinzel._job_render import labelled

if TYPE_CHECKING:
    from heinzel.modules.heinzel._outside_agent_models import OutsideAgent, OutsideAgentList


def _lines(each: "OutsideAgent") -> list[str]:
    lines = labelled("•", f"{each.name} ({each.company or 'its AI company is not known'})", "")
    if each.away:
        lines.append("  You took its access away.")
    if each.last_used is not None:
        lines.append(f"  Last used: {each.last_used.astimezone():%a %d %b, %H:%M}")
    lines.append(f"  Tasks: {each.tasks}, not done: {each.open}")
    if each.hears:
        lines.append(f"  May hear of your: {', '.join(each.hears)}")
    return [*lines, *labelled("Its id:", each.agent)]


def render_agents(result: "OutsideAgentList") -> Text:
    """Each agent with its last use and what it may hear."""
    if not result.agents:
        return Text("No outside agent has asked your Heinzels for anything yet.")
    return Text("\n".join("\n".join(_lines(each)) for each in result.agents))


__all__ = ["render_agents"]
