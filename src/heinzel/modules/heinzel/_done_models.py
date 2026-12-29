"""What a person sees of what their Heinzel has done: files, ended work and every call of a tool (ADR 0242).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel.modules.heinzel._command_models import How, State
from heinzel.modules.heinzel._search_models import Searched
from heinzel.spec._model import BaseModel

LONGEST: Final = 60_000
"""The most letters of one text that is opened."""
ALL: Final = 1_000_000
"""The same when its person asks for all of it."""
Before = Annotated[str, Field(max_length=200, description="Go on behind this place, as `before` of the last answer.")]
Words = Annotated[str, Field(max_length=200, description="Only what holds these words.")]


class DoneFor(BaseModel):
    """The answer something was done for, so that a person knows why."""

    turn: str = Field(default="", description="The answer; empty when hz doesn't know it.")
    by: Literal["person", "job", "hz"] = Field(description="Who began it: you, one of its jobs, or hz.")
    asked: str = Field(default="", description="The first words of the message it answered.")
    job: str = Field(default="", description="The job, if one began it.")
    at: datetime | None = Field(default=None, description="When that was.")


# Files ----------------------------------------------------------------------------------------------------------------


class DoneBy(BaseModel):
    """Who was at work when a file changed."""

    session_id: str = Field(description="The Heinzel; empty when its chat was deleted.")
    heinzel: str = Field(description="What you call it.")
    helper: str = Field(default="", description="The task of its sub-Heinzel, when that did it.")
    command: str = Field(default="", description="The command that ran, by its id; empty for a tool of hz.")
    name: str = Field(description="What it was doing, in the Heinzel's words.")


class DoneEarlier(BaseModel):
    """How often something was done to a file before its newest change."""

    made: int = Field(ge=0, description="How often it was made.")
    changed: int = Field(ge=0, description="How often it was changed.")
    removed: int = Field(ge=0, description="How often it was removed.")
    later: bool = Field(description="Whether somebody else changed it since the newest change of this Heinzel.")


class DoneFile(BaseModel):
    """One file that was made, changed or removed."""

    id: str = Field(description="What `open` takes.")
    at: datetime = Field(description="When.")
    what: Literal["made", "changed", "removed"] = Field(description="What happened to it.")
    path: str = Field(description="The file, in its folder.")
    where: str = Field(description="The folder, by its name.")
    size: int | None = Field(description="How large it was then; none when it was removed.")
    who: list[DoneBy] = Field(
        description="More than one: they worked at the same time, and hz can't tell which it was."
    )
    why: DoneFor | None = Field(default=None, description="The answer it was done for, when that is sure.")
    number: int = Field(description="What `space-restore` takes, with `folder`.")
    folder: str = Field(default="", description="The folder you gave it; empty for the shared one.")
    can_restore: bool = Field(description="Whether what it was before can be brought back.")
    restored: bool = Field(default=False, description="Whether you have brought that back.")
    earlier: DoneEarlier | None = Field(
        default=None, description="In the list of files, which has each file once: what was done to it before."
    )
    outside: bool = Field(description="Whether it may hold a stranger's words.")


class DoneLine(BaseModel):
    """One line of what changed in a file."""

    sign: Literal["+", "-", " ", "@"] = Field(description="New, gone, the same, or: here some are left out.")
    text: str = Field(description="The line.")


class DoneFileOpened(BaseModel):
    """One file after a change, and what is different."""

    id: str = Field(description="Which change it is.")
    kind: Literal["text", "picture", "other"] = Field(description="What hz can show of it.")
    text: str = Field(default="", description="What was in it after this change; before it, when it was removed.")
    picture: str = Field(default="", description="A picture hz drew of it, in base64.")
    lines: list[DoneLine] = Field(default_factory=list[DoneLine], description="What changed, line by line.")
    kept_before: bool = Field(description="Whether hz still has what it was before.")
    kept_after: bool = Field(description="Whether hz still has what it was after this change.")
    whole: bool = Field(default=True, description="Whether that is all of it.")
    hidden: bool = Field(default=False, description="Whether hz has taken out what looks like a key.")


class DoneFiles(BaseModel):
    """What a Heinzel did to files, the newest first."""

    able: bool = Field(description="Whether Heinzels work with files here.")
    files: list[DoneFile] = Field(default_factory=list[DoneFile], description="The files, the newest first.")
    before: str = Field(default="", description="The place to go on from; empty at the first day.")
    opened: DoneFileOpened | None = Field(default=None, description="The one that was asked for.")


# Ended commands and sub-Heinzels --------------------------------------------------------------------------------------


class DoneWork(BaseModel):
    """A command or a sub-Heinzel, at work or ended."""

    id: str = Field(description="What `open` takes.")
    kind: Literal["command", "helper"] = Field(description="A command, or a sub-Heinzel.")
    name: str = Field(description="What it was for, in the Heinzel's words.")
    state: State = Field(description="Whether it is at work, and else how it ended.")
    words: str = Field(description="How it ended, in one line; while it works, the newest it said or does.")
    started: datetime = Field(description="When it began.")
    ended: datetime | None = Field(description="None while it works.")
    seconds: float = Field(ge=0, description="How long it took, or has worked so far.")
    background: bool | None = Field(
        default=None, description="Whether no answer waited for it; none when hz no longer knows."
    )
    why: DoneFor | None = Field(default=None, description="The answer it was started for.")
    model: str = Field(default="", description="What a sub-Heinzel ran on.")
    effort: str = Field(default="", description="How hard it thinks; empty for a command.")
    cost_usd: float | None = Field(default=None, description="What a sub-Heinzel cost at list prices, when known.")
    billing: str = Field(default="", description="`plan`: nobody is billed for it.")


class DoneWorkOpened(BaseModel):
    """One of them, with what it said."""

    id: str = Field(description="Which one it is.")
    name: str = Field(default="", description="What it was for, in the Heinzel's words.")
    running: bool = Field(default=False, description="Whether it is still at work, so more may follow.")
    line: str = Field(default="", description="The command itself, or the whole task of a sub-Heinzel.")
    folder: str = Field(default="", description="Where a command began.")
    text: str = Field(description="What it printed or answered.")
    first: int = Field(default=1, ge=1, description="Which line of the output the text begins with.")
    whole: bool = Field(description="Whether nothing follows behind this text.")
    outside: bool = Field(description="Whether it may hold a stranger's words.")
    hidden: bool = Field(default=False, description="Whether hz has taken out what looks like a key.")
    files: list[DoneFile] = Field(default_factory=list[DoneFile], description="The files it changed.")
    steps: "list[DoneCall]" = Field(  # pyright: ignore[reportUnknownVariableType]
        default_factory=list, description="What a sub-Heinzel did."
    )


class DoneWorks(BaseModel):
    """A Heinzel's commands and sub-Heinzels, the newest first."""

    works: list[DoneWork] = Field(default_factory=list[DoneWork], description="What has ended.")
    running: list[DoneWork] = Field(default_factory=list[DoneWork], description="What is at work now.")
    before: str = Field(default="", description="The place to go on from; empty at the first day.")
    opened: DoneWorkOpened | None = Field(default=None, description="The one that was asked for.")


