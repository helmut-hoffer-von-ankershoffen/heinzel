"""What a Heinzel makes and keeps up to date for its person; the first kind is a widget (ADR 0238). Records only.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_markup",
]

import json
from typing import Annotated, Final, Literal, Self

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, TypeAdapter, field_validator, model_validator

from heinzel import Widget
from heinzel.modules.heinzel._artifact_markup import real
from heinzel.modules.heinzel._job_models import OneLine
from heinzel.modules.heinzel._native_models import Native
from heinzel.spec._contributions import Size
from heinzel.spec._model import BaseModel

MAX_ARTIFACTS: Final = 24
"""How many artifacts one Heinzel keeps at most."""
MAX_TITLE: Final = 60
MOST: Final = 1_000_000_000
"""The largest number a widget draws lots from: ten digits still stand on a small card."""

MAX_LINE: Final = 80
MAX_POINTS: Final = 60
MAX_SCRIPT: Final = 30_000
MAX_ROWS: Final = 500
MAX_ARGUMENTS: Final = 2000
SLOWEST_READ: Final = 900
"""So many seconds lie at least between two calls of a tool that hz repeats."""
FASTEST: Final = 5
"""So many seconds apart a value is made or read anew at most."""

Place = Literal["today", "top", "chat", "device"]
"""Where an artifact stands: on the page Today, in the bar at the top of the window, below the answer in the chat, and
as a native widget on the person's own devices (ADR 0249)."""
Where = Literal["today", "top", "both", "nowhere"]
WHERE: Final[dict[str, list[Place]]] = {
    "today": ["today"],
    "top": ["top"],
    "both": ["today", "top"],
    "nowhere": [],
}
"""The places by the one word that a person's hand and the tool use for them."""
ArtifactId = Annotated[str, Field(pattern=r"^art-[0-9a-f]{8}$", description="The artifact, as `artifacts` names it.")]
Line = Annotated[str, OneLine]


