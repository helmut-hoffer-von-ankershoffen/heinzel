"""The schedule a Heinzel keeps for itself: when it wakes, and with which words (ADR 0206). Records only, no effects.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._one_day",
]

from datetime import date, datetime, timedelta
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field, model_validator

from heinzel.modules.heinzel._job_model import JobModel, JobRunsOn
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen, OneLine, Tell
from heinzel.modules.heinzel._one_day import apart
from heinzel.modules.heinzel._own_months import MonthDay, is_one_of
from heinzel.modules.heinzel._own_page_models import PAGE_EVERY, OwnPage
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._senses_so import Condition
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel

MAX_OWN: Final = 20
"""How many entries a Heinzel keeps at most."""
LOOKS_EVERY: Final = 5
"""How many minutes apart hz looks whether something is so that a Heinzel waits for."""
TURNS_A_DAY: Final = 4
"""How often one such entry wakes it in a day at most."""
MAX_WHAT: Final = 80
MAX_PROMPT: Final = 2000
ALL_DAY: Final = ("00:00", "23:55")
"""The hours hz puts in where only days are named: nobody chose them."""
A_DAY: Final = 48
"""How often its own schedule wakes a Heinzel in one day at most, all entries together: every half hour."""
ALONE_A_DAY: Final = 6
"""How many of these are for what it set itself while nobody watched, or after it had read words from outside."""

Line = Annotated[str, OneLine]
Where = Literal["phone", "here", "both"]
"""Where its person wants a notification: on the phone, here in hz and on this computer, or both."""


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


class OwnWhen(JobWhen):
    """The times of an entry: those of a job, or one moment, and an end."""

    once: AwareDatetime | None = Field(default=None, description="Instead of all else: this one moment.")
    count: int | None = Field(default=None, ge=1, le=1000, description="So many times, then it is over.")
    until: AwareDatetime | None = Field(default=None, description="Never after this moment; one exactly then counts.")
    it_is: Condition | None = Field(
        default=None, description="Only when this turns so; hz looks at each of the times, without any AI."
    )
    page: OwnPage | None = Field(
        default=None,
        description="Only when this web page turns so; hz looks at each of the times, without any AI.",
        exclude_if=lambda value: value is None,  # an older hz still reads every entry that has none
    )
    starts: date | None = Field(default=None, description="Not before this day.")
    every_weeks: int | None = Field(
        default=None, ge=2, le=8, description="Only every so many weeks, counted from the week of `starts`."
    )
    of_month: list[MonthDay] = Field(  # pyright: ignore[reportIncompatibleVariableOverride] - here it is never null
        default_factory=list[MonthDay],
        max_length=31,
        description="Only on these days of each month: `1`, `last`, `last fri`, `first workday`. A month without a "
        "31st has its last day for it.",
    )
    not_on: list[date] = Field(default_factory=list[date], max_length=30, description="Days it leaves out.")

    def on(self, day: date) -> bool:
        """Whether it comes on this day at all, whatever its weekdays are."""
        if day in apart(self):
            return True  # its times on that day are said for that day alone
        if day in self.not_on or (self.starts is not None and day < self.starts):
            return False
        if self.of_month and not is_one_of(self.of_month, day):
            return False
        if self.every_weeks is None or self.starts is None:
            return True
        return (_monday(day) - _monday(self.starts)).days // 7 % self.every_weeks == 0

    @model_validator(mode="after")
    def has_times(self) -> "OwnWhen":
        """It says when, and one moment stands alone.

        Raises:
            ValueError: If it doesn't.
        """
        if self.rule is not None:
            return self  # `one_side` has seen that no time stands beside it
        again = bool(self.times) or self.every_minutes is not None
        if self.once is None and not again:
            msg = "Say when: every_minutes, at, once or rule"
            raise ValueError(msg)
        if self.it_is is not None and self.every_minutes != LOOKS_EVERY:
            msg = "it_is stands instead of every_minutes, at and once"
            raise ValueError(msg)
        if self.once is not None and (again or self.days or self.count is not None or self.until is not None):
            msg = "once is one moment alone: leave out every_minutes, at, days, times and until"
            raise ValueError(msg)
        too_often = self.every_minutes is not None and self.every_minutes < PAGE_EVERY
        if self.page is not None and (self.once is not None or self.it_is is not None or too_often):
            msg = f"A page goes with every_minutes from {PAGE_EVERY} on, or with at, and with no it_is and no once"
            raise ValueError(msg)
        if self.of_month and (self.days or self.every_weeks is not None):
            msg = "of_month stands instead of days and every_weeks"
            raise ValueError(msg)
        if self.every_weeks is not None and not self.days:
            msg = "With every_weeks say on which days of the week, like tue"
            raise ValueError(msg)
        return self

    @property
    def clock(self) -> JobWhen:
        """The same without its end and its days of the month: the times of a job."""
        return JobWhen.model_validate(self.model_dump(include=set(JobWhen.model_fields) - {"of_month"}))


class OwnPause(BaseModel):
    """That one entry stands still."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    by: Literal["heinzel", "person"] = Field(description="Who paused it; what the person paused, only they start.")
    asked: bool = Field(
        default=False, description="Whether the Heinzel did it in a chat its person watched; then no run ends it."
    )
    why: Line = Field(default="", max_length=MAX_WHAT, description="Why, in a few words.")
    until: AwareDatetime | None = Field(
        default=None, description="When it goes on by itself; null: when somebody says."
    )


