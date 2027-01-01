"""How a turn that ended early says so: why, what was done, and that it can go on.

Used when the model can't write the closing answer itself. Everything in it comes from hz's own record of the turn,
never from a tool's result. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._turn_done",
]

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field

from heinzel import SessionEvent
from heinzel.modules.heinzel._turn_done import UNNAMED, in_words, quoted

if TYPE_CHECKING:
    from heinzel.modules.heinzel._turn_pace import TurnPace

TurnEnding = Literal["requests", "calls", "time", "tokens", "loop", "provider", "stopped", "restart"]
"""Why a turn ended before its work was finished."""
ReachedOut = Annotated[
    bool | None,
    Field(
        description="Whether it did something in its person's calendar or files in that turn; `hands` says what.",
        exclude_if=lambda value: value is None,
    ),
]
"""What a reply keeps of the hands (ADR 0248)."""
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
    "heinzel:change": ("Suggested a change of a Heinzel", "Change a Heinzel"),
    "heinzel:changed": ("Changed a Heinzel", "Change a Heinzel"),
    "heinzel:list": ("Looked who is here", "Look who is here"),
    "heinzel:made": ("Made a new Heinzel", "Make a new Heinzel"),
    "heinzel:make": ("Made a new Heinzel", "Make a new Heinzel"),
    "workspace:list": ("Looked how your workspaces are", "Look how your workspaces are"),
    "heinzel:read": ("Looked at a Heinzel", "Look at a Heinzel"),
    "access:ask": ("Asked to use more of your data", "Ask to use more of your data"),
    "job:change": ("Changed one of its jobs", "Change one of its jobs"),
    "job:list": ("Looked at its jobs", "Look at its jobs"),
    "job:model": ("Chose the AI of one of its jobs", "Choose the AI of one of its jobs"),
    "job:tell": ("Sent you a notice", "Send you a notice"),
    "think:change": ("Changed how hard it thinks", "Change how hard it thinks"),
    "code:change": ("Changed a file of the code", "Change a file of the code"),
    "code:commit": ("Committed its changes to the code", "Commit its changes to the code"),
    "code:copy": ("Made its own copy of your code", "Make its own copy of your code"),
    "code:send": ("Asked to send its commits", "Ask to send its commits"),
    "day:limit": ("Saw to what its jobs may use in a day", "See to what its jobs may use in a day"),
    "bundle:look": ("Looked through a folder of notes", "Look through a folder of notes"),
    "bundle:write": ("Wrote into a folder of notes", "Write into a folder of notes"),
    "calendar:cancel": ("Saw to taking something out of your calendar", "See to taking something out of your calendar"),
    "calendar:change": ("Saw to a change in your calendar", "See to a change in your calendar"),
    "calendar:free": ("Looked when you are free", "Look when you are free"),
    "calendar:put": ("Saw to something for your calendar", "See to something for your calendar"),
    "drive:change": ("Saw to a change in one of your files", "See to a change in one of your files"),
    "drive:find": ("Looked for one of your files", "Look for one of your files"),
    "drive:make": ("Saw to a new file for you", "See to a new file for you"),
    "drive:read": ("Read one of your files", "Read one of your files"),
    "take:back": ("Saw to taking something back", "See to taking something back"),
    "file:make": ("Made or changed a file", "Make or change a file"),
    "own:file": ("Wrote in its text file", "Write in its text file"),
    "file:work": ("Got a file ready to be changed", "Get a file ready to be changed"),
    "skill:open": ("Opened a skill", "Open a skill"),
    "skill:retire": ("Put a skill away", "Put a skill away"),
    "skill:write": ("Wrote down a skill", "Write down a skill"),
    "text.word_count": ("Counted the words", "Count the words"),
    "picture:change": ("Worked on a picture", "Work on a picture"),
    "message:list": ("Read what the Heinzels wrote to each other", "Read what the Heinzels wrote to each other"),
    "message:send": ("Wrote to another Heinzel", "Write to another Heinzel"),
    "run": ("Ran commands on this Mac", "Run commands on this Mac"),
    "order:again": ("Was asked once more to do it", "Be asked once more to do it"),
    "note:delete": ("Deleted a note", "Delete a note"),
    "note:read": ("Read a note", "Read a note"),
    "note:search": ("Looked through the notes", "Look through the notes"),
    "note:write": ("Wrote a note", "Write a note"),
    "tag:follow": ("Followed a tag", "Follow a tag"),
    "tag:join": ("Made two tags one", "Make two tags one"),
    "tag:list": ("Looked at the tags", "Look at the tags"),
    "fact:read": ("Looked up a trigger value", "Look up a trigger value"),
    "named:place": ("Kept a place you named", "Keep a place you named"),
    "mood:set": ("Said how it is", "Say how it is"),
    "todo": ("Saw to its checklist", "See to its checklist"),
    "todo:read": ("Looked at its checklist", "Look at its checklist"),
    "wake:me": ("Saw to its own schedule", "See to its own schedule"),
    "role:change": ("Changed what it is there for", "Change what it is there for"),
    "hz:place-tools": ("Looked what a place can do", "Look what a place can do"),
    "hz:place-look": ("Looked something up", "Look something up"),
    "hz:place-change": ("Prepared a change for you", "Prepare a change for you"),
    "hz:mail-answer": ("Wrote an answer to a mail for you", "Write an answer to a mail for you"),
    "hz:texts-waiting": ("Read the texts that wait for you", "Read the texts that wait for you"),
    "hz:text-rewrite": ("Wrote a text anew", "Write a text anew"),
    "hz:stop-reading": ("Stopped reading a kind of your data", "Stop reading a kind of your data"),
    "hz:web-fetch": ("Read a page in the web", "Read a page in the web"),
    "hz:web-read": ("Opened a page it found", "Open a page it found"),
    "hz:web-search": ("Searched the web", "Search the web"),
    "web:pictures": ("Got pictures from the web", "Get pictures from the web"),
    "web:fetch": ("Read a page in the web", "Read a page in the web"),
    "widget": ("Made or changed a widget", "Make or change a widget"),
    "deeds:list": ("Looked up what it did", "Look up what it did"),
    "transcript:read": ("Read what was said there", "Read what was said there"),
    "transcript:search": ("Looked up what was said", "Look up what was said"),
    "transcript:timeline": ("Looked back on its life", "Look back on its life"),
    "turns:compare": ("Looked how its answers went", "Look how its answers went"),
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


def _listed(names: Sequence[str], *, done: bool = False, about: Mapping[str, list[str]] | None = None) -> list[str]:
    counted = Counter(names)
    lines = [
        f"- {plain(name, done=done)}"
        + (f" ({count} times)" if count > 1 else "")
        + (
            f": {in_words([quoted(each) for each in about[name]])}"
            if about and about.get(name) and name not in UNNAMED
            else ""
        )
        for name, count in counted.items()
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
    names: Mapping[str, list[str]] | None = None,
) -> str:
    """The closing answer hz writes itself: the reason, the recorded steps, and how to go on (`then`).

    `names`: what the finished steps made, wrote or ran, by the step's name, so that nobody does it twice. What is noted
    hz says above the answer (`with_changes`).

    A step without an end is a read that was dropped, or a change that `unknown` names. Once a suggestion stands on its
    card there is nothing to go on with: a second one would follow.
    """
    if ending == "stopped" and not unknown and all(status == "requested" for _name, status in steps):
        return "You stopped this answer. Nothing was done yet."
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
        blocks.append("\n".join(["Done:", "", *_listed(done, done=True, about=names)]))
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
