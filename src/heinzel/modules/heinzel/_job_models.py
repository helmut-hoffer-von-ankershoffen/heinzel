"""What a Heinzel's job is, what it may use, and what is asked of the person (ADR 0194). Records only, no effects."""

from datetime import date
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, StringConstraints, field_validator, model_validator

from heinzel.modules.heinzel._card_models import CardDone
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit, Thinking
from heinzel.modules.heinzel._job_looked_models import LookedAt
from heinzel.modules.heinzel._job_model import JobModel, JobRunsOn
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_setup import JobSetup
from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._model_names import RanOn, TalkAsk
from heinzel.modules.heinzel._news_models import HeinzelNews
from heinzel.modules.heinzel._other_models import MAX_ROLE, ChangedHeinzel, HeinzelRole, OtherHeinzel
from heinzel.modules.heinzel._outside_agent_models import HearsAsk
from heinzel.modules.heinzel._own_ask_models import WakeAsk
from heinzel.modules.heinzel._own_months import MonthDay
from heinzel.modules.heinzel._profile_models import ProfileAsk
from heinzel.modules.heinzel._rule_models import Aside, Rule
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId, SessionId
from heinzel.modules.heinzel._skill_models import SkillAsk, SkillWord
from heinzel.spec._model import BaseModel

MAX_TASK = 6000

BESIDE_A_RULE = frozenset({"rule", "aside", "count", "until"})
"""What may stand beside a rule: how often, and until when it counts. All else of a task's when are its times."""
MINUTES_APART = 5
"""How often a job runs at most, by an interval or by clock times."""

