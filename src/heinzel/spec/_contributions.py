"""Pure contribution text and fixed argument values (ADR 0056)."""

import json
import re
import sys
from datetime import timedelta
from typing import Annotated, Literal, Self, cast, get_args

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, model_validator

from heinzel.spec._text import clean_text

MAX_ARGUMENT_DEPTH = 8
MAX_ARGUMENT_BYTES = 16_384


def _argument(value: JsonValue) -> JsonValue:
    """Bound nested fixed arguments before they reach a generic client or command preview.

    Raises:
        ValueError: If an argument exceeds the size/depth bounds or has a nonfinite JSON number.
    """

    def depth(item: JsonValue, level: int = 0) -> None:
        if level > MAX_ARGUMENT_DEPTH:
            msg = "Operation arguments may nest at most 8 levels"
            raise ValueError(msg)
        if isinstance(item, dict):
            for child in item.values():
                depth(child, level + 1)
        elif isinstance(item, list):
            for child in item:
                depth(child, level + 1)

    depth(value)
    try:
        encoded = json.dumps(value, allow_nan=False, separators=(",", ":"), ensure_ascii=False).encode()
    except ValueError as exc:
        msg = "Operation arguments need finite JSON values"
        raise ValueError(msg) from exc
    if len(encoded) > MAX_ARGUMENT_BYTES:
        msg = "Operation arguments may contain at most 16 KiB of JSON per parameter"
        raise ValueError(msg)
    return value


JsonArgument = Annotated[JsonValue, AfterValidator(_argument)]


def _one_line(value: object) -> object:
    """A string cleaned for display on one line; anything else unchanged, for the model to refuse."""
    if isinstance(value, str):
        return " ".join(clean_text(value).split())
    return value


def _paragraph(value: object) -> object:
    """A string cleaned for display, keeping single newlines between lines."""
    if isinstance(value, str):
        return "\n".join(" ".join(line.split()) for line in clean_text(value).splitlines()).strip()
    return value


# Preserve historical pickle and introspection paths.
_argument.__module__ = "heinzel.kernel.look._contributions"
_one_line.__module__ = "heinzel.kernel.look._contributions"
_paragraph.__module__ = "heinzel.kernel.look._contributions"


# Explicit internal exports support the historical kernel facades.
__all__ = [
    "ICONS",
    "MAX_ACTIONS",
    "MAX_ARGUMENT_BYTES",
    "MAX_ARGUMENT_DEPTH",
    "MAX_BADGE",
    "MAX_BODY",
    "MAX_CHART_POINTS",
    "MAX_DETAIL",
    "MAX_ITEMS",
    "MAX_ITEM_ACTIONS",
    "MAX_PANE_LINE",
    "MAX_PER_MODULE",
    "MAX_TEXT",
    "MAX_URL",
    "MAX_VALUE",
    "ORDER_DEFAULT",
    "ORDER_MAX",
    "ORDER_MIN",
    "SLOTS",
    "STATUS_REFRESH",
    "WIDGET_REFRESH",
    "_INTERNAL_WORDS",
    "Accessory",
    "AfterValidator",
    "Annotated",
    "Icon",
    "JsonArgument",
    "JsonValue",
    "PaneLine",
    "Size",
    "Slot",
    "Tone",
    "_argument",
    "_one_line",
    "_paragraph",
    "_plain_words",
    "clean_text",
    "json",
]


