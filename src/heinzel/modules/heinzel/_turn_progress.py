"""What a turn does, in plain words: the step it is at, for how long, and the steps behind it.

A step's words are the operation's own title, never the model's and never an argument. They are looked up when somebody
reads the record, so the journal keeps names alone, as before (ADR 0162).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._not_done",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._step_kinds",
    "heinzel.modules.heinzel._turn_at_rest",
    "heinzel.modules.heinzel._turn_doing",
    "heinzel.modules.heinzel._turn_done",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._turn_words",
]

import contextlib
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from heinzel import HeinzelError, SessionEvent
from heinzel.kernel import Emit, Kernel, exposed
from heinzel.modules.heinzel._not_done import ending
from heinzel.modules.heinzel._said_language import step_title
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._step_kinds import HELPERS_WEB
from heinzel.modules.heinzel._turn_at_rest import record_and_running
from heinzel.modules.heinzel._turn_doing import Doing, doing_of
from heinzel.modules.heinzel._turn_done import UNNAMED
from heinzel.modules.heinzel._turn_now import SAY
from heinzel.modules.heinzel._turn_stop import stop_wanted
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.spec._model import BaseModel
from heinzel.spec._own_turns import OWN_TURN

MOST_STEPS = 200
"""How many steps one answer lists; a chat turn makes 160 calls at most, unless the person set more requests."""
_WORDS: Mapping[str, str] = {
    "access:ask": "Ask to use more of your data",
    "agent:current": "Read what this Heinzel does",
    "agent:propose": "Suggest what this Heinzel does",
    "artifact:associate": "Link a document",
    "bundle:look": "Look through a folder of notes",
    "bundle:write": "Write into a folder of notes",
    "calendar:cancel": "See to taking something out of your calendar",
    "calendar:change": "See to a change in your calendar",
    "calendar:free": "Look when you are free",
    "calendar:put": "See to something for your calendar",
    "drive:change": "See to a change in one of your files",
    "drive:find": "Look for one of your files",
    "drive:make": "See to a new file for you",
    "drive:read": "Read one of your files",
    "take:back": "See to taking something back",
    "conversation:summary": "Sum up the older conversation",
    "connected_read": "Read an approved source",
    "connected_read_set": "Read the approved sources",
    "code:change": "Change a file of the code",
    "code:commit": "Commit its changes to the code",
    "code:copy": "Make its own copy of your code",
    "code:send": "Ask to send its commits",
    "date:count": "Count the days",
    "day:limit": "Change what its jobs may use in a day",
    "file:find": "Look for words in your files",
    "file:make": "Make or change a file",
    "file:read": "Read a file you gave it",
    "file:work": "Get a file ready to be changed",
    "heinzel:change": "Change a Heinzel",
    "heinzel:list": "Look who is there",
    "heinzel:make": "Make new Heinzels",
    "heinzel:move": "Move a Heinzel to another workspace",
    "heinzel:propose": "Suggest a new Heinzel",
    "heinzel:read": "Look at one Heinzel",
    "hz:helper": "Ask a sub-Heinzel",
    "hz:mail-answer": "Write an answer to a mail for you",
    "hz:place-change": "Prepare a change for you",
    "hz:place-look": "Look something up",
    "hz:place-tools": "Look what a place can do",
    "hz:stop-reading": "Stop reading a kind of your data",
    "hz:text-rewrite": "Write a text anew",
    "hz:texts-waiting": "Read the texts that wait for you",
    "hz:web-fetch": "Read a page in the web",
    "hz:web-read": "Open a page it found",
    "hz:web-search": "Search the web",
    "hz:tool-search": "Look for a tool",
    "job:change": "Change one of its jobs",
    "job:list": "Look at its jobs",
    "job:model": "Choose the AI of one of its jobs",
    "job:tell": "Send you a notice",
    "known:about_person": "Look up what is known about you",
    "message:list": "Read what the Heinzels wrote to each other",
    "message:send": "Write to another Heinzel",
    "mcp:external-call": "Use a tool of an MCP server",
    "mcp:external-schema": "Read how a tool works",
    "mcp:external-servers": "Look at your MCP servers",
    "mcp:external-tools": "Look for a tool",
    "order:again": "hz asked once more to have it done",
    "note:delete": "Delete a note",
    "note:read": "Read a note",
    "note:search": "Look through the notes",
    "note:write": "Write a note",
    "mood:set": "Say how it is",
    "fact:read": "Look up a trigger value",
    "named:place": "Keep a place you named",
    "notification:propose": "Suggest a notice",
    "notification:send": "Send a notice",
    "own:file": "Write in its text file",
    "picture:change": "Work on a picture",
    "playbook:list": "Look through the playbooks",
    "playbook:preview": "Read a playbook",
    "playbook:propose": "Suggest a playbook",
    "profile:current": "Read this Heinzel's name and look",
    "profile:propose": "Suggest a name and look",
    "schedule:current": "Read this Heinzel's schedule",
    "schedule:propose": "Suggest a schedule",
    "think:change": "Change how hard it thinks",
    "processes": "Look at its commands",
    "role:change": "Change what it is there for",
    "run": "Run commands on this Mac",
    "shared:notes": "Look through the shared notes",
    "skill:open": "Open a skill",
    "skill:propose-draft": "Suggest a skill",
    "skill:retire": "Put a skill away",
    "skill:write": "Write down a skill",
    "source:current": "Read this Heinzel's source",
    "source:propose": "Suggest a source",
    "source-set:current": "Read this Heinzel's sources",
    "source-set:propose": "Suggest sources",
    "tag:follow": "Follow a tag",
    "tag:join": "Make two tags one",
    "tag:list": "Look at the tags",
    "text.word_count": "Count the words",
    "todo": "See to its checklist",
    "workspace:list": "Look how your workspaces are",
    "wake:me": "See to its own schedule",
    "deeds:list": "Look up what it did",
    "transcript:read": "Read what was said there",
    "transcript:search": "Look up what was said",
    "transcript:timeline": "Look back on its life",
    "turns:compare": "Look how its answers went",
    "web:fetch": "Read a page in the web",
    "widget": "Make or change a widget",
    "web:pictures": "Get pictures from the web",
    "web:read": "Open a page it found",
    "web:search": "Search the web",
    "unavailable": "Ask for a tool that is not there",
}
"""The turn's own tools, which are no operations of a module."""
_FETCH = "web:fetch"
_UNKNOWN = "Use a tool hz does not know"
"""An operation whose plugin is gone, or a name somebody made up: its words are never shown."""
_LONGEST = 120
"""A title is one line, whatever a plugin calls its operation."""


