"""A scheduled task of Claude, what a Heinzel needs to take it over, and how far that is (ADR 0250). Records only.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from heinzel.modules.heinzel._job_models import Access, HeinzelJob
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

TaskKey = Annotated[
    str, Field(pattern=r"^[a-f0-9]{16}$", description="The task, as `claude-tasks` names it; no name of an account.")
]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Source = Literal["code", "cowork", "told"]
"""Claude Desktop's Code tab, its Cowork, or described by an agent because it is not on this Mac."""
State = Literal["found", "proposed", "trial", "moved"]
MAX_PROMPT = 60_000
MAX_TITLE = 80


class ToolUsed(BaseModel):
    """A tool somebody allowed this task for good."""

    name: str = Field(max_length=256, description="Its name at Claude, such as `Bash`.")
    rule: str = Field(default="", max_length=1000, description="For what, such as `git status:*`; empty: for all.")


class ClaudeTask(BaseModel):
    """A scheduled task as it stands at Claude."""

    key: TaskKey
    source: Source = Field(description="Where it is: `code`, `cowork`, or `told` by an agent.")
    title: str = Field(description="Its name there.")
    about: str = Field(default="", description="Its own short description.")
    prompt: str = Field(default="", description="The whole prompt, word for word.")
    cron: str = Field(default="", description="Its times, as a cron line in local time; empty: once, or by hand.")
    once: AwareDatetime | None = Field(default=None, description="The one moment at which it runs.")
    on: bool = Field(default=True, description="Whether it is on at Claude.")
    in_cloud: bool = Field(default=False, description="Whether it runs in Claude's cloud by now.")
    folders: list[str] = Field(default_factory=list[str], description="The folders it was given.")
    tools: list[ToolUsed] = Field(default_factory=list[ToolUsed], description="The tools it may use for good.")
    changes: bool = Field(default=False, description="Whether it may change files in its folders without asking.")
    last_run: AwareDatetime | None = Field(default=None, description="When it ran last.")
    problem: str = Field(default="", description="Why hz can't read all of it; empty when it can.")


class ScheduledTask(BaseModel):
    """A task on the list, with how far a Heinzel is with it."""

    key: TaskKey
    source: Source = Field(description="Where it is: `code`, `cowork`, or `told` by an agent.")
    title: str = Field(description="Its name.")
    about: str = Field(default="", description="Its own short description.")
    when: str = Field(description="Its times in words.")
    on: bool = Field(description="Whether the old one is on, as far as hz can see.")
    sees: bool = Field(
        default=True, description="Whether hz sees by itself when the old one is off; else the person says so."
    )
    last_run: AwareDatetime | None = Field(default=None, description="When the old one ran last.")
    state: State = Field(
        description="`found`, `proposed` by an agent, on `trial` beside the old one, or `moved`: the old one is off."
    )
    proposed_by: str = Field(default="", description="The agent that proposed it.")
    session_id: SessionId | None = Field(default=None, description="The Heinzel that does it now.")
    heinzel: str = Field(default="", description="What that Heinzel is called.")
    job_id: str = Field(default="", description="Its job.")
    paused: bool = Field(default=False, description="Whether that job is paused: then nobody may be doing it.")
    changed: bool = Field(default=False, description="Whether the prompt or the times at Claude are others since.")
    problem: str = Field(default="", description="Why hz can't read all of it.")


class ScheduledTasks(BaseModel):
    """The scheduled tasks hz knows of."""

    tasks: list[ScheduledTask] = Field(default_factory=list[ScheduledTask], description="Those on this Mac, and told.")
    problems: list[str] = Field(default_factory=list[str], description="What hz could not read, in plain words.")


NeedKind = Literal[
    "times", "command", "folder", "web", "search", "connector", "data", "notice", "alert", "memory", "length", "other"
]


class Need(BaseModel):
    """One thing the task needs."""

    kind: NeedKind = Field(description="What kind of thing.")
    what: str = Field(max_length=300, description="Which one, such as a program, a folder or a connector.")
    has: bool = Field(description="Whether a Heinzel has it once the person has pressed.")
    says: str = Field(default="", max_length=600, description="How, or what is missing, in hz's words.")


class TakeoverPlan(BaseModel):
    """What one press would make of a task."""

    task: ClaudeTask = Field(description="The task as it stands at Claude.")
    when: str = Field(description="The old times in words.")
    job: HeinzelJob | None = Field(default=None, description="The job as it would be; null when it can't be one.")
    new_when: str = Field(default="", description="The times the job would have, in words.")
    same_times: bool = Field(default=False, description="Whether both come at the same times.")
    needs: list[Need] = Field(default_factory=list[Need], description="What it needs, the missing things first.")
    access: Access = Field(default_factory=Access, description="All the Heinzel may use by itself after the press.")
    skill: str = Field(default="", description="The skill the prompt becomes when it is too long for a job.")
    heinzel: str = Field(description="What the new Heinzel is called.")
    limits: list[str] = Field(default_factory=list[str], description="What holds for every run of a Heinzel.")
    problem: str = Field(default="", description="Why it can't be taken over; empty when it can.")
    digest: Digest = Field(description="What the press must name.")


class RunResult(BaseModel):
    """What came of one run."""

    at: AwareDatetime = Field(description="When it began.")
    text: str = Field(default="", description="What it said at the end.")
    went: str = Field(default="", description="Why there is no text, or why it is not whole; else empty.")
    seconds: float | None = Field(default=None, description="How long it took.")


class Compared(BaseModel):
    """The latest results of both, the newest first."""

    task: ScheduledTask = Field(description="The task, with how far it is.")
    heinzel: list[RunResult] = Field(default_factory=list[RunResult], description="Those of the Heinzel.")
    claude: list[RunResult] = Field(default_factory=list[RunResult], description="Those of the old task.")
    problem: str = Field(default="", description="Why hz has none of the old task.")


class TakenOver(BaseModel):
    """What a press has made."""

    task: ScheduledTask = Field(description="The task, with how far it is.")
    session_id: SessionId = Field(description="The Heinzel that does it now.")
    job_id: str = Field(description="Its job.")


__all__ = [
    "MAX_PROMPT",
    "MAX_TITLE",
    "ClaudeTask",
    "Compared",
    "Need",
    "RunResult",
    "ScheduledTask",
    "ScheduledTasks",
    "TakenOver",
    "TakeoverPlan",
    "TaskKey",
    "ToolUsed",
]