Tone = Literal["neutral", "ok", "warn", "bad"]
"""How a value reads: neutral, good (`ok`), needs attention (`warn`) or wrong (`bad`)."""
Icon = Literal[
    "activity",
    "alarm-clock",
    "bell",
    "bot",
    "briefcase-business",
    "calendar",
    "calendar-clock",
    "chart-line",
    "circle-alert",
    "circle-check",
    "clock",
    "cloud",
    "cloud-drizzle",
    "cloud-fog",
    "cloud-lightning",
    "cloud-rain",
    "cloud-snow",
    "cloud-sun",
    "code",
    "file-text",
    "git-pull-request",
    "globe",
    "heart",
    "inbox",
    "info",
    "link",
    "list-checks",
    "mail",
    "message-square",
    "moon",
    "party-popper",
    "play",
    "rocket",
    "star",
    "sun",
    "terminal",
    "timer",
    "users",
    "video",
    "wind",
    "zap",
]
"""The icons a contribution may name; the web app maps each to its own icon, and only these."""
ICONS: frozenset[str] = frozenset(get_args(Icon))
Size = Literal["small", "medium", "wide"]
"""How much room a widget asks of the Today grid: one column, a roomier one, or two columns; the app may give less on a
narrow screen. Left out, each kind has its own default."""
Accessory = Literal["umbrella", "sunglasses", "scarf"]
"""What a Heinzelmännchen may wear or carry in a graphic widget; the web app draws each, and only these."""
Slot = Literal["footer", "sidebar", "header", "today"]
"""Where the web app shows a contribution: the status bar under the screen, the bottom of the navigation sidebar, the
header's buttons, or the Today screen."""
SLOTS: dict[str, tuple[Slot, ...]] = {"status": ("footer", "sidebar"), "action": ("header",), "widget": ("today",)}
"""The slots each kind of contribution may appear in."""
MAX_TEXT = 80
MAX_BODY = 280
MAX_CHART_POINTS = 48
MAX_VALUE = 16
MAX_BADGE = 4
MAX_DETAIL = 8
MAX_ACTIONS = 3
MAX_ITEM_ACTIONS = 4
MAX_ITEMS = 8
MAX_URL = 2048
MAX_PER_MODULE = {"status": 3, "action": 2, "widget": 4, "nav": 4}
"""How many contributions of each kind one module may offer."""
ORDER_MIN, ORDER_MAX, ORDER_DEFAULT = 0, 1000, 500
STATUS_REFRESH = (timedelta(seconds=2), timedelta(days=1))
"""The shortest and longest refresh of a status item or a badge."""
WIDGET_REFRESH = (timedelta(seconds=60), timedelta(days=1))
"""The shortest and longest refresh of a widget."""
MAX_PANE_LINE = 60
"""A pane's status line: one short sentence that says the state first, then the one thing to do."""
_INTERNAL_WORDS = re.compile(
    r"\b(?:requested|applied|verified|owning|apply|intent|mapping|origin|handler|readiness)\b", re.IGNORECASE
)


def _plain_words(value: str) -> str:
    """Refuse the backend's state words in a line the person reads; say what they see instead.

    Raises:
        ValueError: If the line uses an internal state word such as `requested` or `origin`.
    """
    if found := _INTERNAL_WORDS.search(value):
        msg = f"say what the person sees, not the internal word {found.group(0)!r}"
        raise ValueError(msg)
    return value


PaneLine = Annotated[
    str,
    BeforeValidator(_one_line),
    Field(min_length=1, max_length=MAX_PANE_LINE),
    AfterValidator(_plain_words),
]
"""One pane status line of at most 60 characters in the person's words (design/README.md, pane microcopy)."""


_plain_words.__module__ = "heinzel.kernel.look._contributions"


Text = Annotated[str, BeforeValidator(_one_line), Field(min_length=1, max_length=MAX_TEXT)]
"""One line of at most 80 characters, cleaned of control and invisible characters."""
Body = Annotated[str, BeforeValidator(_paragraph), Field(min_length=1, max_length=MAX_BODY)]
Value = Annotated[str, BeforeValidator(_one_line), Field(min_length=1, max_length=MAX_VALUE)]


def _published_data[T](contract: type[T]) -> type[T]:
    """Keep historical pickle paths and reuse resident classes before their dependents."""
    path = "heinzel.kernel.look._contributions"
    contract.__module__ = path
    for value in vars(contract).values():
        if callable(value) and getattr(value, "__module__", None) == __name__:
            value.__module__ = path
    resident = sys.modules.get(path)
    if resident is None or "_Data" not in vars(resident):
        # Through 0.9.53, running applications imported these models from the flat kernel.
        resident = sys.modules.get("heinzel.kernel._contributions")
    return cast("type[T]", vars(resident).get(contract.__name__, contract)) if resident else contract


@_published_data
class _Data(BaseModel):
    """Frozen data that refuses unknown keys."""

    model_config = ConfigDict(frozen=True, extra="forbid", revalidate_instances="always")


@_published_data
class StatusMeter(_Data):
    """One bounded percentage bar, with provider-owned meaning and accessible text."""

    label: Text = Field(description="Accessible name of this measurement.")
    value: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = Field(
        default=None, description="Percentage from zero to one hundred, or none if unavailable."
    )
    tone: Tone = Field(default="neutral", description="Semantic state of this measurement.")


@_published_data
class MetricWidget(_Data):
    """One number with a label, and how it moved."""

    kind: Literal["metric"] = Field(default="metric", description="A metric.")
    label: Text = Field(description="What is measured, e.g. `Open reviews`.")
    value: Value = Field(description="The figure as shown, up to 16 characters, e.g. `12` or `2/3`.")
    delta: Value | None = Field(default=None, description="How it moved, as shown, e.g. `+3 this week`.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")

    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")


