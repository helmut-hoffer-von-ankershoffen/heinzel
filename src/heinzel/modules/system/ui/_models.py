"""What `hz system ui` lists: each contribution with its value or the problem that keeps it from showing (ADR 0056)."""

from typing import ClassVar, Literal

from pydantic import Field

from heinzel import About, Icon, ModuleSettings, Navigate, NavSettings, Slot, StatusItem, Widget, WidgetView
from heinzel.kernel import Badge, Effect, OperationCall, ViewSlot
from heinzel.spec._model import BaseModel

Kind = Literal["status", "action", "widget"]


class SaveOnClick(BaseModel):
    """One plugin's choice about saving on click (ADR 0186): whether it is on, and the actions the person allowed."""

    on: bool = Field(default=True, description="False: every action of the plugin asks in a dialog again.")
    allowed: list[str] = Field(
        default_factory=list[str],
        description="The actions that save on click, each as module and operation joined by a colon; any other one "
        "asks once first.",
    )


class UiSettings(ModuleSettings):
    """Where each contribution shows: the `[system.ui]` table, written by `hz system ui show` and `hide`.

    User scope: a project `hz.toml` can't set it, because a repository someone else controls must not decide what a
    person's app shows.
    """

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {"contributions", "views", "audio_visualizer", "save_on_click"}
    )

    contributions: dict[str, dict[Slot, bool]] = Field(
        default_factory=dict[str, dict[Slot, bool]],
        title="What the app shows",
        description="Which status items, actions and widgets show in which place of the app; anything you leave out "
        "keeps the place its module chose.",
        json_schema_extra={"x-expert": True},
    )
    views: dict[str, str] = Field(
        default_factory=dict[str, str],
        title="Chosen card views",
        description="Which view each Today card with several views shows, as you last left it.",
        json_schema_extra={"x-expert": True, "x-hidden": True, "x-live": True},  # the card is its control
    )
    save_on_click: dict[str, SaveOnClick] = Field(
        default_factory=dict[str, SaveOnClick],
        title="Save on click",
        description="Per plugin, whether the actions it marks as small private writes save when you click them, and "
        "which ones you allowed; set it on the plugin's page in Settings.",
        json_schema_extra={"x-expert": True, "x-hidden": True, "x-live": True},  # the plugin's page is its control
    )
    audio_visualizer: bool = Field(
        default=True,
        title="Audio visualizer",
        description="Show the audio visualizer at the right edge of the app. On by default; the sounds Heinzel plays "
        "itself need no permission, and nothing is captured from other audio until you share a tab or use "
        "the microphone. Styles are chosen in Appearance.",
    )


MenuBarSize = Literal["small", "medium", "wide"]
"""The room a widget asks in the menu bar window, as `Size` in the contribution contract."""


class Entry(BaseModel):
    """A contribution as the app sees it: where it comes from, where it sits, how often to ask again."""

    id: str = Field(description="`<module>:<name>`, what `--item` takes, e.g. `clock:primary-zone`.")
    module: str = Field(description="The qualified name of the contributing module, e.g. `clock`.")
    plugin: str | None = Field(description="The plugin it comes with, e.g. `heinzel-clock`; none for a built-in.")
    order: int = Field(description="Where it sits among its kind, 0 first; ties go by id.")
    refresh: int = Field(description="How often to ask again, in seconds.")
    slots: dict[Slot, bool] = Field(
        description="Each slot it may show in, and whether it does: what the app filters by."
    )
    problem: str | None = Field(
        default=None, description="Why it shows nothing: its source failed, or the declaration can't work."
    )


class StatusEntry(Entry):
    """A status item, or the problem that keeps it from showing."""

    item: StatusItem | None = Field(default=None, description="What to show; none when there is nothing to show.")


class ActionEntry(Entry):
    """An action: a labelled icon button with one effect and maybe a badge."""

    label: str = Field(description="Its accessible name and tooltip.")
    icon: Icon = Field(description="The icon the app shows.")
    icon_src: str | None = Field(default=None, description="The plugin's own icon, drawn instead of `icon`.")
    effect: Effect | None = Field(default=None, description="What a click does; none when it can't work (`problem`).")
    badge: Badge | None = Field(default=None, description="A count (0 shows none) or up to four characters.")
    badge_label: str | None = Field(default=None, description="What the badge measures, without its current value.")


class WidgetEntry(Entry):
    """A widget, or the problem that keeps it from showing."""

    widget: Widget | None = Field(
        default=None, description="What to show, the first view of a card with several; none when there is nothing."
    )
    views: list[WidgetView] | None = Field(
        default=None, description="Every view of a card with several, the first one's widget being `widget`."
    )
    selected: str | None = Field(default=None, description="The `id` of the view the person last chose.")
    menu_bar: MenuBarSize | None = Field(
        default=None, description="The room it asks in the Mac's menu bar window; none: not offered there."
    )
    title: str = Field(default="", description="What people know it by: its own title, else its name in words.")
    detail: Navigate | None = Field(
        default=None,
        description="The page the card's Open button goes to; none: no Open button. A view's own `detail` wins.",
    )


