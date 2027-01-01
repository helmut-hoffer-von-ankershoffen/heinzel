"""What an alert is: something a person asked a Heinzel to bring up on their screen at once (ADR 0245).

Records only, no effects. A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Annotated, Final, Literal, cast

from pydantic import AwareDatetime, ConfigDict, Field, StrictBool, StringConstraints, field_validator

from heinzel.modules.heinzel._session_models import HeinzelAppearance, SessionId
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import without_unseen

MAX_TITLE: Final = 60
MAX_COUNT: Final = 1_000_000
MAX_LINE: Final = 160
MAX_KEY: Final = 120
MAX_WHAT: Final = 80
MAX_RIGHTS: Final = 20
MAX_PIECES: Final = 10
"""How many pieces of one topic a line of the screen shows; the rest is a number."""

Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_KEY)]
_IN_ID = r"[^\s:/\\?#%]*"
Opens = Annotated[
    str, StringConstraints(pattern=rf"^(chat|(topic|artifact|entry):{_IN_ID}[^\s:/\\?#%.]{_IN_ID})$", max_length=120)
]
"""Where Open leads: `chat`, or `topic:`, `artifact:` or `entry:` with its id. Never an address, a path or a command.

An id of dots alone is a step in a path, so it is none."""

Raised = Literal["up", "waits", "notice", "no right", "too old", "off"]
"""What became of an alert: on the screen, kept for the end of the quiet hours, only a notice, or not taken.

`notice`: there was a screen for this key, or there were too many in all, a short while ago.
`no right`: its person has not said "alert me" for this key, or took it back. `too old`: it is from long ago.
`off`: its person switched notices off in hz.
"""

Answer = Literal["open", "later", "got-it"]
"""What a person says to an alert. None of them is a yes to anything."""


SnoozeMinutes = Literal[5, 10, 15, 30]


class _Label(BaseModel):
    """Short, legible words on a counter or one of its buttons."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str = Field(min_length=1, max_length=36)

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

    by: int = Field(strict=True, ge=-10000, le=10000)
    mode: Literal["add", "set"] = "add"


class AlertCounter(_Label):
    """One number the person can change while the alert is up."""

    start: int = Field(default=0, strict=True, ge=-MAX_COUNT, le=MAX_COUNT)
    buttons: list[CounterButton] = Field(min_length=1, max_length=4)

    @field_validator("buttons")
    @classmethod
    def _buttons(cls, values: list[CounterButton]) -> list[CounterButton]:
        _distinct([value.label for value in values])
        return values


class AlertCounts(BaseModel):
    """The numbers for one presentation of the alert, including any snoozes."""

    values: list[int]
    version: int = 0


class AlertScreenOptions(BaseModel):
    """Plain information and optional controls on an already authorized alert."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detail: str = Field(default="", max_length=MAX_LINE)
    show_open: StrictBool = True
    choose_snooze: StrictBool = False
    counters: list[AlertCounter] = Field(default_factory=list[AlertCounter], max_length=4)

    @field_validator("counters")
    @classmethod
    def _counters(cls, values: list[AlertCounter]) -> list[AlertCounter]:
        _distinct([value.label for value in values])
        return values

    @field_validator("detail")
    @classmethod
    def _visible(cls, value: str) -> str:
        return " ".join(cast("str", without_unseen(value)).split())


class AlertRight(BaseModel):
    """The person's word "alert me" for one thing; without it this Heinzel brings nothing up."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    key: Key = Field(description="The thing it is for, such as `topic:mood`.")
    what: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_WHAT)] = Field(
        description="The same in plain words, as the person reads it in the list."
    )
    at_night: bool = Field(default=False, description="Whether it may also come up in the quiet hours.")
    awake_until: AwareDatetime | None = Field(
        default=None, description="Until then it comes up at any hour: the person was there when they asked for it."
    )
    with_sound: bool = Field(default=False, description="Whether it makes a sound, as the person asked for it.")

    screen: AlertScreenOptions | None = None

    def holds_at(self, now: datetime) -> bool:
        """Whether the quiet hours count for it now."""
        return not self.at_night and (self.awake_until is None or now >= self.awake_until)


class Piece(BaseModel):
    """What somebody wrote that came up before under the same key, and nobody has answered yet."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    writer: str = Field(max_length=100, description="Who wrote it.")
    line: str = Field(max_length=MAX_LINE, description="Their words, as plain text; shown in quotes.")
    at: AwareDatetime = Field(description="When they wrote it.")


class Alert(BaseModel):
    """One alert on the screen."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    session_id: SessionId = Field(description="The Heinzel that brings it up.")
    name: str = Field(max_length=100, description="Its name.")
    appearance: HeinzelAppearance = Field(description="Its look.")
    key: Key = Field(description="What it is about; another one with this key joins it.")
    title: str = Field(min_length=1, max_length=MAX_TITLE, description="What is the matter, as plain text.")
    line: str = Field(default="", max_length=MAX_LINE, description="One line more, as plain text; may be empty.")
    writer: str | None = Field(
        default=None, max_length=100, description="Who wrote `line`; it stands in quotes then. None: hz wrote it."
    )
    opens: Opens = Field(description="Where Open leads: `chat`, or `topic:`, `artifact:` or `entry:` with its id.")
    at: AwareDatetime = Field(description="When it happened.")
    before: list[Piece] = Field(
        default_factory=list[Piece],
        description="With a `writer`: what came before under this key, newest first.",
    )
    more: int = Field(default=0, ge=0, description="How many older pieces are not in `before`.")


class AlertView(Alert):
    """One alert, as the screen shows it."""

    screen: AlertScreenOptions | None = None
    counts: AlertCounts | None = None
    alert_id: str = Field(description="The alert, for an answer.")
    right_id: str = Field(description="The right it came up with, to take that back.")
    what: str = Field(description="What its person asked to be alerted to, in plain words.")
    route: str = Field(description="Where Open leads in the app, a path that hz made.")
    notice: str | None = Field(default=None, description="The notice that went with it; showing this one shows both.")


class AlertsUp(BaseModel):
    """What stands on the one screen for alerts now."""

    hide_titles: bool = Field(
        default=False,
        description="Whether the Mac's window says only who has something, as `org.countdown.hide_titles` sets it.",
    )

    up: list[AlertView] = Field(default_factory=list[AlertView], description="The alerts, the newest first.")
    next: AwareDatetime | None = Field(
        default=None, description="When to look again without being told: then one comes back. None: nothing waits."
    )


class StandingRight(AlertRight):
    """A right as the list of a Heinzel's jobs shows it."""

    revision: int = Field(default=0, exclude=True)
    right_id: str = Field(description="The right, to take it back.")
    since: AwareDatetime = Field(description="When its person said so.")


class AlertRights(BaseModel):
    """What a Heinzel may bring up on its person's screen."""

    session_id: SessionId = Field(description="The Heinzel.")
    rights: list[StandingRight] = Field(default_factory=list[StandingRight], description="The rights, oldest first.")