# Calls ----------------------------------------------------------------------------------------------------------------


class DoneCommand(BaseModel):
    """One command of a call, and how it stands."""

    id: str = Field(description="Which one it is, as `done-work` takes it.")
    state: State = Field(description="Whether it is at work, and else how it ended.")
    how: How | None = Field(default=None, description="What ended it; none while it is at work.")
    code: int = Field(default=0, description="The number it ended with; 0 says that it worked.")
    by_you: bool = Field(default=False, description="Whether you stopped it, and not its Heinzel or hz.")


class DoneCall(BaseModel):
    """One call of a tool."""

    id: int = Field(description="What `open` takes.")
    at: datetime = Field(description="When.")
    seconds: float | None = Field(
        default=None,
        ge=0,
        description="How long it took, with the commands and the sub-Heinzel it started; none while it has no end.",
    )
    waited: float | None = Field(
        default=None, ge=0, description="How long the answer waited for it; less when it went on beside the answer."
    )
    tool: str = Field(description="Its name in the record, for the filter.")
    title: str = Field(description="What it does, in plain words.")
    said: str = Field(
        default="",
        description="What the Heinzel wrote before this call, where only a copy has it; with `turn` alone.",
    )
    about: str = Field(default="", description="On what, in a few words.")
    status: Literal[
        "running", "completed", "stopped", "proposed", "failed", "denied", "unchanged", "impossible", "dropped"
    ] = Field(
        description="How it ended, as its commands or its sub-Heinzel did; proposed waits for your yes, unchanged was "
        "so already, impossible is nothing it can do, dropped was begun when the answer ended."
    )
    by_you: bool = Field(default=False, description="Of one that was stopped: whether you did it.")
    commands: list[str] = Field(
        default_factory=list[str], description="The commands it started, by their ids, the oldest first."
    )
    went: list[DoneCommand] = Field(default_factory=list[DoneCommand], description="How each of them stands.")
    commands_failed: int = Field(default=0, ge=0, description="How many of its commands did not work.")
    not_begun: int = Field(default=0, ge=0, description="How many of those never began; what came back says why.")
    helper: str = Field(default="", description="The sub-Heinzel it started, by its id.")
    calls: "list[DoneCall]" = Field(  # pyright: ignore[reportUnknownVariableType]
        default_factory=list, description="What that one did."
    )