OneLine = StringConstraints(pattern=r"^[^\x00-\x1f\x7f\x85\u2028\u2029]*$")
"""A name or a title is one line: a second one could look like words of hz on a card or in a notice."""
ClockTime = Annotated[str, StringConstraints(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Tell = Literal["needs-you", "every-time", "never"]
DataWord = Literal["work-items", "mail", "calendar", "documents", "messages"]
MailSign = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{12}$")]
"""hz's own short name for a mail; no word of a stranger fits into it."""
Folder = Annotated[str, StringConstraints(min_length=2, max_length=1000, pattern=r"^(?:/|~/)[^\x00-\x1f\x7f]*$")]
"""A folder as a full path; `~/` is the home folder, and hz keeps the real path it leads to."""


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OneDay(_Fixed):
    """A day on which a job comes at other times than usual."""

    day: date = Field(description="The day.")
    at: list[ClockTime] = Field(max_length=24, description="Its times on that day alone; empty: it does not come.")

    @field_validator("at")
    @classmethod
    def not_too_close(cls, clocks: list[ClockTime]) -> list[ClockTime]:
        """The times of one day have the same room between them as all others.

        Raises:
            ValueError: If they are too close, or one is there twice.
        """
        minutes = sorted(int(clock[:2]) * 60 + int(clock[3:]) for clock in clocks)
        if any(after - one < MINUTES_APART for one, after in pairwise(minutes)):
            msg = f"Leave at least {MINUTES_APART} minutes between two times"
            raise ValueError(msg)
        return clocks


class JobWhen(_Fixed):
    """When a job runs: at times in the workspace's own time, or on a trigger; nothing set means only when asked."""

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
    but: list[OneDay] | None = Field(
        default=None, max_length=31, description="Single days with other times; every other day stays as it is."
    )
    of_month: list[MonthDay] | None = Field(
        default=None,
        max_length=31,
        description="Instead of weekdays, only on these days of each month: `1`, `last`, `last fri`, `first workday`. "
        "A month without a 31st has its last day for it.",
    )
    not_after: ClockTime | None = Field(
        default=None,
        description="The latest start of a run that was missed or had to wait: the first such time after its own, one "
        "exactly then counts. Later it is left out, and hz says so. Null: it is made up for whenever it can be.",
    )
    rule: Rule | None = Field(
        default=None,
        description="Instead of all times: it runs when this becomes so (ADR 0264).",
        exclude_if=lambda value: value is None,  # an older hz still reads every task that has none
    )
    aside: Aside | None = Field(
        default=None,
        description="Its other side, the times or the rule it had before; nothing runs by it.",
        exclude_if=lambda value: value is None,  # as with `rule`
    )

    @property
    def schedule(self) -> dict[str, JsonValue]:
        """The fields that say times, as far as they say something."""
        said = self.model_dump(mode="json", exclude={*BESIDE_A_RULE})
        return {name: value for name, value in said.items() if value not in (None, [])}

    @model_validator(mode="after")
    def one_side(self) -> "JobWhen":
        """A task runs on a schedule or on a trigger, never on both.

        Raises:
            ValueError: If a time stands beside a rule.
        """
        if self.rule is not None and (times := sorted(self.schedule)):
            msg = (
                f"A task runs on a schedule or on a trigger, not on both: {', '.join(times)} can't stand beside a rule"
            )
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def one_way(self) -> "JobWhen":
        """Clock times or an interval, each time and day once.

        Raises:
            ValueError: If both are set, days stand without times, something is there twice, or times are too close.
        """
        self._between()
        self._in_a_month()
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

    def _in_a_month(self) -> None:
        """Days of the month and a latest start go with times, and leave a run some minutes to begin.

        Raises:
            ValueError: If they stand alone or beside weekdays, or the latest start is a time of the job itself.
        """
        if self.of_month and self.days:
            msg = "Choose weekdays or days of the month: of_month stands instead of days"
            raise ValueError(msg)
        if self.not_after is None:
            return
        if not self.times and self.first is None:
            msg = "A latest start goes with clock times, or with the first and the last time of the day"
            raise ValueError(msg)
        latest = int(self.not_after[:2]) * 60 + int(self.not_after[3:])
        if any((latest - int(at[:2]) * 60 - int(at[3:])) % (24 * 60) < MINUTES_APART for at in self.times):
            msg = f"Leave at least {MINUTES_APART} minutes between a time and the latest start after it"
            raise ValueError(msg)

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
    with_sound: bool = Field(
        default=False, description="Whether its notifications come with a sound, as the person asked for it."
    )
    thinking: Thinking | None = Field(
        default=None,
        description="How hard it thinks in each run, as the person said it; null: hz chooses by what the job needs.",
    )
    skill: SkillWord | None = Field(
        default=None, description="The skill whose steps each run goes by (ADR 0237); null for none."
    )
    runs_on: JobModel | None = Field(
        default=None,
        description="The model and effort somebody chose for this job; then `thinking` is null. Null: by `thinking`.",
    )
    setup: JobSetup | None = Field(
        default=None,
        description="What hz sets for the commands of each run and asks before it; null for nothing. A Heinzel can "
        "propose it, and only your yes on a card makes it count.",
    )


OtherHeinzel.model_rebuild(_types_namespace={"HeinzelJob": HeinzelJob})  # its file can't import this one


class MayRead(_Fixed):
    """Read one kind of the person's data (ADR 0193)."""

    kind: Literal["read"] = Field(default="read", description="This entry reads a kind of data.")
    data: DataWord = Field(description="The kind of data.")
    answers: bool = Field(
        default=False,
        description="For mail: whether it also writes answers. None is sent by itself: each waits, with its whole "
        "text, for your press.",
    )

    @model_validator(mode="after")
    def only_to_mail(self) -> "MayRead":
        """There is nobody to answer in a calendar.

        Raises:
            ValueError: If it answers something else than mail.
        """
        if self.answers and self.data != "mail":
            msg = "A Heinzel writes answers to mail only"
            raise ValueError(msg)
        return self


class MayFolder(_Fixed):
    """Work in one folder by itself, with the person's rights: files, any command, the network."""

    kind: Literal["folder"] = Field(default="folder", description="This entry works in a folder.")
    folder: Folder = Field(
        description="The folder, as a full path; `~/` is your home folder, and hz keeps the real path it leads to."
    )
    rehearsal: bool = Field(
        default=False,
        description="Whether each run only rehearses: it works in a fresh copy of the folder, without any network and "
        "without a sign-in, so the folder stays as it is and no command sends anything from this Mac.",
    )


May = Annotated[MayFolder | MayRead | MayTools, Field(discriminator="kind")]


class Access(_Fixed):
    """All a Heinzel may use, in every one of its jobs: what the person's yes is bound to."""

    may: list[May] = Field(default_factory=list[May], max_length=8, description="Each thing it may use.")

    @model_validator(mode="after")
    def one_kind(self) -> "Access":
        """One folder, or data and places, each once: what it read or heard elsewhere must not reach a command.

        Raises:
            ValueError: If a folder stands beside anything else, or something is there twice.
        """
        kinds = [may.kind for may in self.may]
        if "folder" in kinds and len(set(kinds)) > 1:
            msg = "A Heinzel either reads your data and looks elsewhere, or works in a folder; make two Heinzels of it"
            raise ValueError(msg)
        named = {may.place if isinstance(may, MayTools) else getattr(may, "data", "folder") for may in self.may}
        if len(named) != len(self.may):
            msg = "Name one folder, or each kind of data and each place once"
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


Heard = Literal[
    "work-items",
    "mail",
    "calendar",
    "documents",
    "messages",
    "files",
    "web",
    "heinzel",
    "server",
    "plugin",
    "elsewhere",
]
"""Where words came from that a Heinzel read before it asked something: a word of hz's own, never a name."""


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
    day: DayAsk | None = Field(default=None, description="What its jobs may use in a day (ADR 0203).")
    talk: TalkAsk | None = Field(
        default=None,
        description="Another model or more effort for the talk with it (ADR 0227).",
    )
    wake: WakeAsk | None = Field(
        default=None, description="A time at which it wants to wake itself, new or changed (ADR 0206)."
    )
    hears: HearsAsk | None = Field(
        default=None, description="Whether an outside agent may hear what the Heinzel read of your data (ADR 0247)."
    )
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
    skill: SkillAsk | None = Field(
        default=None,
        description="A skill it would write, change or retire (ADR 0237); the folder has nothing of it yet.",
    )
    profile: ProfileAsk | None = Field(
        default=None,
        description="Your profile as it would be, for every Heinzel (ADR 0218); nothing of it is written yet.",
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
    heard: list[Heard] | None = Field(
        default=None,
        description="With `after_reading`: where the words came from that were read before this was written. Null when "
        "hz can't name it all; empty when a yes sets only values from hz's own lists, such as a hat's colour.",
    )
    wanted_by: str | None = Field(
        default=None, description="The outside agent whose task this came from (ADR 0247); null when there is none."
    )
    servers: dict[str, list[str]] | None = Field(
        default=None,
        description="With a folder: the servers its git settings name now, by the way in, `https` or `ssh`. git may "
        "sign in there after a yes and nowhere else, and `digest` covers them. Null where it signs in nowhere, as in "
        "a rehearsal.",
    )
    digest: str = Field(pattern=r"^[a-f0-9]{64}$", description="What the press must name.")
    asked_at: AwareDatetime = Field(description="When it was asked.")
    state: Literal["open", "yes", "no"] = Field(default="open", description="How it stands.")
    guessed: list[str] = Field(
        default_factory=list[str],
        description="What nobody said of when and how it reaches the person, by the names of the tool that made the "
        "card, such as `at` or `tell`: the Heinzel says so, or hz found it. Only for showing.",
    )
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
        one_of = [
            *(self.access, self.heinzel, self.job, self.day, self.talk, self.role, self.other, self.wake),
            *(self.skill, self.hears, self.profile),
        ]
        if one_of.count(None) != len(one_of) - 1:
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
    left: list[MailSign] = Field(
        default_factory=list[MailSign],
        max_length=50,
        description="The mails that still want an answer, by hz's signs for them; the next run hears of them.",
    )
    looked_at: list[LookedAt] | None = Field(
        default=None,
        description="What it was handed of your data, in its order; null when that is not known, and in lists of runs.",
    )
    looked_at_more: int = Field(default=0, ge=0, description="How many more things than `looked_at` names.")
    cost_usd: float | None = Field(
        default=None,
        description="What it cost in US dollars, on a plan what it is worth at list prices; null when not known.",
    )
    limit: str | None = Field(
        default=None, description="The setting whose limit in dollars ended it, e.g. `heinzel.message_max_usd`."
    )
    ran_on: RanOn | None = Field(
        default=None, description="The model and effort it really ran on; null when none answered, or it was not kept."
    )


class JobView(BaseModel):
    """A job as it stands."""

    job: HeinzelJob = Field(description="The job.")
    saved: int = Field(default=0, description="Which writing of it this is; save-job takes it as `saw`.")
    state: Literal["on", "paused"] = Field(description="Whether its times count.")
    paused_until: AwareDatetime | None = Field(
        default=None, description="While paused: when its times count again by themselves; null when nobody said."
    )
    runs_on: JobRunsOn | None = Field(
        default=None, description="The model, its version and the effort of its next run, by name (ADR 0256)."
    )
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
    limit: DayLimit = Field(description="What its jobs may use in a day, and what they used today.")
    service: bool = Field(description="Whether the background service runs; without it no job starts by itself.")
    readable: list[DataWord] = Field(
        description="The kinds of data a Heinzel can read here now; asking for another one is refused."
    )
    folders: bool = Field(default=False, description="Whether a Heinzel can be given a folder to work in here now.")
    sources: list[JobSource] = Field(
        default_factory=list[JobSource], description="Where each of these kinds comes from, and what is missing for it."
    )
    done: list[CardDone] = Field(
        default_factory=list[CardDone],
        description="What came of its latest cards and Undo buttons, the oldest first; only you see it.",
    )


class Answered(HeinzelJobs):
    """How the Heinzel stands after an answer, and which one was made or changed by it."""

    created: SessionId | None = Field(default=None, description="The Heinzel a yes has made; null otherwise.")
    changed: ChangedHeinzel | None = Field(default=None, description="The other Heinzel a yes has changed, or null.")
    news: HeinzelNews | None = Field(default=None, description="Every Heinzel this press changed, as it stands now.")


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