def own_step(name: str, arguments: Mapping[str, object] | None = None) -> str:
    """The name a call of one of the turn's own tools goes by; the model may ask for one that is not there.

    For an address it is the line itself, with the site that is read.
    """
    if name.replace("_", ":", 1) == _FETCH and arguments:
        from heinzel.modules.heinzel._web_fetch import reading_line  # noqa: PLC0415 - only a turn that opens one

        return f"{SAY}{reading_line(arguments.get('address'))}"
    return next((known for known in (name, name.replace("_", ":", 1)) if known in _WORDS), "unavailable")


class TurnStep(BaseModel):
    """One tool call of a turn, in plain words and without its arguments."""

    step: int = Field(ge=1, description="Its number in the turn.")
    title: str = Field(description="What it does, from the operation's own title.")
    status: Literal["running", "completed", "proposed", "failed", "denied", "unchanged", "impossible", "dropped"] = (
        Field(
            description="How it ended; proposed waits for approval, unchanged was so already, impossible is nothing "
            "it can do, dropped was begun when the turn ended."
        )
    )
    at: datetime = Field(description="When it began, in UTC.")
    seconds: float | None = Field(default=None, ge=0, description="How long it took; absent while it has no end.")


class UserTurnSteps(BaseModel):
    """The steps of one turn, oldest first."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    turn_id: str = Field(description="The turn that made these steps.")
    items: list[TurnStep] = Field(description="Its tool calls; the newest ones when there are very many.")


class Titles:
    """The words of each tool, by its activity name; read from the kernel once."""

    def __init__(self, kernel: Kernel | None) -> None:
        """Without a kernel only the turn's own tools have words."""
        self._kernel = kernel
        self._operations: dict[str, str] | None = None
        self._reads: frozenset[str] = frozenset()

    def picture(self, name: str) -> Doing:
        """Which picture stands for the activity name `name`."""
        self._summaries()
        return doing_of(name, only_reads=name in self._reads)

    def __call__(self, name: str, language: str = "") -> str:
        """The words for the activity name `name`: hz's own or an operation's title, never the name itself."""
        name = f"web:{name.removeprefix(HELPERS_WEB)}" if name.startswith(HELPERS_WEB) else name
        words = name.removeprefix(SAY) if name.startswith(SAY) else _WORDS.get(name) or self._summaries().get(name)
        if words is None:
            words = _WORDS["mcp:external-call"] if name.startswith("mcp:") else _UNKNOWN
        words = step_title(language, words)
        return words if len(words) <= _LONGEST else words[: _LONGEST - 1].rstrip() + "…"

    def _summaries(self) -> dict[str, str]:
        if self._operations is None:
            self._operations = {}
            if self._kernel is not None:
                with contextlib.suppress(HeinzelError):  # words are never worth a failed turn
                    offered = {
                        activity_name(f"mcp__hz__{item.name}"): item.operation
                        for head in ("mcp-stdio", "mcp", OWN_TURN)  # a turn's toolbox takes from the last two
                        for item in exposed(self._kernel, head)
                    }
                    self._operations = {name: each.summary.rstrip(". ") for name, each in offered.items()}
                    self._reads = frozenset(name for name, each in offered.items() if each.read_only)
        return self._operations


