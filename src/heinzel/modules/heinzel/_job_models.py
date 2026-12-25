"""What a Heinzel's job is, what it may use, and what is asked of the person (ADR 0194). Records only, no effects."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints, model_validator

from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId, SessionId
from heinzel.spec._model import BaseModel

MAX_TASK = 6000
MAX_ROLE = 2000

MINUTES_APART = 5
"""How often a job runs at most, by an interval or by clock times."""

OneLine = StringConstraints(pattern=r"^[^\x00-\x1f\x7f\x85\u2028\u2029]*$")
"""A name or a title is one line: a second one could look like words of hz on a card or in a notice."""
ClockTime = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Tell = Literal["needs-you", "every-time", "never"]
DataWord = Literal["work-items", "mail", "calendar", "documents"]
Folder = Annotated[str, StringConstraints(min_length=2, max_length=1000, pattern=r"^(?:/|~/)[^\x00-\x1f\x7f]*$")]
"""A folder as a full path; `~/` is the home folder, and hz keeps the real path it leads to."""


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class JobWhen(_Fixed):
    """When a job runs, in the workspace's own time; nothing set means only when asked."""

    times: list[ClockTime] = Field(default_factory=list[ClockTime], max_length=24, description="Clock times, HH:MM.")
    days: list[Weekday] = Field(
        default_factory=list[Weekday], max_length=7, description="Weekdays; empty means every day."
    )
    every_minutes: int | None = Field(
        default=None,
        ge=MINUTES_APART,
        le=1440,
        strict=True,
        description="Instead of clock times: every so many minutes.",
    )
    first: ClockTime | None = Field(
        default=None,
        description="With every so many minutes: the first time of the day, e.g. 08:00; null means day and night.",
    )
    last: ClockTime | None = Field(
        default=None,
        description="With `first`: no run after this time, one exactly then counts; before `first` it is the next day.",
    )

    @model_validator(mode="after")
    def one_way(self) -> "JobWhen":
        """Clock times or an interval, each time and day once.

        Raises:
            ValueError: If both are set, days stand without times, something is there twice, or times are too close.
        """
        self._between()
        if self.every_minutes is not None and (self.times or (self.days and self.first is None)):
            msg = "Choose clock times or every so many minutes, not both"
            raise ValueError(msg)
        if self.days and not self.times and self.first is None:
            msg = "Choose at least one time for these days"
            raise ValueError(msg)
        if len(set(self.times)) != len(self.times) or len(set(self.days)) != len(self.days):
            msg = "Name each time and each day once"
            raise ValueError(msg)
        minutes = sorted(int(clock[:2]) * 60 + int(clock[3:]) for clock in self.times)
        following = [*minutes[1:], *(first + 24 * 60 for first in minutes[:1])]
        if any(after - one < MINUTES_APART for one, after in zip(minutes, following, strict=True)):
            msg = f"Leave at least {MINUTES_APART} minutes between two times"
            raise ValueError(msg)
        return self

    def _between(self) -> None:
        """The first and the last time of the day belong together, and to an interval that meets the clock.

        Raises:
            ValueError: If one is missing, they are the same, or the interval is none of 5, 10, 15 and so on.
        """
        if self.first is None and self.last is None:
            return
        if self.first is None or self.last is None or self.every_minutes is None:
            msg = "From when to when goes with every so many minutes, and needs both times"
            raise ValueError(msg)
        if self.first == self.last:
            msg = "Choose two different times; without them it runs day and night"
            raise ValueError(msg)
        if self.every_minutes % MINUTES_APART:
            msg = f"Between two times of the day choose every 5, 10, 15 minutes and so on, not {self.every_minutes}"
            raise ValueError(msg)


class HeinzelJob(_Fixed):
    """What a Heinzel does for its person: a prompt in plain words, and a time."""

    job_id: RequestId = Field(description="Stays the same when the job changes.")
    title: Annotated[str, OneLine] = Field(min_length=1, max_length=80, description="A short name for the job.")
    task: str = Field(min_length=1, max_length=MAX_TASK, description="What to do, in plain words.")
    when: JobWhen = Field(default_factory=JobWhen, description="When it runs.")
    tell: Tell = Field(
        default="needs-you", description="When it sends a notification; the report is in the chat every time."
    )
    today: bool = Field(default=False, description="Whether its latest report stands on Today.")


class MayRead(_Fixed):
    """Read one kind of the person's data (ADR 0193)."""

    kind: Literal["read"] = Field(default="read", description="This entry reads a kind of data.")
    data: DataWord = Field(description="The kind of data.")


class MayFolder(_Fixed):
    """Work in one folder by itself, with the person's rights: files, any command, the network."""

    kind: Literal["folder"] = Field(default="folder", description="This entry works in a folder.")
    folder: Folder = Field(
        description="The folder, as a full path; `~/` is your home folder, and hz keeps the real path it leads to."
    )


May = Annotated[MayFolder | MayRead, Field(discriminator="kind")]


