"""Contributions: the items, details and widgets a contribution view returns, as data (ADR 0056).

`heinzel.kernel.look._contributions` stays the published path: every class and function here keeps it as its
`__module__`, and a process that holds a class there keeps
its own after a wheel swap.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BeforeValidator, Field, StrictBool, StrictInt, model_validator

from heinzel.spec._contributions import (
    ABOUT,
    MAX_ACTIONS,
    MAX_BADGE,
    MAX_ITEM_ACTIONS,
    MAX_ITEMS,
    MAX_LONG_TEXT,
    MAX_VIEWS,
    ORDER_DEFAULT,
    ORDER_MAX,
    ORDER_MIN,
    About,
    Accessory,
    Body,
    ChartWidget,
    GraphicWidget,
    Icon,
    JsonArgument,
    Link,
    MetricWidget,
    Navigate,
    PaneLine,
    ProgressWidget,
    Size,
    StatusMeter,
    Text,
    Tone,
    _Data,
    _long_text,
    _one_line,
    _published_data,
    _zone,
)
from heinzel.spec._effects import Effect, RunOperation
from heinzel.spec._lets import NAME_PATTERN

MAX_ICON_NAME = 64
MAX_NOTES = 16
MAX_NOTE = 800
PluginIconName = Annotated[str, Field(pattern=NAME_PATTERN.pattern, max_length=MAX_ICON_NAME)]
"""The name of an icon the plugin ships as `<package>/icons/<name>.svg`."""
OWN_ICON = (
    "An icon of the plugin's own, `<package>/icons/<name>.svg`, drawn instead of `icon` wherever the app can show it."
)
ICON_SRC = "Set by the host only: where the app loads `plugin_icon` from; none when the file can't be used."


@_published_data
class NavSettings(_Data):
    """The module-owned Settings sections a navigation entry groups under an existing heading."""

    sections: tuple[Annotated[str, Field(pattern=r"^[a-z](?:-?[a-z0-9])*(?:\.[a-z](?:-?[a-z0-9])*)*$")], ...] = Field(
        min_length=1, max_length=8, description="Qualified module prefixes owned by this provider."
    )
    group: Literal["preferences", "customize", "organisation", "computer"] = Field(
        default="preferences", description="The existing Settings heading under which the entry appears."
    )

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len(set(self.sections)) != len(self.sections):
            msg = "Navigation settings sections must be unique"
            raise ValueError(msg)
        return self


@_published_data
class _NavData(_Data):
    name: Annotated[str, Field(pattern=NAME_PATTERN.pattern, max_length=64)]
    title: Text
    icon: Icon
    plugin_icon: PluginIconName | None = None
    order: Annotated[int, Field(ge=ORDER_MIN, le=ORDER_MAX, strict=True)] = ORDER_DEFAULT
    settings: NavSettings | None = None
    sidebar: Effect | None = None

    @model_validator(mode="after")
    def _target(self) -> Self:
        if self.settings is None and self.sidebar is None:
            msg = "A navigation entry needs Settings sections or a sidebar effect"
            raise ValueError(msg)
        return self


@_published_data
class WidgetAction(_Data):
    """A button of a widget."""

    label: Text = Field(description="What the button says.")
    icon: Icon | None = Field(default=None, description="An icon before the label.")
    effect: Effect = Field(description="What a click does.")


@_published_data
class LiveClock(_Data):
    """The time now in a zone, ticking in the app."""

    kind: Literal["clock"] = Field(default="clock", description="The time now in `zone`.")
    zone: Annotated[str, AfterValidator(_zone)] = Field(description="An IANA time zone, e.g. Europe/Berlin.")


@_published_data
class LiveTime(_Data):
    """A moment, shown as a local time in the person's locale."""

    kind: Literal["time"] = Field(default="time", description="`at` as a local time.")
    at: AwareDatetime = Field(description="The moment, with its offset.")


@_published_data
class LiveUntil(_Data):
    """A moment, shown relative to now: "in 12 min", "now", or its time when it isn't today."""

    kind: Literal["until"] = Field(default="until", description="`at` relative to now.")
    at: AwareDatetime = Field(description="The moment, with its offset.")


Live = Annotated[LiveClock | LiveTime | LiveUntil, Field(discriminator="kind")]


