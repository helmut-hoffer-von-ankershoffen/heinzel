"""How the terminal shows the scheduled tasks of Claude and what a Heinzel would need for them (ADR 0250).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_render"]

from typing import TYPE_CHECKING, Final

from rich.text import Text

from heinzel.modules.heinzel._job_render import labelled

if TYPE_CHECKING:
    from heinzel.modules.heinzel._takeover_models import (
        Compared,
        RunResult,
        ScheduledTask,
        ScheduledTasks,
        State,
        TakenOver,
        TakeoverPlan,
    )

_WHERE: Final = {"code": "Claude Desktop, Code", "cowork": "Claude Desktop, Cowork", "told": "described by an agent"}
_BOTH_RUN: Final = "Both run now. Compare them, then switch the old one off in Claude yourself."


def _state(each: "ScheduledTask") -> str:
    both = each.on and not each.paused and not each.problem  # with a problem hz can't tell
    said: dict[State, str] = {
        "found": "No Heinzel does it.",
        "proposed": f"{each.proposed_by} suggests that a Heinzel takes it over.",
        "trial": f"On trial with {each.heinzel}. {_BOTH_RUN if both else ''}".strip(),
        "moved": f"{each.heinzel} {'took it over' if each.problem else 'does it'}. The old one is off.",
    }
    return said[each.state]


def _lines(each: "ScheduledTask") -> list[str]:
    return [
        *labelled("•", each.title, ""),
        f"  {_WHERE[each.source]}{'' if each.on else ', switched off'}{f': {each.when}' if each.when else ''}",
        *labelled(" ", _state(each), ""),
        *([f"  {each.heinzel}'s job is paused."] if each.paused else []),
        *(["  The old one has changed since."] if each.changed else []),
        *(labelled(" ", each.problem, "") if each.problem else []),
        *labelled("  Its key:", each.key),
    ]


def render_task(result: "ScheduledTask") -> Text:
    """One task."""
    return Text("\n".join(_lines(result)))


def render_tasks(result: "ScheduledTasks") -> Text:
    """Each task with how far it is."""
    if not result.tasks and not result.problems:
        return Text("There are no scheduled tasks of Claude on this Mac. Those in Claude's cloud hz can't see.")
    return Text("\n".join([*("\n".join(_lines(each)) for each in result.tasks), *result.problems]))


def render_plan(result: "TakeoverPlan") -> Text:
    """What it does, when, what it needs, and what would come of a press."""
    task = result.task
    lines = [
        *labelled("Task:", task.title),
        *labelled("When:", result.when),
        *(labelled("As a job:", result.new_when) if result.new_when and not result.same_times else []),
        "",
        *labelled("What it does:", task.prompt),
        "",
        "What it needs:",
    ]
    for each in result.needs:
        lines += labelled("  has:" if each.has else "  missing:", each.what)
        lines += [f"      {each.says}"] if each.says else []
    if not result.needs:
        lines.append("  Nothing beside its own words.")
    lines += ["", *result.limits, ""]
    lines += labelled("Problem:", result.problem) if result.problem else ["To take it over, press in the app: hz ui"]
    return Text("\n".join(lines))


def render_taken(result: "TakenOver") -> Text:
    """What the press has made."""
    return Text("\n".join([*_lines(result.task), *labelled("The Heinzel:", result.session_id)]))


def _results(name: str, results: "list[RunResult]") -> list[str]:
    lines = [f"{name}:"]
    for each in results:
        lines += labelled(f"  {each.at.astimezone():%a %d %b, %H:%M}", each.went or "")
        lines += labelled("  Said:", each.text) if each.text else []
    return lines if results else [f"{name}: nothing yet."]


def render_compared(result: "Compared") -> Text:
    """The results of both, one after the other."""
    old = _results("Claude", result.claude) if result.claude else [f"Claude: {result.problem}"]
    return Text("\n".join([*_results(result.task.heinzel or "The Heinzel", result.heinzel), "", *old]))


__all__ = ["render_compared", "render_plan", "render_taken", "render_task", "render_tasks"]
