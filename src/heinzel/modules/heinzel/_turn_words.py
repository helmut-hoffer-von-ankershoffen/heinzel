"""How a turn that ended early says so: why, what was done, and that it can go on.

Used when the model can't write the closing answer itself. Everything in it comes from hz's own record of the turn,
never from a tool's result. A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Literal

from heinzel import SessionEvent

if TYPE_CHECKING:
    from heinzel.modules.heinzel._turn_pace import TurnPace

TurnEnding = Literal["requests", "calls", "time", "tokens", "loop", "provider", "stopped", "restart"]
"""Why a turn ended before its work was finished."""
STATUS: dict[TurnEnding, Literal["budget", "timeout", "failed", "interrupted"]] = {
    "requests": "budget",
    "calls": "budget",
    "tokens": "budget",
    "loop": "budget",
    "time": "timeout",
    "provider": "failed",
    "stopped": "interrupted",
    "restart": "interrupted",
}
"""The message states every installed version knows, for each ending."""
Step = tuple[str, str]
"""One recorded tool call: its activity name and how it ended, or `requested` while it has no end."""
_SHOWN = 12
_SAID: Mapping[str, tuple[str, str]] = {
    "heinzel:propose": ("Suggested a new Heinzel", "Suggest a new Heinzel"),
    "heinzel:change": ("Suggested a change of another Heinzel", "Suggest a change of another Heinzel"),
    "access:ask": ("Asked to use more of your data", "Ask to use more of your data"),
    "job:change": ("Changed one of its jobs", "Change one of its jobs"),
    "job:list": ("Looked at its jobs", "Look at its jobs"),
    "job:tell": ("Sent you a notice", "Send you a notice"),
    "role:change": ("Changed what it is there for", "Change what it is there for"),
}
"""A turn's own steps about jobs, as what it did and as what it did not. A record has the name with a colon, which every
version reads; the model calls the tool `heinzel_propose`."""
_ON_A_CARD = frozenset({"heinzel:propose", "heinzel:change", "access:ask"})
"""What the person now answers with a press on a card in the chat."""
_CARD = "Look at the card in this chat."


def steps_of(events: Iterable[SessionEvent], turn: str) -> list[Step]:
    """The turn's tool calls in order, each with the last thing recorded about it."""
    steps: dict[str, Step] = {}
    for event in events:
        name, status = event.data.get("tool"), event.data.get("status")
        if event.kind != "interactive.tool" or event.turn != turn or event.key is None:
            continue
        if isinstance(name, str) and isinstance(status, str):
            steps[event.key.rsplit("-", 1)[0]] = (name, "proposed" if event.data.get("proposed") is True else status)
    return list(steps.values())


def activity_name(name: str) -> str:
    """A tool's name as the turn's activity shows it: `hz:system-doctor`, `mcp:<server>-<tool>`.

    The activity accepts `source:name` in lowercase letters, digits and dashes only, so a server's own name is
    reduced to that; it is a label, never used to call anything.
    """
    _, server, tool = [*name.split("__", 2), "", ""][:3] if name.startswith("mcp__") else ("", "", name)
    source = "hz" if server == "hz" else "mcp"
    label = (tool if source == "hz" else f"{server}-{tool}").lower()
    label = re.sub(r"[^a-z0-9-]+", "-", label).strip("-")[:120] or "tool"
    return f"{source}:{label if label[0].isalpha() else 't-' + label}"


def plain(name: str, *, done: bool = False) -> str:
    """A tool's activity name as words: `hz:calendar-agenda` is `calendar agenda`; some differ once they are `done`."""
    if name in _SAID:
        return _SAID[name][0 if done else 1]
    return name.partition(":")[2].replace("-", " ") if ":" in name else name.replace("_", " ").replace(".", " ")


def reason_of(ending: TurnEnding, pace: "TurnPace", problem: str = "") -> str:
    """Why the turn ended, as the end of a sentence."""
    reasons: dict[TurnEnding, str] = {
        "requests": f"it reached its limit of {pace.requests} steps",
        "calls": f"it reached its limit of {pace.calls} tool calls",
        "time": f"it reached its limit of {pace.seconds / 60:g} minutes",
        "tokens": problem or "it reached the most one answer may use of a paid model",
        "loop": "it asked for the very same thing again and again",
        "stopped": "you stopped it",
        "restart": "hz was restarted",
    }
    return reasons.get(ending) or problem.rstrip(". ") or "the AI's answer could not be read"


def _listed(names: Sequence[str], *, done: bool = False) -> list[str]:
    counted = Counter(names)
    lines = [
        f"- {plain(name, done=done)}" + (f" ({count} times)" if count > 1 else "") for name, count in counted.items()
    ]
    more = len(lines) - _SHOWN
    return [*lines[:_SHOWN], *([f"- and {more} more"] if more > 0 else [])]


def unknown_text(names: Sequence[str]) -> str:
    """The changes a turn began and never heard the end of, said plainly; empty when there are none."""
    return "\n".join(["I don't know whether this happened:", "", *_listed(names)]) if names else ""


def closing_text(  # noqa: PLR0913, PLR0917 - what ended the turn, what it did and how it goes on
    ending: TurnEnding,
    pace: "TurnPace",
    steps: Sequence[Step],
    problem: str = "",
    unknown: str = "",
    then: str = 'Say "Go on" to carry on from here.',
) -> str:
    """The closing answer hz writes itself: the reason, the recorded steps, and how to go on (`then`).

    A step without an end is a read that was dropped, or a change that `unknown` names. Once a suggestion stands on its
    card there is nothing to go on with: a second one would follow.
    """
    done = [name for name, status in steps if status == "completed"]
    waiting = [name for name, status in steps if status == "proposed"]
    missed = [name for name, status in steps if status in {"failed", "denied"}]
    asked = [name for name in done if name in _ON_A_CARD]
    if asked and ending != "stopped" and not waiting and not unknown:
        return f"{plain(asked[-1], done=True)}. {_CARD}"
    blocks = [
        "You stopped this answer."
        if ending == "stopped"
        else f"This turn ended before the work was finished: {reason_of(ending, pace, problem)}."
    ]
    if done:
        blocks.append("\n".join(["Done:", "", *_listed(done, done=True)]))
    if waiting:
        blocks.append("\n".join(["Waiting for your approval:", "", *_listed(waiting)]))
    if missed:
        blocks.append("\n".join(["Asked for, but not done:", "", *_listed(missed)]))
    if unknown:
        blocks.append(unknown)
    if not done and not waiting and not missed and not unknown:
        blocks.append("Nothing was done yet.")
    blocks.append(_CARD if asked else f"The rest is still open. {then}")
    return "\n\n".join(blocks)