@_published_data
class DetailLine(_Data):
    """A line of an item's detail, shown on hover or focus."""

    text: Text = Field(description="One line, e.g. `New York 08:00, at work`.")
    tone: Tone = Field(default="neutral", description="`ok` shows it as good, `warn` and `bad` as needing attention.")
    live: Live | None = Field(default=None, description="Optional live value rendered after the text.")
    secondary: Text | None = Field(default=None, description="Optional supporting text.")
    badge: Text | None = Field(default=None, description="Optional short designation shown beside the label.")
    tooltip: Body | None = Field(default=None, description="Optional accessible explanation.")
    icon: Icon | None = Field(default=None, description="Optional semantic state icon, before the text in its tone.")
    plugin_icon: PluginIconName | None = Field(default=None, description=OWN_ICON)
    icon_src: str | None = Field(default=None, description=ICON_SRC)
    effect: Effect | None = Field(
        default=None, description="What a press on the line does, by keyboard too; without one the line only says it."
    )


@_published_data
class ToggleControl(_Data):
    """A provider-owned toggle whose deliberate change authorizes exactly one server-resolved operation."""

    label: Text = Field(description="The action the person enables or disables.")
    checked: StrictBool = Field(description="Actual verified state, never an optimistic requested value.")
    requested: StrictBool | None = Field(
        default=None,
        description="The person's choice, which the switch shows; `checked` alone says whether it is live.",
    )
    enable: RunOperation = Field(description="The declaring module's operation that enables the feature.")
    disable: RunOperation = Field(description="The declaring module's operation that disables the feature.")
    url: Link | None = Field(default=None, description="Optional nonsecret link shown alongside the toggle.")
    apply_settings: dict[
        Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$", max_length=200)], JsonArgument
    ] = Field(
        default_factory=dict,
        max_length=16,
        description="Loaded settings that must match after the existing restart/apply flow, keyed as section.key. "
        "These are verification expectations, never permission to edit arbitrary settings.",
    )
    status: PaneLine | None = Field(
        default=None,
        description="The provider's one short status line, e.g. `Turning on…`; the host shows its own when absent.",
    )
    problem: PaneLine | None = Field(
        default=None,
        description="One short cause the person can fix, e.g. `Sign in to Tailscale, then try again.`; "
        "its presence offers Try again.",
    )
    explanation: Body | None = Field(
        default=None, description="The longer explanation, shown only on demand under Details."
    )
    sign_in_url: Link | None = Field(
        default=None,
        description="Computed by the host only: a ready URL whose exact origin is explicitly allowed. "
        "Copying a sign-in fragment still requires a separate owner gesture and an active session or device "
        "credential.",
    )


@_published_data
class StatusItem(_Data):
    """A short item of the status bar: text, an optional live time after it, detail on hover, a click."""

    text: Text = Field(description="What it says, one line, e.g. `Standup until`.")
    meters: list[StatusMeter] = Field(
        default_factory=list[StatusMeter], max_length=8, description="Up to eight compact, labelled percentage meters."
    )
    presentation: Literal["icon", "text", "value", "ticker"] = Field(
        default="icon", description="Generic rendering style."
    )
    footer_priority: Annotated[StrictInt, Field(ge=0, le=1000)] = Field(
        default=40,
        description="Retention priority in a crowded footer, from 0 to 1000; higher values move to overflow later.",
    )
    segments: list[DetailLine] = Field(
        default_factory=list[DetailLine], max_length=64, description="Ordered live ticker segments."
    )
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    icon: Icon | None = Field(default=None, description="An icon before the text.")
    plugin_icon: PluginIconName | None = Field(default=None, description=OWN_ICON)
    icon_src: str | None = Field(default=None, description=ICON_SRC)
    live: Live | None = Field(default=None, description="A time the app renders after `text` and keeps current.")
    detail: list[DetailLine] = Field(
        default_factory=list[DetailLine], max_length=64, description="Up to 64 detail lines shown on hover."
    )
    effect: Effect | None = Field(default=None, description="What a click does.")
    toggle: ToggleControl | None = Field(
        default=None, description="Optional explicit service control inside its popover."
    )
    actions: list[WidgetAction] = Field(
        default_factory=list[WidgetAction],
        max_length=MAX_ITEM_ACTIONS,
        description="Up to four buttons shown with the detail, e.g. Install and Logs.",
    )
    about: About | None = Field(default=None, description=ABOUT)


