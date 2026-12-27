"""How a widget of a Heinzel looks on its person's devices, as it is kept: a template, no finished tree (ADR 0249).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import math
from typing import Annotated, Final, Literal, Self

from pydantic import ConfigDict, Field, JsonValue, model_validator

from heinzel.spec._model import BaseModel

VERSION: Final = 1
MAX_DESIGN: Final = 40_000
"""So many characters a design has at most, all its sizes together."""

Face = Literal["small", "medium", "large", "extraLarge", "circular", "rectangular", "inline"]
FACES: Final[tuple[Face, ...]] = ("small", "medium", "large", "extraLarge", "circular", "rectangular", "inline")
LOCK: Final[frozenset[Face]] = frozenset({"circular", "rectangular", "inline"})
"""The sizes of the Lock Screen: one tap target, no colours, no buttons."""

Cell = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")]
Tone = Literal["good", "warn", "bad", "accent", "quiet", "ink"]
Way = Literal["below", "above", "equals"]


class _Kept(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Memory(_Kept):
    """One number of a card that its buttons change, or the rows that are ticked off."""

    start: float = Field(default=0, allow_inf_nan=False, ge=-1e9, le=1e9, description="Where it begins.")
    low: float = Field(default=0, allow_inf_nan=False, ge=-1e9, le=1e9, description="The least it can be.")
    high: float = Field(default=1_000_000, allow_inf_nan=False, ge=-1e9, le=1e9, description="The most it can be.")
    goal: float | None = Field(
        default=None, allow_inf_nan=False, gt=0, le=1e9, description="What it is to reach; none: no goal."
    )
    step: float = Field(default=1, allow_inf_nan=False, gt=0, le=1e6, description="What one press adds.")
    anew: Literal["never", "day", "week"] = Field(default="never", description="When it begins again at `start`.")
    label: str = Field(default="", max_length=40, description="What it counts, for the face hz makes itself.")

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if not self.low <= self.start <= self.high or self.low >= self.high:
            msg = "memory needs low <= start <= high"
            raise ValueError(msg)
        return self


class Paint(_Kept):
    """Another colour for a value while its number stands so; in hz's own faces and in a design alike."""

    value: str = Field(min_length=1, max_length=120, description="Which value of the card gets the colour.")
    below: float | None = Field(default=None, allow_inf_nan=False, description="While it is below this.")
    above: float | None = Field(default=None, allow_inf_nan=False, description="While it is above this.")
    equals: float | None = Field(default=None, allow_inf_nan=False, description="While it is exactly this.")
    color: Tone = Field(description="The colour it has then.")

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if sum(each is not None for each in (self.below, self.above, self.equals)) != 1:
            msg = "paint has one of below, above and equals"
            raise ValueError(msg)
        return self

    def holds(self, number: float) -> bool:
        """Whether the value has this colour now."""
        if self.below is not None:
            return number < self.below
        return number > self.above if self.above is not None else number == self.equals


class Native(_Kept):
    """The look of one card on the devices. Without a design hz makes all faces itself."""

    faces: dict[Face, JsonValue] = Field(default_factory=dict[Face, JsonValue], description="A template for each size.")
    memory: dict[Cell, Memory] = Field(
        default_factory=dict[str, Memory], max_length=8, description="What its buttons change, by name."
    )
    paint: list[Paint] = Field(
        default_factory=list[Paint], max_length=8, description="Colours that depend on a number."
    )
    goals: dict[Cell, float] = Field(
        default_factory=dict[str, float], max_length=8, description="A ring that fills up to this, for a value by name."
    )
    zero: dict[Cell, str] = Field(
        default_factory=dict[str, str],
        max_length=8,
        description="What stands there instead of a 0, for a value by name.",
    )
    labels: dict[Cell, str] = Field(
        default_factory=dict[str, str],
        max_length=40,
        description="What a value is called, where its name can't say it.",
    )
    ticks: bool = Field(default=False, description="Whether each row of its list can be ticked off there.")
    german: bool = Field(default=False, description="Whether hz's own words in it are German.")
    clean: bool = Field(default=False, description="Whether nothing private had been read when its words were written.")
    typed: list[str] = Field(
        default_factory=list[str], max_length=8, description="The addresses in it that the person typed themselves."
    )

    @model_validator(mode="after")
    def _short(self) -> Self:
        if any(not math.isfinite(each) or not 0 < each <= 1e9 for each in self.goals.values()):  # noqa: PLR2004
            msg = "A goal is a number above 0"
            raise ValueError(msg)
        if len(json.dumps(self.faces, ensure_ascii=False)) > MAX_DESIGN:
            msg = f"The design is longer than {MAX_DESIGN} characters"
            raise ValueError(msg)
        return self


__all__ = ["FACES", "LOCK", "MAX_DESIGN", "VERSION", "Face", "Memory", "Native", "Paint", "Tone", "Way"]
