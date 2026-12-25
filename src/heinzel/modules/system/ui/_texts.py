"""A whole text as every app can show it: one that doesn't know the kind draws a card with its title and its start."""

import re

from pydantic import BaseModel

from heinzel import CardWidget, TextWidget, WidgetViews
from heinzel.kernel.look._contributions import MAX_BODY

_PICTURE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_LINE_MARK = re.compile(r"^ {0,3}(?:#{1,6}|>)[ \t]+", re.MULTILINE)
_EMPHASIS = re.compile(r"\*\*|__|`")


def start_of(text: str) -> str:
    """The first 280 characters of a Markdown text, without its marks, ending in an ellipsis when it goes on."""
    words = _EMPHASIS.sub("", _LINE_MARK.sub("", _LINK.sub(r"\1", _PICTURE.sub("", text)))).strip()
    return words if len(words) <= MAX_BODY else f"{words[: MAX_BODY - 1].rstrip()}…"


def for_every_app[T: BaseModel](value: T) -> T | CardWidget:
    """`value` with each whole text as a card that carries it: `body` for older apps, `whole` for this one."""
    if isinstance(value, WidgetViews):
        views = [view.model_copy(update={"widget": for_every_app(view.widget)}) for view in value.views]
        return value.model_copy(update={"views": views})
    if isinstance(value, TextWidget):
        card = CardWidget(
            title=value.title,
            body=start_of("\n".join([*value.notes, value.text])) or None,
            actions=value.actions,
            whole=value,
            size=value.size,
        )
        about = getattr(value, "about", None)  # a process updating in place may hold the older shapes
        return card.model_copy(update={"about": about}) if about is not None else card
    if isinstance(value, CardWidget):  # the host alone says what a card stands for
        return value.model_copy(update={"whole": None})
    return value


__all__ = ["for_every_app", "start_of"]
