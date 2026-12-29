"""What the tools of `_job_tools` take, each as one class of arguments (ADR 0194); moved out of it as it was.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_sides",
]

from datetime import datetime
from typing import Annotated, Final, Literal, get_args

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import MAX_WHY
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_models import ClockTime, JobWhen, Tell, Weekday
from heinzel.modules.heinzel._job_notice import MAX_NOTICE
from heinzel.modules.heinzel._job_times import changed
from heinzel.modules.heinzel._job_uses import Uses
from heinzel.modules.heinzel._one_day import ONE_DAY, SaidDay
from heinzel.modules.heinzel._other_models import MAX_ROLE, NewState
from heinzel.modules.heinzel._own_months import MonthDay
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._rule_sides import on_trigger
from heinzel.modules.heinzel._rule_tool_words import SAME_RULE
from heinzel.modules.heinzel._session_models import RequestId
from heinzel.spec._model import BaseModel

TIMES: Final[dict[str, JsonValue]] = {
    "every_minutes": {
        "type": "integer",
        "minimum": 5,
        "maximum": 1440,
        "description": "60: every full hour, day and night; “every two hours” is 120. Leave out no hours yourself.",
    },
    "from": {
        "type": "string",
        "description": "With every_minutes, only if they said so: the first time of the day. “From 8 to 22” is 08:00 "
        "and 22:00, “never at night” 07:00 and 22:00. Leave both out for day and night.",
    },
    "to": {"type": "string", "description": "With from: the last time of the day."},
    "at": {"type": "array", "items": {"type": "string"}, "description": "Instead: clock times, like 07:00."},
    "days": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(Weekday))},
        "description": "With at, or with from and to; leave it out for every day.",
    },
    "of_month": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Instead of days: days of each month, like 1, 15, last (its last day), first mon, last fri, "
        "first workday. 31 is also the last day of a shorter month. The task never checks the calendar for that.",
    },
    "not_after": {
        "type": "string",
        "description": "Only if they said until when a run is of use that was missed, as when the computer slept: "
        "that clock time. Later it is left out. Without it a missed run is made up for whenever it can be.",
    },
    "rule": SAME_RULE,
}
NEW_TIMES: Final[dict[str, JsonValue]] = {
    **TIMES,
    "from": {
        "type": "string",
        "description": "The first time of the day, with every_minutes: “never at night” is 07:00 and 22:00. Left out, "
        "the hours stay as they are; “day and night” again is 00:00 and 00:00.",
    },
    "days": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(Weekday))},
        "description": "Left out, the days stay as they are; “every day” again is an empty list.",
    },
    "of_month": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Instead of days: days of each month, like 1, last, last fri or first workday, all of them "
        "anew. Left out, they stay; for every day again, an empty list.",
    },
    "not_after": {
        "type": "string",
        "description": "Until when a missed run is still of use, as a clock time; later it is left out. Empty: a "
        "missed run is made up for whenever it can be.",
    },
    "one_day": ONE_DAY,
}
"""The same for a change, where what is left out stays: so taking hours or days away has words of its own."""


class Described(BaseModel):
    """One tool as the model sees it."""

    name: str
    description: str
    takes: dict[str, JsonValue] = Field(validation_alias="schema")


class Words(BaseModel):
    """What the arguments of every tool have in common."""

    model_config = ConfigDict(extra="forbid")


class Times(Words):
    every_minutes: int | None = None
    first: ClockTime | None = Field(default=None, alias="from")
    last: Annotated[ClockTime | None, BeforeValidator(lambda said: "00:00" if said == "24:00" else said)] = Field(
        default=None, alias="to"
    )
    at: list[ClockTime] = Field(default_factory=list[ClockTime])
    days: list[Weekday] = Field(default_factory=list[Weekday])
    of_month: list[MonthDay] | None = None
    not_after: ClockTime | Literal[""] | None = None
    one_day: list[SaidDay] = Field(default_factory=list[SaidDay])
    rule: dict[str, JsonValue] | None = None

    def when(self, before: JobWhen | None = None) -> JobWhen:
        """The times or the rule it names; what it leaves out stays as it was `before`.

        Raises:
            HeinzelError: If it names both.
        """
        named = self.model_dump(by_alias=True, include={*Times.model_fields} & self.model_fields_set)
        if (rule := named.pop("rule", None)) is not None:
            if times := sorted(named):
                msg = f"A job runs on a schedule or on a trigger, never both: leave out {', '.join(times)}, or rule"
                raise HeinzelError(msg)
            return on_trigger(JobWhen, before, Rule.model_validate(rule))
        return changed(before or JobWhen(), named)


class Fixed(Words):
    """What a wish says of what stands fixed for the runs of a job (`_job_setup`)."""

    fixed: list[str] | None = None
    ask_first: str | None = None


class Change(Times, Fixed):
    job_id: RequestId | None = None
    title: str | None = None
    task: str | None = None
    tell: Tell | None = None
    today: bool | None = None
    with_sound: bool | None = None
    paused: bool | None = None
    until: datetime | None = None
    thinking: Thinking | Literal["auto"] | None = None
    skill: str | None = None
    why: str = Field(default="", max_length=MAX_WHY)


class OtherChange(Times, Fixed):
    name: str
    job: str = ""
    title: str | None = None
    task: str | None = None
    tell: Tell | None = None
    today: bool | None = None
    with_sound: bool | None = None
    thinking: Thinking | Literal["auto"] | None = None
    skill: str | None = None
    state: NewState | None = None
    until: datetime | None = None


class Role(Words):
    role: Annotated[str, Field(min_length=1, max_length=MAX_ROLE)]
    why: str = Field(default="", max_length=MAX_WHY)


class AskAccess(Uses):
    why: str = Field(default="", max_length=600)


class Propose(Times, Uses, Fixed):
    name: str
    role: str
    title: str
    task: str
    tell: Tell = "needs-you"
    thinking: Thinking | None = None
    skill: str | None = None
    today: bool = False
    with_sound: bool = False
    look: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    why: str = Field(default="", max_length=600)


class Notice(Words):
    text: Annotated[str, Field(min_length=1, max_length=MAX_NOTICE)]
