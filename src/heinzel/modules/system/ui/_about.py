"""Where a card's numbers come from (`About`), as the terminal says it: one line for each thing it names.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel

    from heinzel import About, WidgetView

LABELS = {
    "where": "Where from",
    "what": "What is counted",
    "how": "How it was worked out",
    "missing": "What is missing",
}
"""The words before each line, the same as in the app (`contrib.about.*`)."""


def about_lines(about: "About | None") -> list[str]:
    """`Where from: ...` and so on, one line for each thing `about` names, and when it was last read; else nothing."""
    if about is None:
        return []
    lines = [f"{label}: {text}" for name, label in LABELS.items() if (text := getattr(about, name))]
    if about.read_at is not None:
        lines.append(f"Last read: {about.read_at.astimezone():%Y-%m-%d %H:%M}")
    return lines


def lines_of(shown: "BaseModel | None", views: "Sequence[WidgetView] | None" = None) -> list[str]:
    """The lines of what a contribution shows; of a card with several views, each one's own under its label."""
    if not views:
        return about_lines(getattr(shown, "about", None))
    lines = list[str]()
    for view in views:
        if own := about_lines(getattr(view.widget, "about", None)):
            lines += [view.label, *(f"  {line}" for line in own)]
    return lines


__all__ = ["LABELS", "about_lines", "lines_of"]
