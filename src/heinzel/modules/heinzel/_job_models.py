"""What a Heinzel's job is, what it may do, and what is asked of the person (ADR 0194). Records only, no effects."""

from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints, model_validator

from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId, SessionId
from heinzel.spec._model import BaseModel

MAX_TASK = 6000
MAX_COMMANDS = 40
MAX_COMMAND_SECONDS = 600
MAX_TURN_MINUTES = 10

ClockTime = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Word = Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]
"""One word of a command: handed to the program as it is, no shell reads it."""
ExitCode = Annotated[int, Field(ge=0, le=255, strict=True)]
KeyPath = Annotated[str, StringConstraints(max_length=200, pattern=r"^[^.\x00-\x1f\x7f]+(?:\.[^.\x00-\x1f\x7f]+)*$")]
"""A key of a JSON answer, or one inside another: `stale`, `due.items`."""
DATES: Final = ("{today}", "{yesterday}")
"""Words hz replaces with a date, YYYY-MM-DD, seen from the time the run was meant for; only as a whole word."""


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class JobWhen(_Fixed):
    """When a job runs, in the workspace's own time; nothing set means only when asked."""

    times: list[ClockTime] = Field(default_factory=list[ClockTime], max_length=24, description="Clock times, HH:MM.")
    days: list[Weekday] = Field(
        default_factory=list[Weekday], max_length=7, description="Weekdays; empty means every day."
    )
    every_minutes: int | None = Field(
        default=None, ge=5, le=1440, strict=True, description="Instead of clock times: every so many minutes."
    )

    @model_validator(mode="after")
    def one_way(self) -> "JobWhen":
        """Clock times or an interval, each time and day once.

        Raises:
            ValueError: If both are set, days stand without times, or something is there twice.
        """
        if self.every_minutes is not None and (self.times or self.days):
            msg = "Choose clock times or every so many minutes, not both"
            raise ValueError(msg)
        if self.days and not self.times:
            msg = "Choose at least one time for these days"
            raise ValueError(msg)
        if len(set(self.times)) != len(self.times) or len(set(self.days)) != len(self.days):
            msg = "Name each time and each day once"
            raise ValueError(msg)
        return self


class JobCommand(_Fixed):
    """One exact command, the same words every time."""

    says: str = Field(min_length=1, max_length=120, description="What its answer tells, in a few plain words.")
    argv: list[Word] = Field(
        min_length=1,
        max_length=40,
        description="The program and its words; no shell. The whole words `{today}` and `{yesterday}` become the date, "
        "YYYY-MM-DD; every other word stays as it is.",
    )
    reading: str = Field(
        default="",
        max_length=800,
        description="How to read the answer: what is good, what is bad, what is a known wait.",
    )
    timeout_seconds: int = Field(default=60, ge=1, le=MAX_COMMAND_SECONDS, strict=True, description="Longest run.")
    codes: list[ExitCode] = Field(
        default_factory=lambda: [0],
        min_length=1,
        max_length=8,
        description="The exit codes that count as an answer; with any other one the answer is not known.",
    )
    keep: list[KeyPath] = Field(
        default_factory=list[KeyPath],
        max_length=20,
        description="When the answer is JSON: the keys the Heinzel hears, like `stale` or `due.items`; empty means "
        "all of it. The whole answer stays with the run.",
    )


class MayCommands(_Fixed):
    """Run these commands in this folder before each turn; the Heinzel gets their answers, never a choice."""

    kind: Literal["commands"] = Field(default="commands", description="This entry runs commands.")
    folder: str = Field(
        min_length=2,
        max_length=1000,
        pattern=r"^(?:/|~/)[^\x00-\x1f\x7f]*$",
        description="The folder, as a full path; `~/` is your home folder, and hz keeps the real path it leads to.",
    )
    commands: list[JobCommand] = Field(min_length=1, max_length=MAX_COMMANDS, description="In this order.")


class MayRead(_Fixed):
    """Read one kind of the person's data in this job (ADR 0193)."""

    kind: Literal["read"] = Field(default="read", description="This entry reads a kind of data.")
    data: Literal["work-items", "mail", "calendar", "documents"] = Field(description="The kind of data.")


May = Annotated[MayCommands | MayRead, Field(discriminator="kind")]


class HeinzelJob(_Fixed):
    """What the person agrees to with one yes: every word of it counts."""

    job_id: RequestId = Field(description="Stays the same when the job changes.")
    title: str = Field(min_length=1, max_length=80, description="A short name for the job.")
    task: str = Field(min_length=1, max_length=MAX_TASK, description="What to do, in plain words.")
    when: JobWhen = Field(default_factory=JobWhen, description="When it runs.")
    may: list[May] = Field(default_factory=list[May], max_length=20, description="All it may do without asking.")
    tell: Literal["needs-you", "every-time", "never"] = Field(
        default="needs-you", description="When it sends a notice; the report is in the chat every time."
    )
    minutes: int = Field(default=5, ge=1, le=MAX_TURN_MINUTES, strict=True, description="Longest turn, after commands.")


class TakesOver(_Fixed):
    """Something else does this task today; hz never switches that off itself."""

    what: str = Field(min_length=1, max_length=200, description="The old task, as the person knows it.")
    where: str = Field(min_length=1, max_length=200, description="Where it runs today.")
    beside: bool = Field(default=True, description="Both run for now; false: the person switches the old one off.")


