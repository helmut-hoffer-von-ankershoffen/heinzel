"""What an outside agent, such as Claude on another computer, asks of the Heinzels and what it hears (ADR 0247).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Annotated, Final, Literal

from pydantic import ConfigDict, Field

from heinzel.spec._model import BaseModel

MOST_OPEN: Final = 20
"""So many tasks of one agent may be open at the same time."""
ALL_OPEN: Final = 40
"""And so many of all agents together: a program on this computer can call itself anything."""
MOST_WORDS: Final = 6
"""So many words of an agent one task takes, the task itself being the first, until its person speaks again."""
LONGEST_LOOK: Final = 50
"""So many seconds a look may wait for a change."""
MAX_TASK: Final = 8_000
"""How many letters a task or one more word about it holds."""

type TaskState = Literal["waiting", "working", "asks-you", "needs-the-person", "done", "declined", "failed", "stopped"]
OPEN: Final[frozenset[str]] = frozenset({"waiting", "working", "asks-you", "needs-the-person"})


@dataclass(frozen=True, slots=True)
class Agent:
    """Who asks: the name of its token over HTTP, or the name its settings give over stdio, which proves nothing."""

    key: str
    """`token:NAME` or `here:NAME`: a token's agent is never one that only calls itself so."""
    name: str
    """What people call it."""
    client: str = ""
    """What its program calls itself, such as `claude-code`; it proves nothing either."""

    @property
    def by_token(self) -> bool:
        """Whether it came over HTTP with a token, and so perhaps from another computer."""
        return self.key.startswith("token:")

    @property
    def company(self) -> str:
        """The AI company its program names; empty when hz doesn't know it."""
        says = self.client.casefold()
        return next((company for company, names in _COMPANIES.items() if any(name in says for name in names)), "")


_COMPANIES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "Anthropic": ("claude", "anthropic"),
        "OpenAI": ("codex", "chatgpt", "openai"),
        "Google": ("gemini", "antigravity"),
        "Mistral": ("mistral", "le-chat"),
    }
)
"""The words in a program's name that say whose AI it is. One with several AIs, such as Cursor, names none."""


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")


Words = Annotated[str, Field(min_length=1, max_length=MAX_TASK)]
TaskId = Annotated[str, Field(pattern=r"^task-[0-9a-f]{32}$", description="The task's id, as task_give gave it.")]
Request = Annotated[
    str | None,
    Field(max_length=200, description="An id of your own for this call: the same call sent again then does it once."),
]


class Find(_Asked):
    """See who is there: each Heinzel, what it is for, what it can do, its jobs, and whether it is busy."""

    words: str = Field(default="", max_length=500, description="What you look for; who fits best comes first.")


class Give(_Asked):
    """Give a Heinzel a task. It answers at once with the task's id; the work goes on by itself."""

    task: Words = Field(description="What to do, with all it needs to know: it hears nothing else of your talk.")
    to: str = Field(
        default="", max_length=200, description="Its name, `heinzel` in crew_find; leave it out for whoever fits best."
    )
    done_when: str = Field(default="", max_length=2_000, description="How one sees that it is done.")
    by: str = Field(default="", max_length=100, description="When it is needed, in words.")
    request: Request = None


class Look(_Asked):
    """See how your tasks stand: who waits, who works on what, what needs the person, and the results."""

    task: TaskId | None = Field(default=None, description="Only this one; left out: all of yours.")
    since: datetime | None = Field(default=None, description="The `now` of your last look: only what changed since.")
    wait: int = Field(default=0, ge=0, le=LONGEST_LOOK, description="Wait up to so many seconds for a change.")


class Say(_Asked):
    """Answer a Heinzel's question about a task, add something to it, or ask back once it is done."""

    task: TaskId
    text: Words = Field(description="Your answer, what is new, or what you want to know.")
    request: Request = None


class Stop(_Asked):
    """Stop a task. What is done already stays; a change at a place that still waits for the person is taken back."""

    task: TaskId


class Job(BaseModel):
    """Something a Heinzel does by itself."""

    title: str
    when: str


class There(BaseModel):
    """One Heinzel."""

    heinzel: str
    on: str = Field(description="The workspace it lives in.")
    there: bool = Field(default=True, description="Whether you can give it a task from here.")
    role: str = ""
    can: list[str] = Field(default_factory=list[str])
    jobs: list[Job] = Field(default_factory=list[Job])
    busy: bool = False
    waiting: int = Field(default=0, description="How many tasks stand before yours.")


class You(BaseModel):
    """The one who asks."""

    name: str
    open: int
    most: int = MOST_OPEN


class Found(BaseModel):
    """Who is there."""

    heinzels: list[There]
    not_there: list[str] = Field(default_factory=list[str], description="Workspaces that can't be reached now.")
    you: You


class Step(BaseModel):
    """One thing it did."""

    at: datetime = Field(description="When it did it.")
    what: str = Field(description="What it did, by its kind only.")


class ResultFile(BaseModel):
    """A file of a result."""

    name: str = Field(description="How the file is called.")


class Result(BaseModel):
    """What came out."""

    text: str = Field(description="Its answer.")
    files: list[ResultFile] = Field(default_factory=list[ResultFile], description="Files that belong to it.")
    at: datetime = Field(description="When it answered.")


class Said(BaseModel):
    """One word of the talk about a task."""

    by: str = Field(description="Who said it: you or the Heinzel.")
    text: str = Field(description="What was said.")
    at: datetime = Field(description="When it was said.")


class Waits(BaseModel):
    """Something only the person can decide."""

    what: str = Field(description="What it is about.")


class Task(BaseModel):
    """How one task stands."""

    task: str = Field(description="Its id.")
    to: str = Field(description="The Heinzel that has it.")
    state: TaskState = Field(description="How it stands.")
    asked: str = Field(description="What you asked.")
    given_at: datetime = Field(description="When you gave it.")
    changed_at: datetime = Field(description="When something about it changed last.")
    doing: str | None = Field(default=None, description="What it does right now.")
    did: list[Step] = Field(default_factory=list[Step], description="What it did so far.")
    question: str | None = Field(default=None, description="What it asks you; answer with task_say.")
    waits_for: list[Waits] = Field(default_factory=list[Waits], description="What only the person can decide.")
    result: Result | None = Field(default=None, description="What came out.")
    held_back: str | None = Field(default=None, description="Why its answer waits for the person, in one sentence.")
    why: str | None = Field(default=None, description="Why it failed, what it waits for, or what the person said.")
    talk: list[Said] = Field(default_factory=list[Said], description="What you and the Heinzel said about it.")


class Tasks(BaseModel):
    """What a look found."""

    tasks: list[Task]
    now: datetime = Field(description="Give this as `since` the next time.")


__all__ = [
    "LONGEST_LOOK",
    "MOST_OPEN",
    "MOST_WORDS",
    "OPEN",
    "Agent",
    "Find",
    "Found",
    "Give",
    "Job",
    "Look",
    "Result",
    "ResultFile",
    "Said",
    "Say",
    "Step",
    "Stop",
    "Task",
    "TaskState",
    "Tasks",
    "There",
    "Waits",
    "You",
]
