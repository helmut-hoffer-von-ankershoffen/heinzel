"""What a turn does, in plain words: the step it is at, for how long, and the steps behind it.

A step's words are the operation's own title, never the model's and never an argument. They are looked up when somebody
reads the record, so the journal keeps names alone, as before (ADR 0162).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._turn_at_rest",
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
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._turn_at_rest import record_and_running
from heinzel.modules.heinzel._turn_stop import stop_wanted
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.spec._model import BaseModel

MOST_STEPS = 200
"""How many steps one answer lists; a chat turn makes 160 calls at most, unless the person set more requests."""
_WORDS: Mapping[str, str] = {
    "access:ask": "Ask to use more of your data",
    "agent:current": "Read what this Heinzel does",
    "agent:propose": "Suggest what this Heinzel does",
    "artifact:associate": "Link a document",
    "conversation:summary": "Sum up the older conversation",
    "connected_read": "Read an approved source",
    "connected_read_set": "Read the approved sources",
    "heinzel:propose": "Suggest a new Heinzel",
    "job:change": "Change one of its jobs",
    "job:list": "Look at its jobs",
    "job:tell": "Send you a notice",
    "mcp:external-call": "Use a tool of an MCP server",
    "mcp:external-schema": "Read how a tool works",
    "mcp:external-servers": "Look at your MCP servers",
    "mcp:external-tools": "Look for a tool",
    "notification:propose": "Suggest a notice",
    "notification:send": "Send a notice",
    "playbook:list": "Look through the playbooks",
    "playbook:preview": "Read a playbook",
    "playbook:propose": "Suggest a playbook",
    "profile:current": "Read this Heinzel's name and look",
    "profile:propose": "Suggest a name and look",
    "schedule:current": "Read this Heinzel's schedule",
    "schedule:propose": "Suggest a schedule",
    "role:change": "Change what it is there for",
    "skill:propose-draft": "Suggest a skill",
    "source:current": "Read this Heinzel's source",
    "source:propose": "Suggest a source",
    "source-set:current": "Read this Heinzel's sources",
    "source-set:propose": "Suggest sources",
    "unavailable": "Ask for a tool that is not there",
}
"""The turn's own tools, which are no operations of a module."""
_UNKNOWN = "Use a tool hz does not know"
"""An operation whose plugin is gone, or a name somebody made up: its words are never shown."""
_LONGEST = 120
"""A title is one line, whatever a plugin calls its operation."""


def own_step(name: str) -> str:
    """The name a call of one of the turn's own tools goes by; the model may ask for one that is not there."""
    return next((known for known in (name, name.replace("_", ":", 1)) if known in _WORDS), "unavailable")


class TurnStep(BaseModel):
    """One tool call of a turn, in plain words and without its arguments."""

    step: int = Field(ge=1, description="Its number in the turn.")
    title: str = Field(description="What it does, from the operation's own title.")
    status: Literal["running", "completed", "proposed", "failed", "denied", "dropped"] = Field(
        description="How it ended; proposed waits for approval, dropped was begun when the turn ended."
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

    def __call__(self, name: str) -> str:
        """The words for the activity name `name`: hz's own or an operation's title, never the name itself."""
        words = _WORDS.get(name) or self._summaries().get(name)
        if words is None:
            words = _WORDS["mcp:external-call"] if name.startswith("mcp:") else _UNKNOWN
        return words if len(words) <= _LONGEST else words[: _LONGEST - 1].rstrip() + "…"

    def _summaries(self) -> dict[str, str]:
        if self._operations is None:
            self._operations = {}
            if self._kernel is not None:
                with contextlib.suppress(HeinzelError):  # words are never worth a failed turn
                    self._operations = {
                        activity_name(f"mcp__hz__{item.name}"): item.operation.summary.rstrip(". ")
                        for item in exposed(self._kernel, "mcp-stdio")
                    }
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
            emit("step", {"turn": turn, "step": step, "title": titles(name) if name else "", "writes": writes})

    return tell


def turn_steps(events: Iterable[SessionEvent], turn: str, titles: Titles, *, running: bool) -> list[TurnStep]:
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
        if status in {"completed", "failed", "denied"}:
            begun = begun.model_copy(
                update={
                    "status": "proposed" if event.data.get("proposed") is True else status,
                    "seconds": max(0.0, (event.ts - begun.at).total_seconds()),
                }
            )
        found[call] = begun
    return list(found.values())


def seconds_since(events: Iterable[SessionEvent], turn: str, now: datetime | None = None) -> int | None:
    """How long ago `turn` began, in whole seconds; None when it never did."""
    began = next((event.ts for event in events if event.kind == "interactive.started" and event.key == turn), None)
    return max(0, int(((now or datetime.now(UTC)) - began).total_seconds())) if began is not None else None


def where_it_stands(events: list[SessionEvent], turn: str, titles: Titles) -> dict[str, Any]:
    """What a running turn's state says beside its status: how long, which step, and whether it is being stopped."""
    steps = turn_steps(events, turn, titles, running=True)
    return {
        "turn_id": turn,
        "seconds": seconds_since(events, turn),
        "step": len(steps),
        "doing": steps[-1].title if steps else "",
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
