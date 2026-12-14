"""Pure contribution text, fixed argument values, links and effects (ADR 0056).

`heinzel.kernel.look._contributions` stays the published path: every class and function here keeps it as its
`__module__`, and a process that holds a class there keeps its own after a wheel swap.
"""

import itertools
import json
import math
import re
import sys
from datetime import timedelta
from typing import Annotated, Literal, Self, cast, get_args
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from heinzel.spec._lets import NAME_PATTERN, host_of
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
    "MAX_CHART_STRIPS",
    "MAX_DETAIL",
    "MAX_GRAPHIC_DETAIL",
    "MAX_GRAPHIC_ROWS",
    "MAX_ITEMS",
    "MAX_ITEM_ACTIONS",
    "MAX_PANE_LINE",
    "MAX_PER_MODULE",
    "MAX_TEXT",
    "MAX_TIMELINE_SEGMENTS",
    "MAX_URL",
    "MAX_VALUE",
    "MAX_VIEWS",
    "MINUTES_PER_DAY",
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
    "ship-wheel",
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
MAX_CHART_POINTS = 60
"""The points of a chart or sparkline: an hour at one a minute."""
MAX_CHART_STRIPS = 64
"""How many rows a chart's heat strip may have, e.g. one per processor core."""
MAX_VIEWS = 6
"""How many views one widget card may offer."""
MAX_VALUE = 16
MAX_BADGE = 4
MAX_DETAIL = 8
MAX_ACTIONS = 3
MAX_ITEM_ACTIONS = 4
MAX_ITEMS = 8
MAX_GRAPHIC_ROWS = 5
"""How many compact entries a graphic widget may show under its value."""
MAX_SHARE_SEGMENTS = 6  # parts of one share bar; the last may be the rest ("3 others")
MAX_GRAPHIC_DETAIL = 160
"""The longest second line of a graphic widget; its caption stays one line of 80."""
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
GraphicDetail = Annotated[str, BeforeValidator(_one_line), Field(min_length=1, max_length=MAX_GRAPHIC_DETAIL)]
"""One line of at most 160 characters: the longer second line of a graphic widget."""


def _published_data[T](contract: type[T]) -> type[T]:
    """Keep historical pickle paths and reuse resident classes before their dependents."""
    path = "heinzel.kernel.look._contributions"
    contract.__module__ = path
    for value in vars(contract).values():
        if callable(value) and getattr(value, "__module__", None) == __name__:
            value.__module__ = path
    resident = sys.modules.get(path)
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
    value: float | None = Field(
        allow_inf_nan=False, description="The value at that point, in the chart's unit; none is a gap."
    )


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


Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


@_published_data
class ChartStrip(_Data):
    """One row of a heat strip: how busy one thing was at each point of the chart, e.g. one processor core."""

    label: Value = Field(description="What the row is, up to 16 characters, e.g. `Core 1`.")
    values: list[Share | None] = Field(
        max_length=MAX_CHART_POINTS, description="One value from 0 to 1 per point of `series`; none is a gap."
    )


@_published_data
class Sparkline(_Data):
    """A small line without axes, with a dot on its latest value; `summary` is its text alternative."""

    summary: Text = Field(
        description="The line in words for people who can't see it, e.g. `12 to 85 % in an hour, now 40 %`."
    )
    values: list[float | None] = Field(
        min_length=1, max_length=MAX_CHART_POINTS, description="Left to right, oldest first; none is a gap."
    )
    scale: ChartRange | None = Field(
        default=None, description="The bottom and top of the line, e.g. 0 and 100; left out, its own extremes."
    )

    @model_validator(mode="after")
    def _finite(self) -> Self:
        if any(value is not None and not math.isfinite(value) for value in self.values):
            msg = "values must be finite numbers or none"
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
    strips: list[ChartStrip] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CHART_STRIPS,
        description="Rows of a heat strip over the same points, e.g. one per core; the app draws them in place of the "
        "line, and `series` stays the overall figure.",
    )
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
        if all(point.value is None for point in self.series):
            msg = "series needs a value in at least one point"
            raise ValueError(msg)
        if self.strips is not None:
            if any(len(strip.values) != len(self.series) for strip in self.strips):
                msg = f"every strip needs one value per point: {len(self.series)}"
                raise ValueError(msg)
            if len({strip.label for strip in self.strips}) != len(self.strips):
                msg = "strips needs a distinct `label` for every row"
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


