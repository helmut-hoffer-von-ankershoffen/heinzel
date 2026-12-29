"""What the tools of `_job_tools` take, each as one class of arguments (ADR 0194); moved out of it as it was.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_sides",
]

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import MAX_WHY
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_models import ClockTime, JobWhen, Tell, Weekday
from heinzel.modules.heinzel._job_notice import MAX_NOTICE
from heinzel.modules.heinzel._job_times import changed
from heinzel.modules.heinzel._job_uses import Uses
from heinzel.modules.heinzel._one_day import SaidDay
from heinzel.modules.heinzel._other_models import MAX_ROLE, NewState
from heinzel.modules.heinzel._rule_models import Rule
from heinzel.modules.heinzel._rule_sides import on_trigger
from heinzel.modules.heinzel._session_models import RequestId
from heinzel.spec._model import BaseModel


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


class Change(Times):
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


class OtherChange(Times):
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


class Propose(Times, Uses):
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
