"""Validated display and local interactions on an authorized alert (ADR 0245)."""

from typing import Annotated, Final, Literal, cast

from pydantic import AfterValidator, ConfigDict, Field, StrictBool, field_validator

from heinzel.modules.heinzel._alert_html import MAX_HTML, alert_html
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import without_unseen

MAX_COUNT: Final = 1_000_000
SnoozeMinutes = Literal[5, 10, 15, 30]


class _Label(BaseModel):
    """Short, legible words on a counter or one of its buttons."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str = Field(min_length=1, max_length=36, description="The words shown on the counter or button.")

    @field_validator("label", mode="before")
    @classmethod
    def _visible(cls, value: object) -> object:
        return " ".join(cast("str", without_unseen(value)).split()) if isinstance(value, str) else value


def _distinct(labels: list[str]) -> None:
    if len(set(labels)) != len(labels):
        msg = "Give each control a different name"
        raise ValueError(msg)


class CounterButton(_Label):
    """A local change of a number, never a command, callback or approval."""

    by: int = Field(strict=True, ge=-10000, le=10000, description="The amount to add or the value to set.")
    mode: Literal["add", "set"] = Field(default="add", description="Whether to add to or replace the current value.")


class AlertCounter(_Label):
    """One number the person can change while the alert is up."""

    start: int = Field(
        default=0, strict=True, ge=-MAX_COUNT, le=MAX_COUNT, description="The value when the alert first comes up."
    )
    buttons: list[CounterButton] = Field(
        min_length=1, max_length=4, description="The buttons that change this counter."
    )

    @field_validator("buttons")
    @classmethod
    def _buttons(cls, values: list[CounterButton]) -> list[CounterButton]:
        _distinct([value.label for value in values])
        return values


class AlertCounts(BaseModel):
    """The numbers for one presentation of the alert, including any snoozes."""

    values: list[int] = Field(description="Current values in the order of the counters on the alert.")
    version: int = Field(default=0, description="The current version to send when pressing a counter button.")


class AlertScreenOptions(BaseModel):
    """Plain information and optional controls on an already authorized alert."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detail: str = Field(default="", max_length=160, description="A line of plain text below the alert title.")
    html: Annotated[str, Field(max_length=MAX_HTML), AfterValidator(alert_html)] = Field(
        default="", description="A private report in sanitized HTML."
    )
    show_open: StrictBool = Field(default=True, description="Whether to show the Open button.")
    choose_snooze: StrictBool = Field(default=False, description="Whether the person can choose a snooze duration.")
    counters: list[AlertCounter] = Field(
        default_factory=list[AlertCounter], max_length=4, description="The counters to show, in display order."
    )

    @field_validator("counters")
    @classmethod
    def _counters(cls, values: list[AlertCounter]) -> list[AlertCounter]:
        _distinct([value.label for value in values])
        return values

    @field_validator("detail")
    @classmethod
    def _visible(cls, value: str) -> str:
        return " ".join(cast("str", without_unseen(value)).split())