MINUTES_PER_DAY = 1440
"""The minutes of one local day, the axis of a timeline."""
MAX_TIMELINE_SEGMENTS = 12
"""How many stretches one timeline may mark."""
TimelineKind = Literal["work", "off", "night"]
"""What a stretch of a day is: working hours, free time awake, or night."""


@_published_data
class TimelineSegment(_Data):
    """One stretch of a local day, in minutes after midnight: `540` to `1020` is 09:00 to 17:00."""

    start_minute: int = Field(ge=0, lt=MINUTES_PER_DAY, description="Where it starts, 0 to 1439.")
    end_minute: int = Field(gt=0, le=MINUTES_PER_DAY, description="Where it ends, after `start_minute`, up to 1440.")
    kind: TimelineKind = Field(description="What the stretch is: `work`, `off` or `night`.")

    @model_validator(mode="after")
    def _forward(self) -> Self:
        if self.end_minute <= self.start_minute:
            msg = f"end_minute ({self.end_minute}) must be after start_minute ({self.start_minute})"
            raise ValueError(msg)
        return self


@_published_data
class Timeline(_Data):
    """A 24-hour strip of one local day, e.g. working hours in a time zone, with where now is; `summary` says it all."""

    summary: Text = Field(
        description="The strip in words for people who can't see it, e.g. `Works 09:00 to 17:00; now 14:20, at work`."
    )
    segments: list[TimelineSegment] = Field(
        min_length=1,
        max_length=MAX_TIMELINE_SEGMENTS,
        description="Stretches of the day in order, not overlapping; gaps are drawn as unmarked.",
    )
    now_minute: int | None = Field(
        default=None, ge=0, lt=MINUTES_PER_DAY, description="Where now is in that day, 0 to 1439; none hides it."
    )

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        for before, after in itertools.pairwise(self.segments):
            if after.start_minute < before.end_minute:
                msg = "segments must be in order and must not overlap"
                raise ValueError(msg)
        return self


@_published_data
class GraphicRow(_Data):
    """One compact entry under a graphic, e.g. a day of a forecast: `Sun`, an icon, `-4 to 0°C`, `0% rain`."""

    label: Value = Field(description="What the entry is, up to 16 characters, e.g. `Sun`.")
    value: Value = Field(description="Its figure as shown, up to 16 characters, e.g. `-4 to 0°C`.")
    icon: Icon | None = Field(default=None, description="An icon beside the label; needs `icon_label`.")
    icon_label: Text | None = Field(
        default=None, description="The icon in words for people who can't see it, e.g. `Snow`; required with `icon`."
    )
    detail: Value | None = Field(default=None, description="A short second figure, e.g. `0% rain`.")
    hint: Text | None = Field(default=None, description="More on the entry, shown as its tooltip.")
    tone: Tone = Field(default="neutral", description="How the value reads: neutral, ok, warn or bad.")
    timeline: Timeline | None = Field(
        default=None, description="A thin 24-hour strip under the entry, e.g. working hours in its time zone and now."
    )
    spark: Sparkline | None = Field(
        default=None, description="A sparkline under the value; the entry is then drawn as a tile with a big value."
    )

    @model_validator(mode="after")
    def _icon_has_words(self) -> Self:
        if self.icon is not None and self.icon_label is None:
            msg = "an icon needs `icon_label`, its text alternative"
            raise ValueError(msg)
        if self.icon is None and self.icon_label is not None:
            msg = "`icon_label` describes an icon; name the `icon` too"
            raise ValueError(msg)
        return self