@_published_data
class ProgressWidget(_Data):
    """How much of something is done."""

    kind: Literal["progress"] = Field(default="progress", description="Progress.")
    label: Text = Field(description="What is done, e.g. `Release checklist`.")
    done: int = Field(ge=0, description="How many are done, at most `total`.")
    total: int = Field(ge=1, description="How many there are.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")

    @model_validator(mode="after")
    def _done_within_total(self) -> Self:
        if self.done > self.total:
            msg = f"done ({self.done}) can't exceed total ({self.total})"
            raise ValueError(msg)
        return self


@_published_data
class ChartPoint(_Data):
    """One point of a chart: where on the axis, and its value."""

    at: Text = Field(
        description="Where on the axis: an ISO 8601 timestamp such as `2026-11-07T14:00` or a plain label."
    )
    value: float = Field(allow_inf_nan=False, description="The value at that point, in the chart's unit.")


@_published_data
class ChartRange(_Data):
    """A band across the chart, e.g. the day's lowest and highest value."""

    low: float = Field(allow_inf_nan=False, description="Bottom of the band, in the chart's unit.")
    high: float = Field(allow_inf_nan=False, description="Top of the band, at least `low`.")

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.high < self.low:
            msg = f"high ({self.high}) can't be below low ({self.low})"
            raise ValueError(msg)
        return self


@_published_data
class ChartWidget(_Data):
    """A line over time, with optional bars, a range band and a now marker; `summary` is its text alternative."""

    kind: Literal["chart"] = Field(default="chart", description="Chart.")
    title: Text = Field(description="What the chart shows, e.g. `Temperature today`; also its accessible name.")
    summary: Body = Field(description="The chart in words for people who can't see it, e.g. `Warms to 18° by 15:00`.")
    unit: Text | None = Field(default=None, description="The unit of `series` values, e.g. `°C`.")
    series: list[ChartPoint] = Field(min_length=2, max_length=MAX_CHART_POINTS, description="The line, left to right.")
    bars: list[Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]] | None = Field(
        default=None, description="A second series drawn as bars from 0 to 1, one per point, e.g. chance of rain."
    )
    bars_label: Text | None = Field(default=None, description="What the bars are, e.g. `Rain chance`.")
    range: ChartRange | None = Field(default=None, description="A band across the chart, e.g. the day's low and high.")
    now: Text | None = Field(default=None, description="The `at` of the point to mark as now.")
    tone: Tone = Field(default="neutral", description="How the line reads: neutral, ok, warn or bad.")
    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ats = [point.at for point in self.series]
        if len(set(ats)) != len(ats):
            msg = "series needs a distinct `at` for every point"
            raise ValueError(msg)
        if self.bars is not None and len(self.bars) != len(self.series):
            msg = f"bars needs one value per point: {len(self.bars)} for {len(self.series)} points"
            raise ValueError(msg)
        if self.now is not None and self.now not in {point.at for point in self.series}:
            msg = f"now ({self.now!r}) must be the `at` of one of the points"
            raise ValueError(msg)
        return self


@_published_data
class Avatar(_Data):
    """A Heinzelmännchen drawn in a widget, dressed by data only."""

    accessories: list[Accessory] = Field(
        default_factory=list[Accessory],
        max_length=3,
        description="What it wears or carries: umbrella, sunglasses, scarf.",
    )


@_published_data
class GraphicWidget(_Data):
    """A big value with a picture: an icon or a Heinzelmännchen, and a line under it."""

    kind: Literal["graphic"] = Field(default="graphic", description="A graphic.")
    label: Text = Field(description="What it shows, e.g. `Commute home`.")
    value: Value = Field(description="The big figure as shown, up to 16 characters, e.g. `12 min`.")
    caption: Text | None = Field(default=None, description="A line under the value, e.g. `Light traffic`.")
    icon: Icon | None = Field(default=None, description="An icon beside the value.")
    avatar: Avatar | None = Field(default=None, description="A Heinzelmännchen beside the value; wins over `icon`.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")


__all__ += [
    "Avatar",
    "Body",
    "ChartPoint",
    "ChartRange",
    "ChartWidget",
    "GraphicWidget",
    "MetricWidget",
    "ProgressWidget",
    "StatusMeter",
    "Text",
    "Value",
    "_Data",
]