class Access(_Fixed):
    """All a Heinzel may use, in every one of its jobs: what the person's yes is bound to."""

    may: list[May] = Field(default_factory=list[May], max_length=8, description="Each thing it may use.")

    @model_validator(mode="after")
    def one_kind(self) -> "Access":
        """Data or one folder, each once: what it read of the person's data must not reach a command.

        Raises:
            ValueError: If both are there, or something is there twice.
        """
        kinds = [may.kind for may in self.may]
        if len(set(kinds)) > 1:
            msg = "A Heinzel either reads your data or works in a folder; make two Heinzels of it"
            raise ValueError(msg)
        if kinds.count("folder") > 1 or len({may.model_dump_json() for may in self.may}) != len(self.may):
            msg = "Name one folder, or each kind of data once"
            raise ValueError(msg)
        return self


class NewHeinzel(_Fixed):
    """Another Heinzel that is suggested: who it is, its jobs and what it may use, for one yes."""

    name: Annotated[str, OneLine] = Field(min_length=1, max_length=100, description="Its name.")
    role: str = Field(min_length=1, max_length=MAX_ROLE, description="What it is there for, in plain words.")
    appearance: HeinzelAppearance = Field(description="The look it will have; hz picks what nobody chose.")
    jobs: list[HeinzelJob] = Field(
        min_length=1, max_length=5, description="Its jobs; each runs once as soon as the person says yes."
    )
    access: Access = Field(default_factory=Access, description="What it may use; often nothing.")


class HeinzelRole(_Fixed):
    """What a Heinzel is there for: the words it works by, in its chat and in each of its runs."""

    words: str = Field(min_length=1, max_length=MAX_ROLE, description="In plain words.")


NewState = Literal["pause", "resume", "retire"]


class OtherHeinzel(BaseModel):
    """A change of another Heinzel that its person said to this one."""

    session_id: SessionId = Field(description="The Heinzel that would change.")
    name: str = Field(description="Its name.")
    job: HeinzelJob | None = Field(
        default=None, description="Its job as it would be after a yes; null when only its state changes."
    )
    job_id: RequestId | None = Field(default=None, description="The one job it is about; null for all of them.")
    several: bool = Field(default=False, description="Whether it has other jobs too, so the card says which one it is.")
    state: NewState | None = Field(
        default=None, description="Whether it pauses, goes on or is retired; null when that stays as it is."
    )

    @model_validator(mode="after")
    def something(self) -> "OtherHeinzel":
        """It changes something, and a retired Heinzel gets no new words.

        Raises:
            ValueError: If it changes nothing, or a job of a Heinzel that would be retired.
        """
        if self.job is None and self.state is None:
            msg = "Say what would be different"
            raise ValueError(msg)
        if (self.state == "retire" and (self.job, self.job_id) != (None, None)) or (
            self.job is not None and self.job.job_id != self.job_id
        ):
            msg = "It is about one job, or the whole Heinzel is retired"
            raise ValueError(msg)
        return self


class HeinzelAsk(BaseModel):
    """One question to the person: a stored text and one press."""

    ask_id: RequestId = Field(description="This question.")
    session_id: SessionId = Field(description="The Heinzel that asks, or that the person changes.")
    by: Literal["heinzel", "person"] = Field(description="Who wrote it.")
    why: str = Field(default="", max_length=600, description="The reason, in the Heinzel's own words.")
    access: Access | None = Field(
        default=None, description="All this Heinzel may use after a yes, not only what is new."
    )
    heinzel: NewHeinzel | None = Field(default=None, description="Another Heinzel.")
    job: HeinzelJob | None = Field(
        default=None,
        description="One of its own jobs as it would be after a yes. A Heinzel asks for that once it has read private "
        "data; before, it changes the words and times of its job at once.",
    )
    was: HeinzelJob | None = Field(default=None, description="That job as it stands today, to show what is new.")
    role: HeinzelRole | None = Field(
        default=None,
        description="What it would be there for after a yes. It asks for that, as for a job, once it has heard words "
        "somebody else may have written.",
    )
    was_role: str = Field(default="", description="What it is there for today, to show what is new.")
    other: OtherHeinzel | None = Field(
        default=None,
        description="A change of another Heinzel: said in its own chat it counts at once, said here it takes a yes. "
        "`was` is that job as it stands today.",
    )
    look: HeinzelAppearance | None = Field(default=None, description="How that other Heinzel looks.")
    touches: list[HeinzelJob] = Field(
        default_factory=list[HeinzelJob], description="The jobs of the other Heinzel it is about, as they stand today."
    )
    after_reading: bool = Field(
        default=False,
        description="Whether the Heinzel had read or heard private data or something from outside when it wrote this: "
        "a mail, a page or a tool's answer may hold a stranger's words, so say that beside the question. `why` is "
        "empty then.",
    )
    digest: str = Field(pattern=r"^[a-f0-9]{64}$", description="What the press must name.")
    asked_at: AwareDatetime = Field(description="When it was asked.")
    state: Literal["open", "yes", "no"] = Field(default="open", description="How it stands.")
    has: Access = Field(default_factory=Access, description="What it may use today, to show what is new.")
    problem: str | None = Field(
        default=None,
        description="Why a yes would not do it now, such as the chosen AI, or another Heinzel that is retired by now; "
        "null when it would.",
    )

    @model_validator(mode="after")
    def one_thing(self) -> "HeinzelAsk":
        """Exactly one of the things a question can be about.

        Raises:
            ValueError: If it asks for nothing or for more than one thing.
        """
        if [self.access, self.heinzel, self.job, self.role, self.other].count(None) != 4:  # noqa: PLR2004 - all but one
            msg = "A question asks for one thing"
            raise ValueError(msg)
        return self


