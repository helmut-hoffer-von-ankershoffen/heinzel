"""The ui module of system: what modules contribute to the web app that `hz ui serve` serves (ADR 0056).

Modules add status items (`module.status`), header actions (`module.action`) and Today widgets (`module.widget`) as
data: pure views over their own read-only operations, in closed shapes the app renders itself. These operations list
them with their values, so the CLI and agents see what the app shows; the app asks for each by `--item` at its own
refresh, so one slow or failing contribution never holds up the rest.
"""

__lazy_modules__ = ["heinzel.modules.system.ui._about"]

from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import Field
from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import (
    CardWidget,
    ChartWidget,
    Check,
    GraphicWidget,
    ListWidget,
    LiveClock,
    LiveTime,
    LiveUntil,
    MetricWidget,
    Module,
    Navigate,
    OpenUrl,
    ProgressWidget,
    RunCommand,
    RunOperation,
    Status,
    StatusItem,
)
from heinzel import Slot as Place
from heinzel.kernel import Effect
from heinzel.modules.system.ui._about import lines_of
from heinzel.modules.system.ui._models import (
    ActionEntry,
    ClickSaving,
    ContributionInfo,
    Entry,
    NavEntry,
    StatusEntry,
    UiSettings,
    ViewEntry,
    Waiting,
    WidgetEntry,
)
from heinzel.modules.system.ui._service import UiService

module = Module("ui", "List what modules add to the web app: status items, header actions and Today widgets.")
module.settings(UiSettings)
module.service(UiService)

# What a contribution shows can be as private as its source (a meeting, a profile): the CLI, MCP and the web head,
# behind its token, get it; the unauthenticated REST head doesn't.
HEADS = {"cli", "mcp", "web"}
Item = Annotated[str | None, Field(description="Only this one, by id (`<module>:<name>`), e.g. `clock:primary-zone`.")]


def _status_text(item: StatusItem) -> str:
    live = item.live
    when = ""
    if isinstance(live, LiveClock):
        when = f"(now in {live.zone})"
    elif isinstance(live, LiveTime | LiveUntil):
        when = live.at.strftime("%a %H:%M")
    return " ".join(part for part in (item.text, when) if part)


def _table[E: Entry](
    entries: list[E],
    shows: Callable[[E], str],
    extra: tuple[str, Callable[[E], str]] | None = None,
    about: Callable[[E], list[str]] = lambda _entry: [],
) -> RenderableType:
    if not entries:
        return Text("Nothing is contributed; plugins add items with module.status, module.action and module.widget.")
    table = Table(box=None, pad_edge=False)
    for column in ("Id", "Shows", "Every", *((extra[0],) if extra else ())):
        table.add_column(column, overflow="fold")
    for entry in entries:
        shown = Text(shows(entry)) if entry.problem is None else Text(entry.problem, style="yellow")
        for line in about(entry):
            shown.append(f"\n{line}", style="dim")
        table.add_row(entry.id, shown, f"{entry.refresh}s", *((extra[1](entry),) if extra else ()))
    return table


def render_status(entries: list[StatusEntry]) -> RenderableType:
    """Each status item as it reads, where its numbers come from, or its problem."""
    return _table(
        entries,
        lambda entry: _status_text(entry.item) if entry.item else "(nothing now)",
        about=lambda entry: lines_of(entry.item),
    )


def _does(effect: Effect | None) -> str:
    if isinstance(effect, Navigate):
        return effect.path
    if isinstance(effect, OpenUrl):
        return effect.url
    if isinstance(effect, RunCommand):
        return effect.command
    if isinstance(effect, RunOperation) and effect.call is not None:
        return effect.call.command
    return ""


def render_actions(entries: list[ActionEntry]) -> RenderableType:
    """Each action's label, what it does and its badge."""

    def shows(entry: ActionEntry) -> str:
        badge = f" [{entry.badge}]" if entry.badge not in {None, 0} else ""
        return f"{entry.label}{badge}: {_does(entry.effect)}"

    return _table(entries, shows)


def _widget_line(widget: object) -> str:
    """One widget as a line: its label and value, or its kind and title."""
    if isinstance(widget, GraphicWidget):
        extra = "; ".join(filter(None, (widget.caption, widget.detail)))
        rows = "; ".join(
            " ".join(
                filter(
                    None,
                    (
                        f"{row.label}:",
                        row.icon_label,
                        row.value,
                        row.detail and f"({row.detail})",
                        f"[{row.timeline.summary}]" if row.timeline else None,
                        f"[{row.spark.summary}]" if row.spark else None,
                    ),
                )
            )
            for row in widget.rows
        )
        return f"{widget.label}: {widget.value}" + (f" ({extra})" if extra else "") + (f" | {rows}" if rows else "")
    if isinstance(widget, MetricWidget):
        return f"{widget.label}: {widget.value}" + (f" ({widget.delta})" if widget.delta else "")
    if isinstance(widget, ProgressWidget):
        return f"{widget.label}: {widget.done}/{widget.total}"
    if isinstance(widget, ChartWidget):
        return f"chart: {widget.title}"
    if isinstance(widget, CardWidget | ListWidget):
        whole = widget.whole if isinstance(widget, CardWidget) else None
        by = f" ({whole.heinzel.name})" if whole and whole.heinzel else ""
        return f"{whole.kind if whole else widget.kind}: {widget.title}{by}"
    return "(nothing now)"