class OwnEntry(BaseModel):
    """One time a Heinzel wakes itself, or every time of one kind."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: RequestId = Field(description="Stays the same when the entry changes.")
    what: Line = Field(
        min_length=1,
        max_length=MAX_WHAT,
        description="What it does then, for its person: “looks whether the parcel came”.",
    )
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT, description="The words it wakes with, its own.")
    when: OwnWhen = Field(description="When.")
    tell: Tell = Field(default="needs-you", description="When it sends its person a notification.")
    where: Where | None = Field(
        default=None,
        description="Where that notification comes: on the phone, here, or both; null: hz decides.",
        exclude_if=lambda value: value is None,  # an older hz still reads every entry that does not name one
    )
    with_sound: bool = Field(
        default=False,
        description="Whether that notification comes with a sound, as its person asked for it.",
        exclude_if=lambda value: value is False,  # as with `where`
    )
    skill: str | None = Field(
        default=None, max_length=64, description="The skill whose steps it goes by then; null for none (ADR 0237)."
    )
    ends_when: Line | None = Field(
        default=None,
        max_length=MAX_WHAT,
        description="The end its person named that is no time, in their own words: “until the parcel is there”. Only "
        "then a run may end it.",
    )
    runs_on: JobModel | None = Field(
        default=None,
        description="The model and effort it wakes on, as the Heinzel judged it (ADR 0256); null: hz chooses.",
        exclude_if=lambda value: value is None,
    )
    pause: OwnPause | None = Field(default=None, description="Its pause, if it has one.")
    after_reading: bool = Field(
        default=False,
        description="Whether the Heinzel wrote it after it had read words somebody else may have written.",
    )
    alone: bool = Field(
        default=False, description="Whether it was set while nobody watched, or after such words: few a day then."
    )

    def rests(self, now: datetime) -> bool:
        """Whether it is paused now."""
        return self.pause is not None and (self.pause.until is None or self.pause.until > now)

    def held_by_its_person(self, now: datetime, *, watched: bool) -> bool:
        """Whether only the person ends its pause; what they asked for in a chat, a turn they watch ends, too."""
        return (
            self.rests(now)
            and self.pause is not None
            and (self.pause.by == "person" or (self.pause.asked and not watched))
        )

    @property
    def as_job(self) -> HeinzelJob:
        """What a run needs to know of it, in the words of a job."""
        when = self.when.clock if self.when.once is None else JobWhen()
        title = self.what[:1].upper() + self.what[1:]
        return HeinzelJob(
            job_id=self.entry_id,
            title=title,
            task=self.prompt,
            when=when,
            tell=self.tell,
            with_sound=self.with_sound,
            skill=self.skill,
            runs_on=self.runs_on,
        )


OwnState = Literal["on", "paused", "waits", "missed"]


class OwnTime(BaseModel):
    """One entry as it stands, for its person."""

    entry_id: RequestId = Field(description="This entry.")
    line: str = Field(description="All of it in one line, in plain words: what, when and until when, or its pause.")
    prompt: str = Field(default="", description="The words the Heinzel wakes with; empty for what hz itself set.")
    state: OwnState = Field(
        description="`waits` until tomorrow, for it woke as often today as it may; `missed`: its last time did not "
        "come, and none comes any more."
    )
    runs_on: JobRunsOn | None = Field(
        default=None, description="The model, its version and the effort it wakes on; null for what needs no AI."
    )
    next_at: AwareDatetime | None = Field(default=None, description="When it comes next; null when it does not.")
    done: int = Field(default=0, description="How many times it came since its times were set.")
    by_person: bool = Field(default=False, description="Whether you paused it; then only you start it again.")
    after_reading: bool = Field(
        default=False, description="Whether it was written after reading words somebody else may have written."
    )
    standing: bool = Field(
        default=False,
        description="Whether hz set it for every Heinzel, like dreaming: you can pause it, not remove it.",
    )
    with_sound: bool | None = Field(
        default=None, description="Whether its notification comes with a sound; null when it sends none."
    )
    rule: Rule | None = Field(default=None, description="Its trigger, when it runs on one; null: on a schedule.")
    can_switch: bool = Field(
        default=False, description="Whether its other side is known, so that one press switches it (`task-runs-on`)."
    )


class OwnTimes(BaseModel):
    """When a Heinzel wakes itself."""

    session_id: SessionId = Field(description="The Heinzel.")
    entries: list[OwnTime] = Field(default_factory=list[OwnTime], description="Its entries, the oldest first.")
    today: int = Field(default=0, description="How often its own schedule woke it today.")
    a_day: int = Field(default=A_DAY, description="How often it may in one day.")
    last_run: str = Field(
        default="",
        description="Its latest run of any kind and how it stands; an open chat follows it.",
    )
    works: bool = Field(default=False, description="Whether that run goes on now.")


__all__ = ["ALONE_A_DAY", "A_DAY", "MAX_OWN", "OwnEntry", "OwnPause", "OwnState", "OwnTime", "OwnTimes", "OwnWhen"]