class _Shows(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RandomNumber(_Shows):
    """A number out of a range, another one at each press; the app draws it, nothing is asked."""

    kind: Literal["random"] = Field(default="random", description="Which kind this is.")
    low: int = Field(default=1, ge=-MOST, le=MOST, description="The smallest number.")
    high: int = Field(default=100, ge=-MOST, le=MOST, description="The largest number.")

    @model_validator(mode="after")
    def _some(self) -> Self:
        if self.low >= self.high:
            msg = "from must be smaller than to"
            raise ValueError(msg)
        return self


class Countdown(_Shows):
    """The time that is left until a moment; the app counts."""

    kind: Literal["countdown"] = Field(default="countdown", description="Which kind this is.")
    until: AwareDatetime = Field(description="The moment it counts down to.")


class Notes(_Shows):
    """The notes the Heinzels keep: how many, the latest, or how many were written on each of the last days."""

    kind: Literal["notes"] = Field(default="notes", description="Which kind this is.")
    view: Literal["count", "latest", "per-day"] = Field(default="count", description="What of them.")
    tag: str = Field(default="", max_length=60, description="Only those with this tag.")
    many: int = Field(default=7, ge=2, le=30, description="How many notes, or days.")


class Dates(_Shows):
    """The next dates in the person's calendars."""

    kind: Literal["dates"] = Field(default="dates", description="Which kind this is.")
    many: int = Field(default=3, ge=1, le=8, description="How many.")


class Report(_Shows):
    """The latest report of a job of the same Heinzel."""

    kind: Literal["report"] = Field(default="report", description="Which kind this is.")
    job_id: str = Field(min_length=1, max_length=200, description="The job.")


class File(_Shows):
    """A text file in `Files` of the shared folder."""

    kind: Literal["file"] = Field(default="file", description="Which kind this is.")
    path: str = Field(min_length=1, max_length=300, description="Its path in that folder.")


class Waiting(_Shows):
    """How many cards and questions of all Heinzels wait for the person's press."""

    kind: Literal["waiting"] = Field(default="waiting", description="Which kind this is.")


class GivenValue(_Shows):
    """A value the Heinzel says, and says anew when it has changed."""

    kind: Literal["value"] = Field(default="value", description="Which kind this is.")
    value: Line = Field(min_length=1, max_length=200, description="The number or the words.")
    unit: Line = Field(default="", max_length=12, description="Behind a number, such as `°C`.")


class GivenList(_Shows):
    """Lines the Heinzel says."""

    kind: Literal["list"] = Field(default="list", description="Which kind this is.")
    lines: list[Annotated[Line, Field(min_length=1, max_length=MAX_LINE)]] = Field(
        min_length=1, max_length=8, description="The lines, one below the other."
    )


class Point(_Shows):
    """One value of a line."""

    at: Line = Field(min_length=1, max_length=40, description="The day or moment, as it stands below the line.")
    value: float = Field(allow_inf_nan=False, description="The number.")


class GivenLine(_Shows):
    """A line of values the Heinzel says; each new one goes on at its end."""

    kind: Literal["line"] = Field(default="line", description="Which kind this is.")
    points: list[Point] = Field(min_length=1, max_length=MAX_POINTS, description="The values, the oldest first.")
    unit: Line = Field(default="", max_length=12, description="What the numbers are of, such as km; empty: nothing.")


Cell = str | float | int | bool | None
Row = dict[str, Cell]
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$", description="What the page calls it.")]


class Read(_Shows):
    """One call of a reading tool, which hz makes itself and repeats exactly (ADR 0238)."""

    tool: str = Field(min_length=1, max_length=120, description="The tool, by the name the Heinzel calls it by.")
    args: dict[str, JsonValue] = Field(
        default_factory=dict[str, JsonValue], description="Its arguments; hz fills in moments like `$today`."
    )
    pick: str = Field(default="", max_length=120, description="Where in the answer the rows are, like `result.rows`.")
    every: int | None = Field(
        default=None, ge=SLOWEST_READ, le=86_400, description="hz repeats it every so many seconds; null: never."
    )
    asks: bool = Field(default=False, description="Whether repeating it still waits for the person's press.")
    there: bool = Field(
        default=False,
        exclude_if=lambda there: not there,  # an older hz refuses a page with a field it doesn't know
        description="Whether it goes on only while the page is on a device.",
    )
    stamp: str = Field(default="", description="Which tool of which plugin that was, by hz.")
    frozen: str = Field(default="", description="The digest of the call the person's word is for.")

    @field_validator("args")
    @classmethod
    def _short(cls, args: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if len(json.dumps(args)) > MAX_ARGUMENTS:
            msg = f"The arguments are longer than {MAX_ARGUMENTS} characters"
            raise ValueError(msg)
        return args


class PageValue(_Shows):
    """One value of a page by its name: what a tool reads, what hz knows itself, or rows its Heinzel says."""

    name: Name
    read: Read | None = Field(default=None, description="The tool hz reads it with; none: another way.")
    own: Annotated[Notes | Dates | Report | File | Waiting, Field(discriminator="kind")] | None = Field(
        default=None, description="What hz knows itself; none: another way."
    )
    rows: list[Row] | None = Field(
        default=None, max_length=MAX_ROWS, description="Rows its Heinzel says; none: another way."
    )

    @model_validator(mode="after")
    def _one(self) -> Self:
        if sum(each is not None for each in (self.read, self.own, self.rows)) != 1:
            msg = f"{self.name} needs a tool or rows"
            raise ValueError(msg)
        return self


class Rule(_Shows):
    """What the person wants to hear of a value; hz looks at each new one (ADR 0238)."""

    value: Name
    column: str = Field(default="", max_length=60, description="Which number of its rows; empty: the first one.")
    below: float | None = Field(default=None, allow_inf_nan=False, description="Tell when it is below this.")
    above: float | None = Field(default=None, allow_inf_nan=False, description="Tell when it is above this.")
    equals: float | None = Field(default=None, allow_inf_nan=False, description="Tell when it is exactly this.")
    do: Literal["notice", "alert"] = Field(default="notice", description="A notice, or the alert screen.")
    asks: bool = Field(default=False, description="Whether it waits for the person's press and does nothing yet.")
    one: str = Field(
        default="", max_length=40, description="What stands after 1: “PR merged”; or its name, if no count."
    )
    many: str = Field(default="", max_length=40, description="What stands after other numbers: “PRs merged”.")
    language: str = Field(default="", max_length=20, description="In which language they asked; empty: English.")
    per: Literal["hour", "day", "week", "month"] | None = Field(
        default=None, description="Over which time its number counts; empty: hz can't tell, or an older hz made it."
    )

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if sum(each is not None for each in (self.below, self.above, self.equals)) != 1:
            msg = "a rule has one of below, above and equals"
            raise ValueError(msg)
        return self

    @property
    def way(self) -> Literal["below", "above", "equals"]:
        """How the number has to stand to the limit."""
        return "below" if self.below is not None else "above" if self.above is not None else "equals"

    @property
    def limit(self) -> float:
        """The number it is about."""
        return next(each for each in (self.below, self.above, self.equals) if each is not None)

    def is_like(self, other: "Rule") -> bool:
        """Whether both ring in the same way at the same number of the same value."""
        return (self.value, self.way, self.limit, self.do) == (other.value, other.way, other.limit, other.do)

    def called(self, other: "Rule") -> "Rule":
        """This rule with the words of the other for its number, where it has some."""
        return self.model_copy(update={"one": other.one, "many": other.many}) if other.one else self

    def holds(self, number: float) -> bool:
        """Whether this number is one the person wants to hear of."""
        return {"below": number < self.limit, "above": number > self.limit, "equals": number == self.limit}[self.way]


class Page(_Shows):
    """A page its Heinzel writes, with a script or without; it is shut in, and gets only the values it names."""

    kind: Literal["page"] = Field(default="page", description="Which kind this is.")
    html: str = Field(default="", max_length=MAX_SCRIPT, description="What it shows, in HTML and the parts of hz.")
    script: str = Field(default="", max_length=MAX_SCRIPT, description="JavaScript, for a worker without a page.")
    data: list[PageValue] = Field(
        default_factory=list[PageValue], max_length=8, description="What it is given, and nothing else."
    )
    rules: list[Rule] = Field(default_factory=list[Rule], max_length=8, description="When its person hears of it.")

    @property
    def drawn(self) -> str:
        """Its HTML as it is drawn: a page that was kept with its tags escaped is mended whenever it is read."""
        return real(self.html)

    @model_validator(mode="after")
    def _fits(self) -> Self:
        names = [each.name for each in self.data]
        if len(names) != len(set(names)):
            msg = "two values have the same name"
            raise ValueError(msg)
        if missing := {each.value for each in self.rules} - set(names):
            msg = f"there is no value called {', '.join(sorted(missing))} in data"
            raise ValueError(msg)
        return self


Given = GivenValue | GivenList | GivenLine
GIVEN: Final[TypeAdapter[Given]] = TypeAdapter(Given)
Shows = Annotated[
    RandomNumber | Countdown | Notes | Dates | Report | File | Waiting | GivenValue | GivenList | GivenLine | Page,
    Field(discriminator="kind"),
]
"""What a widget shows. A kind that this hz doesn't know leaves its widget out, and no other."""


class Artifact(BaseModel):
    """One thing a Heinzel made, as it stands in its journal; each record of it is a version."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    artifact_id: ArtifactId
    kind: Literal["widget"] = Field(default="widget", description="What it is. More kinds will come.")
    title: Line = Field(min_length=1, max_length=MAX_TITLE, description="What it is called.")
    shows: Shows = Field(description="What it shows, and where its value comes from.")
    places: list[Place] = Field(
        default_factory=lambda: [*WHERE["today"]], description="Where it stands; empty: nowhere now."
    )
    size: Size = Field(default="small", description="How much room it takes on Today.")
    every: int | None = Field(
        default=None,
        ge=FASTEST,
        le=86_400,
        description="Its value is made anew every so many seconds; null: hz decides.",
    )
    order: float = Field(default=0, description="Its place among the cards of Today: the smallest number is first.")
    made_at: AwareDatetime = Field(
        description="When it was first made; of two at the same place the newer one is first."
    )
    device_at: AwareDatetime | None = Field(
        default=None, description="When it last came onto the person's devices; the newest one is shown first there."
    )
    native: Native | None = Field(
        default=None, description="Its look on the person's devices; null: hz makes it (ADR 0249)."
    )

    @model_validator(mode="after")
    def _is_something(self) -> Self:
        if isinstance(self.shows, Page) and not (self.shows.html or self.shows.script or self.native):
            msg = "a page needs html or script"
            raise ValueError(msg)
        return self


class Held(BaseModel):
    """One value of a page as it was read last."""

    rows: list[Row] = Field(default_factory=list[Row], description="Its rows; of a single number, one.")
    as_of: AwareDatetime | None = Field(default=None, description="From when it is; null: never read yet.")
    state: Literal["ok", "failed"] = Field(default="ok", description="Whether the last look worked.")
    failed_why: str = Field(default="", description="Why it did not; the rows are the ones from before then.")


class ArtifactValue(BaseModel):
    """What one widget shows now."""

    read_at: AwareDatetime = Field(description="When it was read.")
    widget: Widget | None = Field(default=None, description="Its shape and value; null when the app makes it itself.")
    problem: str = Field(default="", description="Why it can't be shown now; empty when all is well.")
    html: str = Field(default="", description="Of a page: what it shows, which the app draws shut in.")
    script: str = Field(default="", description="Of a page: its script, which the app runs shut in.")
    data: dict[str, Held] = Field(default_factory=dict[str, Held], description="Of a page: its values by name.")