@_published_data
class ShareSegment(_Data):
    """One part of a share bar: its whole name (the app wraps it where its row runs out of room), its share."""

    label: Text = Field(description="What the part is, its whole name, e.g. `Calendar reminders`.")
    share: Share = Field(description="Its fraction of the whole, 0 to 1.")
    detail: Text | None = Field(default=None, description="What kind of part it is, e.g. `scheduled job`.")


@_published_data
class ShareBar(_Data):
    """One full-width stacked bar of how a whole divides, with a legend; `summary` says it in words."""

    summary: GraphicDetail = Field(
        description="The bar in words for people who can't see it, up to 160 characters, e.g. `mail 61%, 3 others 39%`."
    )
    segments: list[ShareSegment] = Field(min_length=1, max_length=MAX_SHARE_SEGMENTS, description="Up to six parts.")

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if len({part.label for part in self.segments}) != len(self.segments):
            msg = "segments needs a distinct `label` for every part"
            raise ValueError(msg)
        if sum(part.share for part in self.segments) > 1.001:  # noqa: PLR2004 - rounding slack
            msg = "segment shares add up to more than the whole"
            raise ValueError(msg)
        return self


@_published_data
class GraphicWidget(_Data):
    """A big value with a picture: an icon or a Heinzelmännchen, a line under it, and an optional compact row."""

    kind: Literal["graphic"] = Field(default="graphic", description="A graphic.")
    label: Text = Field(description="What it shows, e.g. `Commute home`.")
    value: Value = Field(description="The big figure as shown, up to 16 characters, e.g. `12 min`.")
    caption: Text | None = Field(default=None, description="A line under the value, e.g. `Light traffic`.")
    detail: GraphicDetail | None = Field(
        default=None,
        description="A longer second line under the caption, up to 160 characters, e.g. "
        "`Partly cloudy · feels like -7°C, wear a scarf`.",
    )
    icon: Icon | None = Field(default=None, description="An icon beside the value.")
    avatar: Avatar | None = Field(default=None, description="A Heinzelmännchen beside the value; wins over `icon`.")
    rows: list[GraphicRow] = Field(
        default_factory=list[GraphicRow],
        max_length=MAX_GRAPHIC_ROWS,
        description="Up to five compact entries under the value, e.g. the next days of a forecast; each label once.",
    )
    row_layout: Literal["columns", "stacked"] = Field(
        default="columns",
        description="How the rows sit: `columns` side by side, or `stacked` one below the other, each with its text on "
        "one line and its timeline or sparkline below at full card width, so all strips share both edges.",
    )
    shares: ShareBar | None = Field(default=None, description="A stacked bar with a legend under the rows.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")

    @model_validator(mode="after")
    def _rows_distinct(self) -> Self:
        labels = [row.label for row in self.rows]
        if len(set(labels)) != len(labels):
            msg = "rows needs a distinct `label` for every entry"
            raise ValueError(msg)
        return self


__all__ += [
    "Avatar",
    "Body",
    "ChartPoint",
    "ChartRange",
    "ChartStrip",
    "ChartWidget",
    "GraphicDetail",
    "GraphicRow",
    "GraphicWidget",
    "MetricWidget",
    "ProgressWidget",
    "Share",
    "ShareBar",
    "ShareSegment",
    "Sparkline",
    "StatusMeter",
    "Text",
    "Timeline",
    "TimelineKind",
    "TimelineSegment",
    "Value",
    "_Data",
]


_SEGMENT = r"[a-z0-9](?:-?[a-z0-9])*"
_QUERY = r"\?[a-z](?:-?[a-z0-9])*=[a-z0-9](?:[a-z0-9.:-]*[a-z0-9])?"
IN_APP_PATH = re.compile(rf"^/(?:{_SEGMENT}(?:/{_SEGMENT})*)?(?:{_QUERY})?$")
"""An in-app path: `/`, dash-separated lowercase segments, at most one `?name=value`; never `//`, `\\` or `..`."""
_UNSAFE = re.compile(r"[\s\\\"'<>`\x00-\x1f\x7f-\x9f]")
COMMAND = re.compile(r"^hz(?: +(?:[\w./:=@,+-]+|'(?:[^'\\\x00-\x1f\x7f-\x9f]|'\\'')*'))+$", re.ASCII)
"""An `hz` command the terminal panel runs as typed: plain words, or single-quoted arguments without control
characters, which a terminal would act on (Ctrl-C, Enter, escape sequences) even inside quotes."""
MAX_COMMAND = 300
Scalar = (
    StrictBool
    | StrictInt
    | Annotated[StrictFloat, Field(allow_inf_nan=False)]
    | Annotated[str, Field(max_length=MAX_BODY)]
)