class ContributionInfo(BaseModel):
    """A contribution as Settings lists it: where it may show and whether it does, without running it."""

    id: str = Field(description="`<module>:<name>`, e.g. `clock:primary-zone`.")
    module: str = Field(description="The qualified name of the contributing module, e.g. `clock`.")
    kind: Kind = Field(description="A status item, a header action or a widget.")
    title: str = Field(description="What people know it by: the action's label, or its name in words.")
    slots: dict[Slot, bool] = Field(description="Each slot it may show in, and whether it does now.")
    defaults: dict[Slot, bool] = Field(description="Each slot and whether it shows there unless the person decides.")
    replaces: list[str] = Field(
        default_factory=list[str],
        description="Ids of earlier widgets this one took over, e.g. `weather:forecast-today`; their choices are its.",
    )
    detail: Navigate | None = Field(
        default=None, description="A widget's detail page, which its card's Open button goes to; none: no Open button."
    )


class NavEntry(BaseModel):
    """Checked navigation metadata from one active provider, without running an operation."""

    id: str = Field(
        description="Stable `<qualified-module>:<name>` identity; legacy Settings use reserved `:@settings`."
    )
    module: str = Field(description="The qualified module that declared this entry.")
    declared: bool = Field(description="True for an explicit NavLet; false for generic legacy Settings metadata.")
    plugin: str | None = Field(description="Its distribution, or none for a built-in provider.")
    title: str = Field(description="The provider's checked display title.")
    icon: Icon = Field(description="The provider's checked semantic icon.")
    icon_src: str | None = Field(default=None, description="The plugin's own icon, drawn instead of `icon`.")
    order: int = Field(description="Display order; ties are sorted by stable id.")
    settings: NavSettings | None = Field(default=None, description="Owned Settings prefixes and their group.")
    sidebar: Effect | None = Field(
        default=None, description="The canonical sidebar effect; no new route is registered."
    )
    waiting_label: str | None = Field(
        default=None,
        description="What the small number on the sidebar entry counts, e.g. `to read`; none when it has no number. "
        "The numbers themselves are read on their own (`waiting`).",
    )
    problem: str | None = Field(default=None, description="Why this declaration has no executable target.")


class Waiting(BaseModel):
    """How many things wait for the person behind one sidebar entry, counted from what its plugin keeps."""

    id: str = Field(description="The navigation entry, `<qualified-module>:<name>`.")
    count: int | None = Field(default=None, ge=0, description="How many; none when nothing is known (`problem`).")
    problem: str | None = Field(default=None, description="Why there is no number: its source failed or can't work.")


class ViewEntry(BaseModel):
    """One active module's checked local view and read-only data source."""

    id: str = Field(description="Stable qualified module and view name.")
    module: str = Field(description="Qualified name of the declaring module.")
    plugin: str | None = Field(description="Owning distribution, or none for a built-in module.")
    title: str = Field(description="Accessible display title supplied by the module.")
    icon_src: str | None = Field(default=None, description="The plugin's own icon for the view's tab.")
    fallback: str = Field(description="Useful text shown when the view is unavailable.")
    slot: ViewSlot = Field(description="The host surface requested by this declaration.")
    order: int = Field(description="Lower order precedes higher order; identity breaks ties.")
    refresh: int = Field(description="Seconds between reads of the source operation.")
    abi: int = Field(description="Required version of the view SDK ABI.")
    section: str | None = Field(description="Owned Settings section, when applicable.")
    route: str | None = Field(description="Fixed local path requested by a page view.")
    bundle: str | None = Field(description="Local immutable module URL, or none if unavailable.")
    styles: list[str] = Field(description="Local stylesheets verified as part of the same bundle.")
    actions: dict[str, Effect] = Field(
        description="Named, resolved effects the view may request through the host gate."
    )
    source: OperationCall | None = Field(description="Validated read-only source call; none for an unusable view.")
    problem: str | None = Field(description="Diagnostic explaining why this view cannot execute.")
    about: About | None = Field(default=None, description="Where the page's numbers come from, behind a small (i).")


class ClickAction(BaseModel):
    """An action a plugin marks as saving on click, and whether it does for this person now."""

    id: str = Field(description="`<module>:<operation>`, e.g. `example:save-note`.")
    title: str = Field(description="What it does: the first line of the operation's docstring.")
    command: str = Field(description="The command it runs, e.g. `hz example save-note`.")
    saves: bool = Field(description="True: it saves on your click. False: it asks first (once, or always when off).")


class ClickSaving(BaseModel):
    """One plugin's actions that may save on click, and the person's switch for them (ADR 0186)."""

    plugin: str = Field(description="The plugin, e.g. `heinzel-example`; `hz` for a built-in module.")
    on: bool = Field(description="Whether saving on click is on for this plugin; off, every action asks again.")
    actions: list[ClickAction] = Field(description="Each action it marks as saving on click.")