def step_teller(emit: Emit | None, titles: Titles, turn: str) -> Callable[[int, str, bool], None] | None:
    """Relays each step to the window that waits for the answer; what it shows after a reload is read back.

    Which turn it is comes first, before any word: by that the window knows the finished answer from another one.
    """
    if emit is None:
        return None
    with contextlib.suppress(Exception):
        emit("turn", {"turn": turn})

    def tell(step: int, name: str, writes: bool) -> None:
        with contextlib.suppress(Exception):  # nobody looks any more: the turn goes on
            emit("doing", {"turn": turn, "kind": titles.picture(name) if name else "think"})
            emit("step", {"turn": turn, "step": step, "title": titles(name) if name else "", "writes": writes})

    return tell


def turn_steps(
    events: Iterable[SessionEvent], turn: str, titles: Callable[[str], str], *, running: bool
) -> list[TurnStep]:
    """Every tool call of `turn` in order, each with its end if it has one."""
    found: dict[str, TurnStep] = {}
    for event in events:
        name, status = event.data.get("tool"), event.data.get("status")
        if event.kind != "interactive.tool" or event.turn != turn or event.key is None or not isinstance(name, str):
            continue
        call = event.key.rsplit("-", 1)[0]
        begun = found.get(call)
        if begun is None:
            begun = TurnStep(
                step=len(found) + 1, title=titles(name), status="running" if running else "dropped", at=event.ts
            )
        if (ended := ending(event.data)) is not None:
            begun = begun.model_copy(
                update={
                    "status": "proposed" if event.data.get("proposed") is True else ended,
                    "seconds": max(0.0, (event.ts - begun.at).total_seconds()),
                }
            )
        if isinstance(about := event.data.get("about"), str) and status == "completed" and name not in UNNAMED:
            # What was searched for, or which server's tool hz offered and the Heinzel used (ADR 0215).
            if name == _FETCH:
                found[call] = begun.model_copy(update={"title": f"Reading {about}"[:_LONGEST]})
                continue
            before = "Looked for a tool" if name == "hz:tool-search" else begun.title.partition(": ")[0]
            begun = begun.model_copy(update={"title": f"{before}: {about}"[:_LONGEST]})
        found[call] = begun
    return list(found.values())


def seconds_since(events: Iterable[SessionEvent], turn: str, now: datetime | None = None) -> int | None:
    """How long ago `turn` began, in whole seconds; None when it never did."""
    began = next((event.ts for event in events if event.kind == "interactive.started" and event.key == turn), None)
    return max(0, int(((now or datetime.now(UTC)) - began).total_seconds())) if began is not None else None


def _picture_now(events: Iterable[SessionEvent], turn: str, titles: Titles) -> Doing:
    """The picture of the newest call that has no end yet; none runs while the model thinks."""
    runs: dict[str, str] = {}
    for event in events:
        name = event.data.get("tool")
        if event.kind != "interactive.tool" or event.turn != turn or event.key is None or not isinstance(name, str):
            continue
        call = event.key.rsplit("-", 1)[0]
        if event.data.get("status") in {"completed", "failed", "denied"}:
            runs.pop(call, None)
        else:
            runs[call] = name
    return titles.picture(list(runs.values())[-1]) if runs else "think"


def where_it_stands(events: list[SessionEvent], turn: str, titles: Titles) -> dict[str, Any]:
    """What a running turn's state says beside its status: how long, which step, and whether it is being stopped."""
    steps = turn_steps(events, turn, titles, running=True)
    return {
        "turn_id": turn,
        "seconds": seconds_since(events, turn),
        "step": len(steps),
        "doing": steps[-1].title if steps else "",
        "doing_kind": _picture_now(events, turn, titles),
        "stopping": stop_wanted(events, turn) is True,
    }


def steps_of_turn(repository: SessionRepository, session: str, turn: str, titles: Titles) -> UserTurnSteps:
    """Every step of one of the conversation's turns, in plain words.

    Raises:
        HeinzelError: If the caller is not the owner, or the conversation has no such turn.
    """
    events, running = record_and_running(repository, session, turn)
    if not any(event.kind == "interactive.started" and event.key == turn for event in events):
        msg = "This conversation has no such turn"
        raise HeinzelError(msg)
    over = any(event.kind in {"message.replied", "interactive.abandoned"} and event.key == turn for event in events)
    steps = turn_steps(events, turn, titles, running=running and not over)
    return UserTurnSteps(session_id=session, turn_id=turn, items=steps[-MOST_STEPS:])
