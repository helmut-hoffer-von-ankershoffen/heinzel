"""How the CLI shows new mail; names and subjects are other people's words and are text, never markup."""

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel.modules.mail._models import NewMail


def render_new(result: NewMail) -> RenderableType:
    """One row per mail, then what is missing."""
    notes = [Text(each, style="yellow") for each in result.warnings]
    if not result.mails:
        return Group(*notes, Text(f"No new mail since {result.since.astimezone():%Y-%m-%d %H:%M}."))
    several = any(each.account for each in result.mails)
    table = Table("Came", "From", "Subject", *(["Account"] if several else []), "Sign")
    for each in result.mails:
        style = "bold" if each.unread else ""
        table.add_row(
            Text(f"{each.received_at.astimezone():%d %b %H:%M}"),
            Text(each.sender, style=style),
            Text(each.subject or "(no subject)", style=style),
            *([Text(each.account or "")] if several else []),
            Text(each.mail, style="dim"),  # for `hz mail show`
        )
    if result.left_out:
        notes.append(Text(f"{result.left_out} more came in this time.", style="dim"))
    return Group(table, *notes)
