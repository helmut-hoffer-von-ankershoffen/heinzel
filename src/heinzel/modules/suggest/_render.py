"""How the CLI shows your suggestions; titles and states come from the tracker and are text, never markup."""

__lazy_modules__ = ["heinzel.modules.suggest._service"]

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel.modules.suggest._models import SuggestionList
from heinzel.modules.suggest._service import one_line, standing

UNFOLLOWED = {"moved": "Not followed any more", "older": "Sent with an older hz"}


def render_list(result: SuggestionList) -> RenderableType:
    """One row per suggestion: how it stands, since when, and where to open it."""
    problem = [Text(result.problem, style="yellow")] if result.problem else []
    if not result.suggestions:
        return Group(*problem, Text("Nothing suggested from this computer yet."))
    table = Table("Suggestion", "Stands", "Sent", "Open")
    for shown in result.suggestions:
        # An hz that updates itself loads this file late, while its own class in memory may lack the field.
        unfollowed = UNFOLLOWED.get(getattr(shown, "unfollowed", None) or "")
        table.add_row(
            Text(f"{one_line(shown.title)}\n{shown.outcome}" if shown.outcome else one_line(shown.title)),
            Text("\n".join(filter(None, [standing(shown), unfollowed])), style="green" if shown.done else ""),
            Text(f"{shown.sent_at.astimezone():%Y-%m-%d}"),
            Text(one_line(shown.url)),
        )
    return Group(*problem, table)