class NewHeinzel(_Fixed):
    """Another Heinzel that is suggested; its jobs come with it and are part of the same yes."""

    name: str = Field(min_length=1, max_length=100, description="Its name.")
    role: str = Field(min_length=1, max_length=600, description="What it is there for, in plain words.")
    appearance: HeinzelAppearance | None = Field(default=None, description="Its look; null lets hz pick one.")
    jobs: list[HeinzelJob] = Field(default_factory=list[HeinzelJob], max_length=10, description="Its first jobs.")


class Move(_Fixed):
    """A move to another workspace of the person."""

    workspace: str = Field(min_length=1, max_length=200, description="The name of the workspace it would move to.")


class HeinzelAsk(BaseModel):
    """One question to the person: a stored text and one press."""

    ask_id: RequestId = Field(description="This question.")
    session_id: SessionId = Field(description="The Heinzel that asks, or that the person changes.")
    by: Literal["heinzel", "person"] = Field(description="Who wrote it.")
    why: str = Field(default="", max_length=600, description="The Heinzel's reason, in its own words.")
    job: HeinzelJob | None = Field(default=None, description="A new job, or a changed one.")
    heinzel: NewHeinzel | None = Field(default=None, description="Another Heinzel.")
    move: Move | None = Field(default=None, description="A move.")
    takes_over: TakesOver | None = Field(default=None, description="The old task a job would take over.")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$", description="What the press must name.")
    asked_at: AwareDatetime = Field(description="When it was asked.")
    state: Literal["open", "yes", "no", "replaced"] = Field(default="open", description="How it stands.")
    answered_at: AwareDatetime | None = Field(default=None, description="When it was answered.")
    approved: HeinzelJob | None = Field(
        default=None, description="The job as it is approved today; null for a new one. hz fills it in."
    )

    @model_validator(mode="after")
    def one_thing(self) -> "HeinzelAsk":
        """Exactly one of a job, a Heinzel or a move.

        Raises:
            ValueError: If it asks for nothing or for several things.
        """
        if sum(each is not None for each in (self.job, self.heinzel, self.move)) != 1:
            msg = "A question asks for one thing"
            raise ValueError(msg)
        return self


class CommandAnswer(BaseModel):
    """What one command said in one run, kept as it was."""

    says: str = Field(description="What the command is for.")
    command: str = Field(description="The command as one line, for reading.")
    outcome: Literal["answered", "failed", "timed-out", "missing", "not-run"] = Field(
        description="Only `answered` is an answer; everything else means: not known."
    )
    exit_code: int | None = Field(default=None, description="The program's exit code.")
    seconds: float = Field(default=0, ge=0, description="How long it took.")
    output: str = Field(default="", description="What it printed, cut at a limit.")
    cut: bool = Field(default=False, description="Whether the output was cut.")
    note: str = Field(
        default="",
        description="What hz says about it, in plain words: why it is not known, what was cut, or what is missing.",
    )


class JobRun(BaseModel):
    """One run of a job."""

    run_id: str = Field(description="This run.")
    job_id: RequestId = Field(description="The job.")
    meant_for: AwareDatetime | None = Field(default=None, description="The time it was due; null for Try it now.")
    started_at: AwareDatetime = Field(description="When it began.")
    seconds: float | None = Field(default=None, description="How long it took; null while it runs.")
    outcome: Literal["running", "done", "failed", "skipped"] = Field(description="How it ended.")
    reason: str = Field(default="", max_length=600, description="Why it failed or was skipped, in plain words.")
    report: str = Field(default="", description="The Heinzel's report.")
    answers: list[CommandAnswer] = Field(default_factory=list[CommandAnswer], description="What the commands said.")


class JobView(BaseModel):
    """A job as it stands."""

    job: HeinzelJob = Field(description="The approved job; before the first yes, the one that waits.")
    state: Literal["waiting", "on", "paused"] = Field(description="Waiting for a yes, on, or paused by the person.")
    problem: str = Field(default="", description="Why it can't run now, in plain words; empty when it can.")
    next_run: AwareDatetime | None = Field(default=None, description="When it runs next.")
    last_run: JobRun | None = Field(default=None, description="The latest run, without the commands' answers.")
    open_ask: HeinzelAsk | None = Field(default=None, description="A question about this job that waits.")


class HeinzelJobs(BaseModel):
    """A Heinzel's role, its jobs and what it waits for."""

    session_id: SessionId = Field(description="The Heinzel.")
    role: str = Field(default="", description="What it is there for, in plain words.")
    jobs: list[JobView] = Field(default_factory=list[JobView], description="Its jobs, oldest first.")
    asks: list[HeinzelAsk] = Field(default_factory=list[HeinzelAsk], description="Its open questions, oldest first.")
    zone: str = Field(description="The time zone of the workspace, whose clock the times mean, e.g. Europe/Berlin.")
    home: str = Field(description="Your home folder in this workspace; a folder may start with `~/` for it.")
    service: bool = Field(description="Whether the background service runs; without it no job starts by itself.")
    readable: list[Literal["work-items", "mail", "calendar", "documents"]] = Field(
        description="The kinds of data a job can read here now; a job that names another one is refused."
    )
    together_minutes: int = Field(
        description="How long all commands of one run may take together, in minutes; the same for every job."
    )
