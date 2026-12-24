"""Where a long-lived hz process spends its CPU time, as one typed report (ADR 0184).

The sampler writes it, Doctor and the Today widget read it, and the web app draws it. It holds bucket kinds and names,
counts and process facts only: no frames, file names, arguments, command lines or host name.

`ActivityRecorder` is what the label sites talk to: a connector call, an operation, a job and a head request each say
what runs on the current thread, and the supervisor credits the CPU time of a job's child process to that job.
"""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol, Self, get_args

from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator

from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

BucketKind = Literal["connector", "job", "operation", "internal", "library", "native", "other"]
"""What a bucket counts: a connector call, a job, an operation run in the process, an `hz <area>` of the core, a
`library <package>`, `native/unattributed` CPU no thread explains, or the overflow beyond `MAX_BUCKETS`."""
HeadName = Literal["mcp", "rest", "scheduler", "cli", "other"]
"""The head a request came through: the MCP server, the REST API (and the web app on it), the background scheduler,
a command line, or anything else."""
ProcessRole = Literal["web", "daemon", "mcp", "job"]
"""Which long-lived hz process this is: the web app's server, the background service's supervisor, an MCP server, or
a job's child process."""
SamplerMode = Literal["running", "slowed", "paused", "off"]
"""`slowed`: the overhead guard lowered the rate; `paused`: it stopped sampling; `off`: the kill switch is set."""
Precision = Literal["exact", "estimated"]
"""`exact`: shares come from per-thread CPU clocks; `estimated`: scaled to the process's CPU time instead."""
WindowSeconds = Literal[60, 300, 3600]
"""The three windows a report holds: the last minute, five minutes and hour."""

WINDOWS: tuple[WindowSeconds, ...] = (60, 300, 3600)
MAX_BUCKETS = 32
"""Buckets per window; what is beyond them is counted in one `other` bucket."""
MAX_NAME = 120
"""Characters of a bucket, process or child name: a name, never a command line."""
MAX_CHILDREN = 5
"""Child process names a report lists, the busiest first."""
MAX_PROBLEMS = 20


def _name(value: str) -> str:
    """One clean line of at most `MAX_NAME` characters: names end up in terminals and prompts (ADR 0028).

    Raises:
        ValueError: If nothing visible is left.
    """
    name = " ".join(clean_text(value).split())[:MAX_NAME]
    if not name:
        msg = "A name needs a visible character"
        raise ValueError(msg)
    return name


def _optional_name(value: str | None) -> str | None:
    return None if value is None else _name(value)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ActivityBucket(_Model):
    """CPU time of one kind of work in a window."""

    kind: BucketKind = Field(description="What the bucket counts.")
    name: str = Field(
        min_length=1,
        description="The connector, job (`<module>:<job>`), operation, core area, library package, or "
        "`native/unattributed`, `diagnostics (this view)` or `other`.",
    )
    plugin: str | None = Field(default=None, description="The plugin distribution that owns it; none for the core.")
    cpu_percent: float = Field(ge=0, description="Percent of one core over the window; can exceed 100.")
    share: float = Field(ge=0, le=1, description="Fraction of the process's CPU time in the window, 0 to 1.")

    @field_validator("name", "plugin")
    @classmethod
    def _clean(cls, value: str | None) -> str | None:
        return _optional_name(value)


class HeadShare(_Model):
    """CPU time of the work one head asked for in a window."""

    head: HeadName = Field(description="The head the work came through.")
    cpu_percent: float = Field(ge=0, description="Percent of one core over the window; can exceed 100.")
    share: float = Field(ge=0, le=1, description="Fraction of the process's CPU time in the window, 0 to 1.")


class ActivityWindow(_Model):
    """One window of a process: its CPU time and how it splits, the busiest first."""

    seconds: WindowSeconds = Field(description="How far the window reaches back.")
    covered_seconds: float = Field(
        ge=0,
        description="How much of the window the sampler saw; less than `seconds` right after the process started.",
    )
    cpu_percent: float = Field(ge=0, description="The process's CPU, percent of one core over what was covered.")
    buckets: list[ActivityBucket] = Field(
        default_factory=list[ActivityBucket],
        max_length=MAX_BUCKETS,
        description="The busiest kinds of work, largest first.",
    )
    heads: list[HeadShare] = Field(
        default_factory=list[HeadShare],
        max_length=len(get_args(HeadName)),
        description="Who asked: the share per head.",
    )

    @model_validator(mode="after")
    def _covered_within(self) -> Self:
        if self.covered_seconds > self.seconds:
            msg = f"A {self.seconds}-second window can't cover {self.covered_seconds} seconds"
            raise ValueError(msg)
        return self