def _badge(value: object) -> object:
    if isinstance(value, bool):
        msg = "a badge is a count or a short text, not a boolean"
        raise ValueError(msg)  # noqa: TRY004 - pydantic reports ValueError
    if isinstance(value, int):
        if value < 0:
            msg = f"a badge counts from 0, not {value}"
            raise ValueError(msg)
        return value
    return _one_line(value)


Badge = Annotated[StrictInt | Annotated[str, Field(min_length=1, max_length=MAX_BADGE)], BeforeValidator(_badge)]
"""A count (0 shows none) or at most 4 characters."""


type Cloth = Literal["green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose", "red", "brown", "black"]


def _nothing(value: object) -> bool:
    """A part nobody chose is left out, so a look from before there was one reads and hashes unchanged."""
    return value is None


@_published_data
class HeinzelLook(_Data):
    """How a Heinzel looks, as the app draws it: the same choices as its own appearance, never a picture's address."""

    age: Literal["baby", "young", "grown", "old"] = Field(default="grown", description="Its age.")
    beard: Literal["none", "short", "medium", "long"] | None = Field(
        default=None, description="Its beard; none leaves it to the age."
    )
    hat: Literal["red", "rust", "ochre", "green", "teal", "blue", "purple", "slate"] | None = Field(
        default=None, description="The colour of its hat; none leaves it to the theme."
    )
    shirt: Literal["green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose"] | None = Field(
        default=None, description="The colour of its shirt; none leaves it to the theme."
    )
    build: Literal["slim", "regular", "round"] = Field(default="regular", description="Its body shape.")
    hat_kind: Literal["pointed", "bobble", "cap", "straw", "top-hat", "none"] | None = Field(
        default=None, exclude_if=_nothing, description="The kind of its hat; none leaves the pointed one."
    )
    hair: Literal["blond", "ginger", "brown", "black", "grey", "white"] | None = Field(
        default=None, exclude_if=_nothing, description="The colour of its hair and beard; none leaves it to the age."
    )
    hair_style: Literal["short", "long", "curls", "braids"] | None = Field(
        default=None, exclude_if=_nothing, description="How its hair is worn; none is short."
    )
    pattern: Literal["plain", "stripes", "dots", "checks"] | None = Field(
        default=None, exclude_if=_nothing, description="The pattern of its shirt; none is plain."
    )
    trousers: Cloth | None = Field(
        default=None, exclude_if=_nothing, description="The colour of its trousers; none is brown."
    )
    boots: Cloth | None = Field(
        default=None, exclude_if=_nothing, description="The colour of its boots; none is brown."
    )
    accessories: list[Accessory] = Field(
        default_factory=list[Accessory], max_length=5, description="What it wears or carries."
    )


@_published_data
class WidgetHeinzel(_Data):
    """The Heinzel a card is from: its picture and name stand on the card, and a press on them opens its chat."""

    session_id: Annotated[str, Field(pattern=r"^hz-[0-9A-HJKMNP-TV-Z]{26}$")] = Field(description="Whose chat opens.")
    name: Text = Field(description="Its name, e.g. `Helga`.")
    look: HeinzelLook = Field(default_factory=HeinzelLook, description="How it looks.")


@_published_data
class TextWidget(_Data):
    """A text shown whole: a report, or a post that waits for a yes. The card is as high as the text needs."""

    kind: Literal["text"] = Field(default="text", description="A whole text.")
    title: Text = Field(description="Its title, one line, e.g. `Morning brief`.")
    notes: list[Annotated[str, BeforeValidator(_one_line), Field(min_length=1, max_length=MAX_NOTE)]] = Field(
        default_factory=list[str],
        max_length=MAX_NOTES,
        description="Plain lines before the text, never read as Markdown and never folded away: what to know about the "
        "text, such as what it is missing.",
    )
    text: Annotated[str, BeforeValidator(_long_text), Field(max_length=MAX_LONG_TEXT)] = Field(
        default="",
        description="Up to 4,000 characters of small Markdown: paragraphs, bold, lists and links. Pictures and HTML "
        "are left out. It may be empty when `notes` say why.",
    )
    made_at: LiveTime | None = Field(default=None, description="When the text was made; the card says it in words.")
    heinzel: WidgetHeinzel | None = Field(default=None, description="The Heinzel that wrote it.")
    actions: list[WidgetAction] = Field(
        default_factory=list[WidgetAction], max_length=MAX_ACTIONS, description="Up to three buttons."
    )

    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")
    about: About | None = Field(default=None, description=ABOUT)

    @model_validator(mode="after")
    def says_something(self) -> "TextWidget":
        """A card says something.

        Raises:
            ValueError: If it has neither a text nor a note.
        """
        if not self.text and not self.notes:
            msg = "A text card needs a text, or a note that says why there is none"
            raise ValueError(msg)
        return self


