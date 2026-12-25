"""Resolving the effects a contribution's value holds: the server alone builds what a click runs (ADR 0056)."""

from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel

from heinzel import CardWidget, DetailLine, ListWidget, RunOperation, StatusItem, WidgetViews
from heinzel.kernel import Effect

if TYPE_CHECKING:
    from heinzel import TextWidget


def map_effects[T: BaseModel](
    value: T,
    resolve: Callable[[Effect], Effect],
    *,
    sign_in_origins: frozenset[str] = frozenset(),
) -> T:
    """`value` with `resolve` applied to each effect: a status item's and its lines', a card's, a text's, a list's."""
    if isinstance(value, WidgetViews):
        views = [
            v.model_copy(update={"widget": map_effects(v.widget, resolve, sign_in_origins=sign_in_origins)})
            for v in value.views
        ]
        return value.model_copy(update={"views": views})
    if isinstance(value, StatusItem):
        actions = [a.model_copy(update={"effect": resolve(a.effect)}) for a in value.actions]
        effect = resolve(value.effect) if value.effect else None
        toggle = value.toggle
        if toggle is not None:
            # resolve preserves RunOperation's shape and replaces its caller-forgeable call with the owning operation.
            toggle = toggle.model_copy(
                update={
                    "enable": cast("RunOperation", resolve(toggle.enable)),
                    "disable": cast("RunOperation", resolve(toggle.disable)),
                    "sign_in_url": toggle.url if toggle.checked and toggle.url in sign_in_origins else None,
                }
            )
        lines = {name: _lines(found, resolve) for name in ("detail", "segments") if (found := getattr(value, name))}
        return value.model_copy(update={"effect": effect, "actions": actions, "toggle": toggle, **lines})
    # A text card by its kind: an hz that updates itself loads this file while its own `heinzel` has no `TextWidget`.
    if isinstance(value, CardWidget) or getattr(value, "kind", None) == "text":
        card = cast("CardWidget | TextWidget", value)
        actions = [a.model_copy(update={"effect": resolve(a.effect)}) for a in card.actions]
        return cast("T", card.model_copy(update={"actions": actions}))
    if isinstance(value, ListWidget):
        items = [i.model_copy(update={"effect": resolve(i.effect)}) if i.effect else i for i in value.items]
        return value.model_copy(update={"items": items})
    return value


def _lines(lines: list[DetailLine], resolve: Callable[[Effect], Effect]) -> list[DetailLine]:
    """The lines with their effects resolved; an hz that updated itself may still hold a line without one."""
    return [
        line.model_copy(update={"effect": resolve(effect)}) if (effect := getattr(line, "effect", None)) else line
        for line in lines
    ]


__all__ = ["map_effects"]


def with_icons(item: StatusItem, source: Callable[[str | None], str | None]) -> StatusItem:
    """The item and its lines with where their own icons load from, as `source` says: the host alone knows."""

    def own(line: DetailLine) -> DetailLine:
        # An hz that updated itself may still hold a line without an icon of the plugin's own.
        return line.model_copy(update={"icon_src": source(getattr(line, "plugin_icon", None))})

    return item.model_copy(
        update={
            "icon_src": source(item.plugin_icon),
            "detail": [own(line) for line in item.detail],
            "segments": [own(line) for line in item.segments],
        }
    )
