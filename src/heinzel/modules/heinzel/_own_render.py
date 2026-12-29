"""How the terminal shows a Heinzel's own schedule (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_render",
]

from rich.console import RenderableType
from rich.text import Text

from heinzel.modules.heinzel._job_render import labelled, runs_on_lines
from heinzel.modules.heinzel._own_models import OwnTime, OwnTimes


def _lines(each: OwnTime) -> list[str]:
    lines = labelled("•", each.line, "")
    if each.next_at is not None:
        lines.append(f"  Next: {each.next_at.astimezone():%a %d %b, %H:%M}")
    if each.runs_on is not None:
        lines += runs_on_lines(each.runs_on)
    if each.state == "waits":
        lines.append("  It woke as often today as it may; this waits until tomorrow.")
    if each.prompt:
        lines += labelled("Its words:", each.prompt)
    if each.standing:
        lines.append("  hz set this for every Heinzel. You can pause it.")
    if each.after_reading:
        lines.append("  Written after it had read something from outside.")
    return [*lines, f"  ({each.entry_id})"]


def render_own(result: OwnTimes) -> RenderableType:
    """Every entry with its next time and its words."""
    if not result.entries:
        return Text("Its own schedule is empty. Ask it in the chat, like “wake up every hour and look …”.")
    return Text("\n".join("\n".join(_lines(each)) for each in result.entries))
