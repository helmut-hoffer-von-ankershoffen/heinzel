"""The searches of a Heinzel in a terminal (ADR 0213).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_render",
]

from typing import TYPE_CHECKING

from rich.console import RenderableType
from rich.text import Text

from heinzel.modules.heinzel._job_render import labelled

if TYPE_CHECKING:
    from heinzel.modules.heinzel._search_models import HeinzelSearches, PageRead, Searched, SearchStanding


def render_searches(result: "HeinzelSearches") -> RenderableType:
    """The search that waits for a press, and what the last answers searched for."""
    lines = [
        line
        for turn in result.turns
        for line in [*(line for each in turn.searched for line in _lines(each)), *(_read(each) for each in turn.read)]
    ]
    if (asks := result.question) is not None:
        search, pictures = asks.kind == "search", asks.kind == "pictures"
        goes = f"These words would go to {asks.goes_to}" if search else f"This address would go to {asks.goes_to}"
        goes = f"This would go to {asks.goes_to}" if pictures else goes
        what = "It asks to search the web for:" if search else "It asks to open in the web:"
        what = "It asks to look for pictures of:" if pictures else what
        lines = [*labelled(what, asks.words, ""), f"{goes}. Answer on the card in its chat in the app.", "", *lines]
    return Text("\n".join(lines) or "It has not looked up anything in the web yet.")


def _read(page: "PageRead") -> str:
    """One address it opened."""
    if page.why:
        return f"Not read: {page.address} ({page.why})."
    return f"Read: {page.address}" + (f", saved in Files as “{page.saved}”" if page.saved else "")


def _lines(searched: "Searched") -> list[str]:
    """One search as it was; what it found is not kept."""
    if searched.why:
        how = f"Not found out: {searched.why}."
    else:
        instead = f" {searched.instead}." if searched.instead else ""
        how = f"{searched.goes_to} searched, {searched.found} found, {searched.read} opened.{instead}"
    return [*labelled("Searched for:", searched.words), f"  {how}"]


def render_standing(result: "SearchStanding") -> RenderableType:
    """Who searches, and what is left this month."""
    if not result.service:
        return Text(result.says)
    count = f"{result.used:,} of {result.month_max:,} searches used this month, {result.left:,} left."
    return Text(f"{result.says}\n{count}")