def _entry_line(entry: WidgetEntry) -> str:
    line = _widget_line(entry.widget)
    return f"{line} [views: {', '.join(view.label for view in entry.views)}]" if entry.views else line


def render_widgets(entries: list[WidgetEntry]) -> RenderableType:
    """Each widget's kind and title, where its numbers come from, or its problem; and its size in the menu bar."""
    return _table(
        entries,
        _entry_line,
        ("Menu bar", lambda entry: entry.menu_bar or "-"),
        lambda entry: lines_of(entry.widget, entry.views),
    )


@module.operation(render=render_status, heads=HEADS)
def status(service: UiService, item: Item = None) -> list[StatusEntry]:
    """List the status items modules add to the web app's status bar, with what each shows now.

    Raises:
        HeinzelError: If `item` names no status item.
    """
    return service.status(item)


@module.operation(render=render_actions, heads=HEADS)
def actions(service: UiService, item: Item = None) -> list[ActionEntry]:
    """List the buttons modules add to the web app's header, with what each does and its badge.

    Raises:
        HeinzelError: If `item` names no action.
    """
    return service.actions(item)


@module.operation(render=render_widgets, heads=HEADS)
def widgets(service: UiService, item: Item = None) -> list[WidgetEntry]:
    """List the widgets modules add to the web app's Today screen, with what each shows now.

    Raises:
        HeinzelError: If `item` names no widget.
    """
    return service.widgets(item)


@module.operation(private=True)
def views(service: UiService) -> list[ViewEntry]:
    """List active installed views, their compatible bundles and read-only operation calls."""
    return service.views()


def render_navigation(entries: list[NavEntry]) -> RenderableType:
    """Each provider's destinations and checked semantic icon."""
    if not entries:
        return Text("No active module declares navigation or Settings.")
    table = Table(box=None, pad_edge=False)
    for column in ("Id", "Title", "Icon", "Settings", "Sidebar"):
        table.add_column(column, overflow="fold")
    for entry in entries:
        table.add_row(
            entry.id,
            entry.title,
            entry.icon,
            ", ".join(entry.settings.sections) if entry.settings else "",
            entry.problem or _does(entry.sidebar),
        )
    return table


@module.operation(render=render_navigation, private=True)
def navigation(service: UiService) -> list[NavEntry]:
    """List active providers' navigation and owned Settings metadata without running their operations."""
    return service.navigation()


def render_waiting(entries: list[Waiting]) -> RenderableType:
    """How many things wait behind each sidebar entry that says so."""
    if not entries:
        return Text("No sidebar entry shows a number; a plugin declares one with module.nav(source=..., waiting=...).")
    table = Table(box=None, pad_edge=False)
    for column in ("Id", "Waiting"):
        table.add_column(column, overflow="fold")
    for entry in entries:
        table.add_row(entry.id, entry.problem or str(entry.count or 0))
    return table


@module.operation(render=render_waiting, private=True)
def waiting(service: UiService) -> list[Waiting]:
    """List how many things wait behind each sidebar entry that shows a number, from what the plugins keep."""
    return service.waiting()


def render_listing(found: list[ContributionInfo]) -> RenderableType:
    """Each contribution and where it shows."""
    if not found:
        return Text("Nothing is contributed; plugins add items with module.status, module.action and module.widget.")
    table = Table(box=None, pad_edge=False)
    for column in ("Id", "Kind", "Title", "Shows in"):
        table.add_column(column, overflow="fold")
    for info in found:
        where = ", ".join(f"{slot} {'on' if on else 'off'}" for slot, on in info.slots.items())
        table.add_row(info.id, info.kind, info.title, where)
    return table


Slot = Annotated[
    str | None,
    Field(description="Where: `footer`, `sidebar`, `header` or `today`; needed when it may show in several."),
]
ItemId = Annotated[str, Field(description="The contribution, by id (`<module>:<name>`), e.g. `clock:primary-zone`.")]


@module.operation(name="list", render=render_listing, heads=HEADS)
def list_(service: UiService) -> list[ContributionInfo]:
    """List every contribution to the web app, where it may show and whether it does; nothing runs."""
    return service.listing()


