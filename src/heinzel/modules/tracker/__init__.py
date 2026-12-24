"""The work items in your own tracker: see what changed, look at one, file one, add a note.

Core knows no tracker: they are read and written through whatever plugin provides `tracker` (ADR 0141), and only in the
projects your settings name. Your Heinzel asks you once before it reads them, and proposes every change (ADR 0193).
"""

__lazy_modules__ = ["heinzel.modules.tracker._service"]

from datetime import UTC, datetime
from inspect import signature
from typing import Annotated, Literal, TypedDict

from pydantic import Field
from rich.console import RenderableType

from heinzel import CurrentUser, Module, Tracker
from heinzel.modules.tracker._models import (
    MAX_DAYS,
    TEXT_LENGTH,
    TITLE_LENGTH,
    Kind,
    TrackerSettings,
    Which,
    WorkItem,
    WorkItems,
)
from heinzel.modules.tracker._service import chosen, file_item, find_item, list_items

HEADS = {"cli", "mcp-stdio", "web"}

module = Module("tracker", "The work items in your own tracker: see, file and note them.")
module.settings(TrackerSettings)


class _Kind(TypedDict, total=False):
    data: Literal["work-items"]


class _Contained(TypedDict, total=False):
    contained: bool


# An older hz that updates itself loads this new file while its own `operation`, still in memory, knows neither name.
_KNOWN = signature(module.operation).parameters
WORK_ITEMS: _Kind = {"data": "work-items"} if "data" in _KNOWN else {}
STAYS_HERE: _Contained = {"contained": True} if "contained" in _KNOWN else {}
"""The arguments of a read choose among what hz has: neither a project nor a key reaches the tracker unchecked."""

Project = Annotated[
    str | None,
    Field(max_length=200, description="One of the projects in your settings; left out, a read looks in all of them."),
]
Key = Annotated[str, Field(min_length=1, max_length=200, description="The work item's key, e.g. `APP-123`.")]


def render_items(result: WorkItems) -> RenderableType:
    """One row per work item, then what is missing."""
    from heinzel.modules.tracker import _render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return _render.render_items(result)


def render_item(result: WorkItem) -> RenderableType:
    """One work item, a line for each thing the tracker says."""
    from heinzel.modules.tracker import _render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return _render.render_item(result)


@module.operation(
    name="list",
    private=True,
    heads=HEADS,
    requires=["tracker:read"],
    optional=True,
    **WORK_ITEMS,
    **STAYS_HERE,
    render=render_items,
)
def list_(  # noqa: PLR0913, PLR0917 - the injected lets, then what to look at
    tracker: Tracker,
    settings: TrackerSettings,
    which: Annotated[Which, Field(description="Open ones, closed ones, or all.")] = "open",
    project: Project = None,
    days: Annotated[int, Field(ge=1, le=MAX_DAYS, description="Only what changed within this many days.")] = 90,
    limit: Annotated[int, Field(ge=1, le=200, description="At most this many, the one that changed last first.")] = 50,
) -> WorkItems:
    """Show your work items: what is open, who works on it and how it stands."""
    return list_items(tracker, chosen(settings.projects, project), which, days, limit, datetime.now(UTC))


@module.operation(
    private=True,
    heads=HEADS,
    requires=["tracker:read"],
    optional=True,
    **WORK_ITEMS,
    **STAYS_HERE,
    render=render_item,
)
def show(tracker: Tracker, settings: TrackerSettings, key: Key) -> WorkItem:
    """Show one work item: how it stands, who works on it, and where to open it."""
    return find_item(tracker, chosen(settings.projects, None), key, datetime.now(UTC))


@module.operation(
    read_only=False,
    private=True,
    heads=HEADS,
    agents="approve",
    requires=["tracker:write"],
    **WORK_ITEMS,
    render=render_item,
)
def file(  # noqa: PLR0913, PLR0917 - the injected lets, then the work item's parts
    tracker: Tracker,
    user: CurrentUser,
    settings: TrackerSettings,
    title: Annotated[str, Field(min_length=1, max_length=TITLE_LENGTH, description="What it is about, in one line.")],
    text: Annotated[
        str, Field(max_length=TEXT_LENGTH, description="What should happen, or what is broken and how to see it.")
    ] = "",
    kind: Annotated[Kind, Field(description="A task, a wish, or a bug: something that is broken.")] = "task",
    project: Annotated[
        str | None,
        Field(
            max_length=200,
            description="One of the projects in your settings; the first one if left out.",
            json_schema_extra={"x-from-setting": "projects"},
        ),
    ] = None,
) -> WorkItem:
    """File a work item in your tracker, in your name; it gets the label `from-hz` and its kind.

    Raises:
        HeinzelError: If your settings don't name the project, or the tracker refused it.
    """
    actor = user.context().principal.id
    return file_item(tracker, chosen(settings.projects, project)[0], kind, title, text, actor)


@module.operation(
    read_only=False,
    private=True,
    heads=HEADS,
    agents="approve",
    requires=["tracker:read,write"],
    **WORK_ITEMS,
    render=render_item,
)
def note(
    tracker: Tracker,
    user: CurrentUser,
    settings: TrackerSettings,
    key: Key,
    text: Annotated[str, Field(min_length=1, max_length=TEXT_LENGTH, description="What the note says.")],
) -> WorkItem:
    """Add a note to a work item in your tracker, in your name.

    Raises:
        HeinzelError: If none of your projects has the work item, or the tracker refused the note.
    """
    found = find_item(tracker, chosen(settings.projects, None), key, datetime.now(UTC))
    return WorkItem.of(tracker.note(key, text, user.context().principal.id), found.project)


__all__ = ["TrackerSettings", "WorkItem", "WorkItems", "module"]