class ProcessFacts(_Model):
    """What the operating system says about the process; read on request, not by the sampler."""

    role: ProcessRole = Field(description="Which hz process this is.")
    name: str = Field(min_length=1, description="The process name as the operating system shows it.")
    pid: int = Field(gt=0, description="The process id.")
    parent_pid: int | None = Field(default=None, gt=0, description="The parent process id, if known.")
    parent_name: str | None = Field(default=None, description="The parent's process name only.")
    started_at: AwareDatetime = Field(description="When the process started.")
    uptime_seconds: float = Field(ge=0, description="Seconds since the process started.")
    threads: int = Field(ge=0, description="Threads in the process.")
    children: int = Field(ge=0, description="Child processes, all levels.")
    top_children: list[str] = Field(
        default_factory=list, max_length=MAX_CHILDREN, description="Names of the busiest children, never commands."
    )
    rss_mb: float = Field(ge=0, description="Resident memory now, in megabytes.")
    peak_rss_mb: float | None = Field(default=None, ge=0, description="Peak resident memory, where the system says.")
    open_files: int | None = Field(default=None, ge=0, description="Open file descriptors, where the system says.")

    @field_validator("name", "parent_name")
    @classmethod
    def _clean(cls, value: str | None) -> str | None:
        return _optional_name(value)

    @field_validator("top_children")
    @classmethod
    def _clean_children(cls, value: list[str]) -> list[str]:
        return [_name(child) for child in value]


class SamplerState(_Model):
    """How the sampler runs: its rate, its own cost and how exact its shares are."""

    state: SamplerMode = Field(description="Whether the sampler is running, paused or off.")
    interval_ms: int = Field(ge=0, description="Time between samples; 0 when paused or off.")
    overhead_percent: float = Field(ge=0, description="The sampler's own CPU, percent of one core over 60 seconds.")
    precision: Precision = Field(description="Whether per-thread CPU is measured or estimated.")


class ProcessActivity(_Model):
    """One long-lived hz process: its facts, its three windows and its sampler."""

    facts: ProcessFacts = Field(description="Process id, role, memory and children.")
    windows: list[ActivityWindow] = Field(
        default_factory=list[ActivityWindow], max_length=len(WINDOWS), description="One entry per kept time window."
    )
    sampler: SamplerState = Field(description="How the sampler is doing.")
    sampled_at: AwareDatetime = Field(description="When the process last wrote its snapshot.")

    @field_validator("windows")
    @classmethod
    def _one_of_each(cls, value: list[ActivityWindow]) -> list[ActivityWindow]:
        seconds = [window.seconds for window in value]
        if len(set(seconds)) != len(seconds):
            msg = f"Each window appears once, not {seconds}"
            raise ValueError(msg)
        return value


class ActivityReport(_Model):
    """Every long-lived hz process on this computer, and what kept the report from being complete."""

    processes: list[ProcessActivity] = Field(
        default_factory=list[ProcessActivity], description="The reporting hz processes."
    )
    problems: list[str] = Field(
        default_factory=list,
        max_length=MAX_PROBLEMS,
        description="What could not be read, in plain words (a stale snapshot, a clock that failed).",
    )

    @field_validator("problems")
    @classmethod
    def _clean_problems(cls, value: list[str]) -> list[str]:
        return [" ".join(clean_text(problem).split())[:300] for problem in value]


@dataclass(frozen=True, slots=True)
class BucketKey:
    """The bucket a credit goes to: a kind, a name and the owning plugin, if any."""

    kind: BucketKind
    name: str
    plugin: str | None = None


class ActivityRecorder(Protocol):
    """What label sites tell the sampler. Every method is cheap: `label` and `head` are on hot paths."""

    def label(self, kind: BucketKind, name: str, plugin: str | None = None) -> AbstractContextManager[None]:
        """Charge the current thread's CPU time to this bucket while the block runs; nested labels win."""
        ...

    def head(self, name: HeadName) -> AbstractContextManager[None]:
        """Charge the current thread's CPU time to this head while the block runs."""
        ...

    def credit(self, bucket: BucketKey, cpu_seconds: float) -> None:
        """Add CPU time measured elsewhere, such as a job's child process tree, to a bucket now."""
        ...


__all__ = [
    "MAX_BUCKETS",
    "MAX_CHILDREN",
    "MAX_NAME",
    "MAX_PROBLEMS",
    "WINDOWS",
    "ActivityBucket",
    "ActivityRecorder",
    "ActivityReport",
    "ActivityWindow",
    "BucketKey",
    "BucketKind",
    "HeadName",
    "HeadShare",
    "Precision",
    "ProcessActivity",
    "ProcessFacts",
    "ProcessRole",
    "SamplerMode",
    "SamplerState",
    "WindowSeconds",
]
