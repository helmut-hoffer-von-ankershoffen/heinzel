"""How the CLI shows your suggestions; titles and states come from the tracker and are text, never markup."""

__lazy_modules__ = ["heinzel.modules.suggest._service"]

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel.modules.suggest._models import Followed, SuggestionList
from heinzel.modules.suggest._service import one_line


def _stands(shown: Followed) -> str:
    if shown.done_at is None:
        return one_line(shown.state).replace("_", " ")
    return f"done, in {one_line(shown.released_in)}" if shown.released_in else "done"


def render_list(result: SuggestionList) -> RenderableType:
    """One row per suggestion: how it stands, since when, and where to open it."""
    problem = [Text(f"The tracker could not be asked: {result.problem}", style="yellow")] if result.problem else []
    if not result.suggestions:
        return Group(*problem, Text("Nothing suggested from this computer yet."))
    table = Table("Suggestion", "Stands", "Sent", "Open")
    for shown in result.suggestions:
        table.add_row(
            Text(one_line(shown.title)),
            Text(_stands(shown), style="green" if shown.done_at else ""),
            Text(f"{shown.sent_at.astimezone():%Y-%m-%d}"),
            Text(one_line(shown.url)),
        )
    return Group(*problem, table)
