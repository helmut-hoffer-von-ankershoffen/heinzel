"""How the CLI shows work items; titles and states come from the tracker and are text, never markup."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel.modules.tracker._models import WorkItem, WorkItems


def _words(state: str) -> str:
    """A state as people read it: `in_progress` is "In progress"."""
    words = state.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def render_items(result: WorkItems) -> RenderableType:
    """One row per work item, then what is missing."""
    notes = [Text(f"{each.project} could not be read: {each.problem}", style="yellow") for each in result.unread]
    if not result.items:
        return Group(*notes, Text(f"Nothing has changed since {result.since.astimezone():%Y-%m-%d}."))
    table = Table("Key", "Work item", "Stands", "Who", "Changed")
    for item in result.items:
        table.add_row(
            Text(item.key),
            Text(item.title),
            Text(_words(item.state), style="green" if item.closed_at else ""),
            Text(item.assignee or ""),
            Text(f"{item.updated_at.astimezone():%Y-%m-%d}"),
        )
    if result.left_out:
        notes.append(Text(f"{result.left_out} more: ask for them with --limit.", style="dim"))
    return Group(table, *notes)


def render_item(item: WorkItem) -> RenderableType:
    """One work item, a line for each thing the tracker says."""
    table = Table.grid(padding=(0, 2))
    facts = {
        "Key": item.key,
        "Title": item.title,
        "Project": item.project,
        "Stands": _words(item.state),
        "Who": item.assignee,
        "Asked for by": item.reporter,
        "Labels": ", ".join(item.labels),
        "Changed": f"{item.updated_at.astimezone():%Y-%m-%d %H:%M}",
        "Closed": f"{item.closed_at.astimezone():%Y-%m-%d %H:%M}" if item.closed_at else None,
        "Released in": item.released_in,
        "Open": item.url,
    }
    for name, value in facts.items():
        if value:
            table.add_row(Text(name, style="dim"), Text(value))
    return table


__all__ = ["render_item", "render_items"]