def link_problem(value: str) -> str | None:
    """Why `value` is neither an https link nor an in-app path, or None."""
    if IN_APP_PATH.fullmatch(value):
        return None
    if value.startswith("/"):
        return f"{value!r} isn't an in-app path: `/` and lowercase, dash-separated segments, at most one `?name=value`"
    return _https_problem(value)


def _https_problem(value: str) -> str | None:
    if len(value) > MAX_URL or _UNSAFE.search(value):
        return f"{value[:60]!r}… isn't a link: too long, or with spaces, quotes, backslashes or control characters"
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return f"{value!r} isn't a link"
    if parts.scheme != "https":
        return f"{value!r} isn't an https link"
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return f"{value!r} carries user information; a link never holds credentials"
    host = parts.hostname or ""
    if not host or host_of(host) != host or port == 0:
        return f"{value!r} doesn't name a valid host"
    return None


def _link(value: str) -> str:
    if problem := link_problem(value):
        raise ValueError(problem)
    return value


def _url(value: str) -> str:
    if value.startswith("/"):
        msg = f"{value!r} is an in-app path; open it with `navigate`"
        raise ValueError(msg)
    if problem := link_problem(value):
        raise ValueError(problem)
    return value


def _path(value: str) -> str:
    if not IN_APP_PATH.fullmatch(value):
        raise ValueError(link_problem(value) or f"{value!r} isn't an in-app path")
    return value


def _zone(value: str) -> str:
    if value not in available_timezones():
        msg = f"{value!r} isn't an IANA time zone, e.g. Europe/Berlin"
        raise ValueError(msg)
    return value


def _command(value: str) -> str:
    if len(value) > MAX_COMMAND or not COMMAND.fullmatch(value):
        msg = f"{value[:60]!r} isn't an `hz` command of plain words or single-quoted arguments"
        raise ValueError(msg)
    return value


Link = Annotated[str, AfterValidator(_link)]
"""An https link without user information, or an in-app path such as `/doctor` or `/?settings=clock`."""


@_published_data
class Navigate(_Data):
    """Open a screen of the app."""

    kind: Literal["navigate"] = Field(default="navigate", description="Open a screen of the app.")
    path: Annotated[str, AfterValidator(_path)] = Field(description="An in-app path, e.g. `/doctor`.")


@_published_data
class OpenUrl(_Data):
    """Open an https link in a new tab."""

    kind: Literal["open"] = Field(default="open", description="Open an https link in a new tab.")
    url: Annotated[str, AfterValidator(_url)] = Field(description="An https link without user information.")


@_published_data
class OperationCall(_Data):
    """How the app runs an `operation` effect, built by `system.ui` from the operation itself, never by a plugin."""

    method: Literal["GET", "POST"] = Field(description="`GET` for a read-only operation, `POST` for one that writes.")
    path: str = Field(description="The operation's path under `/api`, e.g. `/clock`.")
    query: dict[str, Scalar] = Field(description="Validated query arguments; empty for private mutations.")
    body: dict[str, JsonArgument] | None = Field(
        default=None, description="Validated flat JSON arguments for a private mutation; never a query fallback."
    )
    command: str = Field(description="The same call as a person reads it, e.g. `hz clock`.")
    summary: str = Field(description="What the operation does: the first line of its docstring.")
    read_only: bool = Field(description="Whether it only reads; the app asks before running one that doesn't.")
    confirm: str | None = Field(
        default=None, description="From the effect: the confirmation's headline and button; else `summary`."
    )
    confirm_detail: str | None = Field(default=None, description="From the effect: one line under the headline.")
    show_command: bool = Field(
        default=True, description="From the effect: false folds the exact command behind *Show details*."
    )


PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
"""`{name}` in a confirmation's words: what the person typed into the input `name`."""


@_published_data
class RunOperation(_Data):
    """Run an operation of the contributing module with fixed arguments; one that writes only after confirmation."""

    kind: Literal["operation"] = Field(default="operation", description="Run an operation of the module.")
    operation: str = Field(pattern=NAME_PATTERN.pattern, description="The operation's name in its module, e.g. `sync`.")
    arguments: dict[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")], JsonArgument] = Field(
        default_factory=dict[str, JsonArgument],
        max_length=32,
        description="Fixed JSON arguments by parameter name; structured values require a private mutation.",
    )
    inputs: tuple[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")], ...] = Field(
        default=(),
        max_length=8,
        description="Parameters the person fills in, in a view's form, e.g. `text`; only for a private mutation, "
        "and still confirmed before it runs.",
    )
    confirm: Text | None = Field(
        default=None,
        description="The confirmation's headline and its button in the person's words, e.g. `Save {count} verdicts`; "
        "`{name}` stands for what the person typed into the input `name`. Default: the first line of the "
        "operation's docstring as the headline, *Run it* as the button.",
    )
    confirm_detail: Text | None = Field(
        default=None,
        description="One line under the headline, e.g. `Your verdicts go to the shared sheet.`; may use `{name}` "
        "like `confirm`. Default: the first line of the operation's docstring, when `confirm` is set.",
    )
    show_command: bool = Field(
        default=True,
        description="Whether the confirmation shows the exact `hz` command; false folds it and every long value "
        "behind *Show details*, so the dialog asks in words and the inputs stay out of sight.",
    )
    call: OperationCall | None = Field(
        default=None, description="Filled in by `system.ui`; whatever a plugin sets here is replaced."
    )

    @model_validator(mode="after")
    def _placeholders_name_inputs(self) -> Self:
        """`{name}` in the confirmation's words names one of the action's inputs; any other brace is refused.

        Raises:
            ValueError: If a brace is no placeholder, or a placeholder names no input of the action.
        """
        for field in ("confirm", "confirm_detail"):
            words = getattr(self, field) or ""
            names = PLACEHOLDER.findall(words)
            if "{" in PLACEHOLDER.sub("", words) or "}" in PLACEHOLDER.sub("", words):
                msg = f"{field}: write a placeholder as {{name}} of an input, e.g. {{count}}"
                raise ValueError(msg)
            if unknown := sorted(set(names) - set(self.inputs)):
                msg = f"{field}: {{{unknown[0]}}} names no input of this action"
                raise ValueError(msg)
        return self


@_published_data
class RunCommand(_Data):
    """Open the terminal with an `hz` command."""

    kind: Literal["command"] = Field(default="command", description="Open the terminal with an `hz` command.")
    command: Annotated[str, AfterValidator(_command)] = Field(description="e.g. `hz clock`.")
    runs: bool = Field(
        default=False,
        description="Filled in by `system.ui`: whether it names a read-only operation, so the terminal may press "
        "Enter; otherwise the person does.",
    )


Effect = Annotated[Navigate | OpenUrl | RunOperation | RunCommand, Field(discriminator="kind")]
"""What a click does: exactly one of navigate, open, operation and command."""


for _function in (link_problem, _https_problem, _link, _url, _path, _zone, _command):
    _function.__module__ = "heinzel.kernel.look._contributions"

__all__ += [
    "COMMAND",
    "IN_APP_PATH",
    "MAX_COMMAND",
    "PLACEHOLDER",
    "_QUERY",
    "_SEGMENT",
    "_UNSAFE",
    "Effect",
    "Link",
    "Navigate",
    "OpenUrl",
    "OperationCall",
    "RunCommand",
    "RunOperation",
    "Scalar",
    "_command",
    "_https_problem",
    "_link",
    "_path",
    "_published_data",
    "_url",
    "_zone",
    "link_problem",
]