@_published_data
class CardWidget(_Data):
    """A card: a title, a short body and up to three buttons."""

    kind: Literal["card"] = Field(default="card", description="A card.")
    title: Text = Field(description="Its title, one line.")
    body: Body | None = Field(default=None, description="Up to 280 characters under the title.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    icon: Icon | None = Field(default=None, description="An icon beside the title.")
    actions: list[WidgetAction] = Field(
        default_factory=list[WidgetAction], max_length=MAX_ACTIONS, description="Up to three buttons."
    )
    whole: TextWidget | None = Field(
        default=None,
        description="Set by the host only: the `TextWidget` this card stands for, drawn instead of it. An app that "
        "doesn't know the kind shows the card, with the start of the text.",
    )

    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")
    about: About | None = Field(default=None, description=ABOUT)


@_published_data
class ListEntry(_Data):
    """A line of a list widget."""

    text: Text = Field(description="The line, e.g. `Review the Acme roadmap`.")
    detail: Text | None = Field(default=None, description="A second, quieter line.")
    tone: Tone = Field(default="neutral", description="How it reads: neutral, ok, warn or bad.")
    effect: Effect | None = Field(default=None, description="What a click does.")
    live: Live | None = Field(default=None, description="A time the app renders after `text` and keeps current.")


@_published_data
class ListWidget(_Data):
    """A titled list of up to eight lines."""

    kind: Literal["list"] = Field(default="list", description="A list.")
    title: Text = Field(description="Its title, one line.")
    items: list[ListEntry] = Field(max_length=MAX_ITEMS, description="Up to eight lines.")

    size: Size | None = Field(default=None, description="Room in the Today grid; each kind has a default.")
    about: About | None = Field(default=None, description=ABOUT)


Widget = Annotated[
    CardWidget | TextWidget | ListWidget | MetricWidget | ProgressWidget | GraphicWidget | ChartWidget,
    Field(discriminator="kind"),
]
"""What a widget shows: a card, a whole text, a list, a metric, progress, a graphic or a chart."""


@_published_data
class WidgetView(_Data):
    """One view of a widget card: a widget with a name for its dot."""

    id: Annotated[str, Field(pattern=NAME_PATTERN.pattern, max_length=32)] = Field(
        description="Stable name of the view, e.g. `cores`; the person's choice is remembered by it."
    )
    label: Text = Field(description="What the view is called, e.g. `Cores, last hour`.")
    widget: Widget = Field(description="What it shows.")
    detail: Navigate | None = Field(
        default=None,
        description="The page this view opens from the card's Open button, when it differs from the widget's "
        '`detail`, e.g. `Navigate(path="/doctor/activity")`.',
    )


@_published_data
class WidgetViews(_Data):
    """Several views of one widget card, which the person flips between; the first is what older apps show."""

    views: list[WidgetView] = Field(min_length=1, max_length=MAX_VIEWS, description="Left to right; each id once.")

    @model_validator(mode="after")
    def _ids_distinct(self) -> Self:
        if len({view.id for view in self.views}) != len(self.views):
            msg = "views needs a distinct `id` for every view"
            raise ValueError(msg)
        return self


View = Callable[[Any], Any]
"""A pure function of the source operation's result."""


_badge.__module__ = "heinzel.kernel.look._contributions"

__all__ = [
    "Badge",
    "CardWidget",
    "DetailLine",
    "HeinzelLook",
    "ListEntry",
    "ListWidget",
    "Live",
    "LiveClock",
    "LiveTime",
    "LiveUntil",
    "NavSettings",
    "StatusItem",
    "TextWidget",
    "ToggleControl",
    "View",
    "Widget",
    "WidgetAction",
    "WidgetHeinzel",
    "WidgetView",
    "WidgetViews",
    "_NavData",
    "_badge",
]