class DoneAnswer(BaseModel):
    """An answer with the calls made for it."""

    why: DoneFor = Field(description="What the answer was for.")
    calls: list[DoneCall] = Field(description="The calls, in their order.")
    began: datetime | None = Field(
        default=None, description="When the Heinzel began to work on it; told only for one answer."
    )


class DoneField(BaseModel):
    """One thing that went into a call."""

    name: str = Field(description="What it is called.")
    value: str = Field(description="What went in.")


class DoneCallOpened(BaseModel):
    """What went into a call, and what came back."""

    id: int = Field(description="Which call it is.")
    copy_kept: Literal["yes", "run", "search", "no"] = Field(
        description="Whether hz has it: never of a job's run, nor from the moment an answer searched the web."
    )
    went_in: list[DoneField] = Field(default_factory=list[DoneField], description="What went into it.")
    came_back: str = Field(default="", description="What came back; of a sub-Heinzel what it found.")
    back_kept: bool = Field(
        default=True, description="Whether hz has what came back: not when the answer broke off before that was kept."
    )
    ended: str = Field(default="", description="Of a sub-Heinzel that did not work: how it ended, in one line.")
    whole: bool = Field(default=True, description="Whether that is all of it.")
    hidden: bool = Field(default=False, description="Whether hz has taken out what looks like a key.")
    outside: bool = Field(default=False, description="Whether what came back may hold a stranger's words.")
    coming: bool = Field(
        default=False, description="Whether it still comes: the call runs, or hz has not kept what came back yet."
    )
    searched: Searched | None = Field(
        default=None, description="The search it made, where hz keeps no copy: what it found is not among it."
    )


class DoneTool(BaseModel):
    """A tool the Heinzel has used."""

    tool: str = Field(description="The tool's name.")
    title: str = Field(description="What a person calls it.")
    calls: int = Field(ge=1, description="How often it was called.")


class DoneCalls(BaseModel):
    """Every call of a Heinzel, by the answer it was made for, the newest first."""

    answers: list[DoneAnswer] = Field(
        default_factory=list[DoneAnswer], description="The answers with their calls, the newest first."
    )
    tools: list[DoneTool] = Field(default_factory=list[DoneTool], description="What it has used, the most used first.")
    before: str = Field(default="", description="The place to go on from; empty at the first day.")
    looked_to: datetime | None = Field(default=None, description="How far back a search has looked so far.")
    opened: DoneCallOpened | None = Field(default=None, description="The call that was asked for.")


__all__ = [
    "ALL",
    "LONGEST",
    "Before",
    "DoneAnswer",
    "DoneBy",
    "DoneCall",
    "DoneCallOpened",
    "DoneCalls",
    "DoneCommand",
    "DoneField",
    "DoneFile",
    "DoneFileOpened",
    "DoneFiles",
    "DoneFor",
    "DoneLine",
    "DoneTool",
    "DoneWork",
    "DoneWorkOpened",
    "DoneWorks",
    "Words",
]
