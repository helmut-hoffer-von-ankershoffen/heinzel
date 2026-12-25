"""What an app or the web asks of the meeting countdown: one action, exactly as it is sent."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from heinzel.services.core._attention_choices import Act

MINUTES: dict[str, tuple[int, ...]] = {"extend": (1, 2, 5, 10, 15), "late": (), "travel": ()}
"""The minutes each act takes; 1 and 2 more minutes are for apps from before the price of an extension."""


class Request(BaseModel):
    """One signed action, exactly as the clients send it."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    rev: int = Field(ge=0)
    act: Act | Literal["approve"]
    on: bool | None = None
    minutes: int | None = Field(default=None, ge=1, le=600)
    draft: str | None = Field(default=None, pattern=r"^d-[0-9a-f]{12}$")
    accept: Literal[True] | None = None
    """Join or go and accept the invitation too, as the choice said."""
    other: Literal[True] | None = None
    """Join the other meeting at the same time, the object's `also`."""
    about: int | None = Field(default=None, ge=0)
    """With choose: the start the person was asked about (`overlap.start`), so that no other one is set aside."""
    until: int | None = Field(default=None, ge=0)
    key: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}(:[0-9a-f]{8})*$", max_length=1024)
    """With extend: what its price announced (`prices`), so that nothing else is done without a preview."""

    @model_validator(mode="after")
    def _fields_fit_the_act(self) -> Self:
        if (self.on is not None) != (self.act in {"mute", "skip"}):
            msg = "`on` belongs to mute and skip"
            raise ValueError(msg)
        if (self.minutes is not None) != (self.act in MINUTES):
            msg = "`minutes` belongs to extend, late and travel"
            raise ValueError(msg)
        if self.minutes is not None and self.act == "extend" and self.minutes not in MINUTES[self.act]:
            msg = f"`minutes` of {self.act} is one of {', '.join(map(str, MINUTES[self.act]))}"
            raise ValueError(msg)
        if self.about is not None and self.act != "choose":
            msg = "`about` belongs to choose"
            raise ValueError(msg)
        if (self.until is None) != (self.key is None) or (self.key is not None and self.act != "extend"):
            msg = "`until` and `key` go together and belong to extend"
            raise ValueError(msg)
        if (self.draft is not None) != (self.act == "approve"):
            msg = "`draft` belongs to approve"
            raise ValueError(msg)
        if (self.accept and self.act not in {"join", "onmyway"}) or (self.other and self.act != "join"):
            msg = "`accept` belongs to join and onmyway, `other` to join"
            raise ValueError(msg)
        return self