@module.operation(read_only=False, render=render_listing, heads=HEADS, agents="direct")
def show(service: UiService, item: ItemId, slot: Slot = None) -> list[ContributionInfo]:
    """Put a contribution into a slot of the web app, such as the clock into the sidebar.

    Raises:
        HeinzelError: If no contribution has that id, or it can't show in that slot.
    """
    return service.show(item, slot, shown=True)


@module.operation(read_only=False, render=render_listing, heads=HEADS, agents="direct")
def hide(service: UiService, item: ItemId, slot: Slot = None) -> list[ContributionInfo]:
    """Hide a contribution from a slot of the web app, such as the clock from the footer.

    Raises:
        HeinzelError: If no contribution has that id, or it can't show in that slot.
    """
    return service.show(item, slot, shown=False)


ViewId = Annotated[str, Field(description="The view, by its `id` in `hz system ui widgets`, e.g. `cores`.")]


@module.operation(read_only=False, render=render_listing, heads=HEADS, agents="direct")
def select(service: UiService, item: ItemId, view: ViewId) -> list[ContributionInfo]:
    """Choose which view a Today card with several views shows; the web app remembers it the same way.

    Raises:
        HeinzelError: If no widget has that id, or `view` is no view's name.
    """
    return service.select(item, view)


RestoreSlot = Annotated[
    Place,
    Field(description="Where to bring hidden items back: `today` (default), `footer`, `sidebar` or `header`."),
]


# Restore all on every head: one write, so the web app's Restore all can't half-finish.
@module.operation(read_only=False, render=render_listing, heads=HEADS, agents="direct")
def restore(service: UiService, slot: RestoreSlot = "today") -> list[ContributionInfo]:
    """Bring back every contribution you hid from a slot, such as the widgets hidden from Today.

    Hiding only takes a card off the screen: the module behind it keeps running, and its widget comes back here.

    Raises:
        HeinzelError: If the user file's table isn't valid; nothing is overwritten.
    """
    return service.restore(slot)


def render_clicks(found: list[ClickSaving]) -> RenderableType:
    """Each plugin's actions that may save on click, and whether each does."""
    if not found:
        return Text("No plugin marks an action as saving on click.")
    table = Table(box=None, pad_edge=False)
    for column in ("Plugin", "Action", "What it does", "On your click"):
        table.add_column(column, overflow="fold")
    for plugin in found:
        for action in plugin.actions:
            saves = "saves" if action.saves else "asks first" if plugin.on else "asks (off)"
            table.add_row(plugin.plugin, action.id, action.title, saves)
    return table


@module.operation(name="saves-on-click", render=render_clicks, private=True)
def saves_on_click(service: UiService) -> list[ClickSaving]:
    """List the plugin actions that may save on your click, whether each does, and each plugin's switch."""
    return service.clicks.listing()


Plugin = Annotated[str, Field(description="The plugin, e.g. `heinzel-example`; `hz` for a built-in module.")]
OnOff = Annotated[
    Literal["on", "off"],
    Field(description="`on`: its listed actions save on your click. `off`: each asks in a dialog again."),
]
ClickOperation = Annotated[
    str | None,
    Field(description="Allow only this action, as `<module>:<operation>` from `hz system ui saves-on-click`."),
]


# The person's own choice: an agent never turns a dialog into a click (ADR 0162, 0186).
@module.operation(
    name="save-on-click", read_only=False, render=render_clicks, private=True, heads=HEADS, agents="never"
)
def save_on_click(
    service: UiService, plugin: Plugin, state: OnOff, operation: ClickOperation = None
) -> list[ClickSaving]:
    """Turn saving on your click on or off for a plugin's actions, or allow one of them.

    Raises:
        HeinzelError: If the plugin marks no such action, the action isn't one of its, or the user file's table isn't
            valid.
    """
    return service.clicks.write(plugin, on=state == "on", operation=operation)


@module.health
def contributions(service: UiService) -> list[Check]:
    """Every contribution's source and effect can work; a declaration that can't is degraded, naming why."""
    problems = service.problems()
    if not problems:
        return [Check(name="contributions", status=Status.UP, detail="every contribution can work")]
    return [
        Check(
            name=f"contribution {key}",
            status=Status.DEGRADED,
            detail=problem,
            fix="Fix the declaration in its module, or turn the module off: `hz system plugin disable <plugin>`.",
            cause="A plugin adds something to this app that can't work",
        )
        for key, problem in problems
    ]


__all__ = [
    "ActionEntry",
    "ClickSaving",
    "ContributionInfo",
    "NavEntry",
    "StatusEntry",
    "UiService",
    "UiSettings",
    "Waiting",
    "WidgetEntry",
    "module",
]
