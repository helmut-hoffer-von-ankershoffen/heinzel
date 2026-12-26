"""Where the numbers of a contribution come from (`About`), as the terminal says it under its line.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel

    from heinzel import About, WidgetView


def _lines(shown: "BaseModel | None") -> list[str]:
    about: About | None = getattr(shown, "about", None)
    return about.lines() if about is not None else []


def lines_of(shown: "BaseModel | None", views: "Sequence[WidgetView] | None" = None) -> list[str]:
    """The lines of what a contribution shows; of a card with several views, each one's own under its label."""
    if not views:
        return _lines(shown)
    said = [(view.label, _lines(view.widget)) for view in views]
    return [line for label, lines in said if lines for line in (label, *(f"  {each}" for each in lines))]


__all__ = ["lines_of"]