class JobRun(BaseModel):
    """One run of a job."""

    run_id: str = Field(description="This run.")
    job_id: RequestId = Field(description="The job.")
    meant_for: AwareDatetime | None = Field(
        default=None, description="The time it was due; null for the first one after a yes and for Try it now."
    )
    started_at: AwareDatetime = Field(description="When it began.")
    seconds: float | None = Field(default=None, description="How long it took; null while it runs.")
    outcome: Literal["running", "done", "partly", "failed", "skipped"] = Field(
        description="How it ended; `partly` has a report, but it did not look at everything it was asked to."
    )
    reason: str = Field(
        default="", max_length=600, description="Why it failed, was skipped or is done only partly, in plain words."
    )
    report: str = Field(default="", description="The Heinzel's report, in its own words.")
    unread: list[str] = Field(
        default_factory=list[str],
        description="What this run could not read or did not look at: plain lines in hz's own words, to show before "
        "the report and never as Markdown.",
    )
    read: list[DataWord] = Field(default_factory=list[DataWord], description="The kinds of your data it read.")


class JobView(BaseModel):
    """A job as it stands."""

    job: HeinzelJob = Field(description="The job.")
    saved: int = Field(default=0, description="Which writing of it this is; save-job takes it as `saw`.")
    state: Literal["on", "paused"] = Field(description="Whether its times count.")
    next_run: AwareDatetime | None = Field(default=None, description="When it runs next.")
    last_run: JobRun | None = Field(default=None, description="The latest run.")


class HeinzelJobs(BaseModel):
    """What a Heinzel is there for, its jobs, what it may use and what it asks."""

    session_id: SessionId = Field(description="The Heinzel.")
    role: str = Field(default="", description="What it is there for, in plain words.")
    jobs: list[JobView] = Field(default_factory=list[JobView], description="Its jobs, oldest first.")
    access: Access = Field(description="What it may use, as the person approved it.")
    asks: list[HeinzelAsk] = Field(default_factory=list[HeinzelAsk], description="Its open questions, oldest first.")
    problem: str | None = Field(
        default=None, description="Why this Heinzel can't work now, such as the chosen AI; its jobs wait until then."
    )
    zone: str = Field(description="The time zone of the workspace, whose clock the times mean, e.g. Europe/Berlin.")
    home: str = Field(description="Your home folder in this workspace; a folder may start with `~/` for it.")
    service: bool = Field(description="Whether the background service runs; without it no job starts by itself.")
    readable: list[DataWord] = Field(
        description="The kinds of data a Heinzel can read here now; asking for another one is refused."
    )
    sources: list[JobSource] = Field(
        default_factory=list[JobSource], description="Where each of these kinds comes from, and what is missing for it."
    )


class ChangedHeinzel(BaseModel):
    """Another Heinzel that a yes has changed."""

    session_id: SessionId = Field(description="The one that changed.")
    name: str = Field(description="Its name.")
    changes: list[str] = Field(
        default_factory=list[str], description="What changed about it, as `changes` names it, each with an Undo."
    )
    retired: bool = Field(default=False, description="Whether it is retired now; `restore` brings it back.")


class Answered(HeinzelJobs):
    """How the Heinzel stands after an answer, and which one was made or changed by it."""

    created: SessionId | None = Field(default=None, description="The Heinzel a yes has made; null otherwise.")
    changed: ChangedHeinzel | None = Field(default=None, description="The other Heinzel a yes has changed, or null.")


class JobReport(BaseModel):
    """The latest report of one job."""

    session_id: SessionId = Field(description="The Heinzel that wrote it.")
    name: str = Field(description="Its name.")
    appearance: HeinzelAppearance = Field(description="Its look.")
    job_id: RequestId = Field(description="The job.")
    title: str = Field(description="The job's name.")
    report: str = Field(default="", description="The latest report; empty before the first one is done.")
    unread: list[str] = Field(
        default_factory=list[str], description="What that run could not read or did not look at, in hz's own words."
    )
    running: bool = Field(default=False, description="Whether its Heinzel is writing a report now.")
    made_at: AwareDatetime | None = Field(default=None, description="When that report was done.")
    problem: str = Field(default="", description="Why a newer run did not get done; empty when none failed since.")
    failed_at: AwareDatetime | None = Field(default=None, description="When that newer run was meant for, or began.")
    next_run: AwareDatetime | None = Field(default=None, description="When the job runs next.")


class JobReports(BaseModel):
    """What stands on Today, the newest report first."""

    reports: list[JobReport] = Field(default_factory=list[JobReport], description="One for each job.")
    service: bool = Field(default=True, description="Whether the background service runs, so that the next one comes.")
