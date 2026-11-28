"""Look lets: what a module adds to the web app's look, as declarations the kernel collects (ADR 0056).

The contribution lets (status items, widgets, actions and navigation) live here. Each keeps its published path as its
`__module__`, and a process that holds a class there keeps its own after a wheel swap; the checks read their
constants and helpers here at call time, which the published facade forwards a patch to.
"""

import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from types import MappingProxyType
from typing import cast

from heinzel.spec._basic_lets import Let
from heinzel.spec._contribution_items import NavSettings, View, WidgetAction, _NavData
from heinzel.spec._contributions import (
    ICONS,
    ORDER_DEFAULT,
    ORDER_MAX,
    ORDER_MIN,
    SLOTS,
    STATUS_REFRESH,
    WIDGET_REFRESH,
    Effect,
    Icon,
    Navigate,
    OpenUrl,
    RunCommand,
    RunOperation,
    Slot,
)
from heinzel.spec._lets import NAME_PATTERN

_CONTRIBUTIONS = "heinzel.kernel.look._contributions"
_FLAT_CONTRIBUTIONS = "heinzel.kernel._contributions"
"""Through 0.9.53, running applications held the contribution lets in the flat kernel."""


def _published_let[T](contract: type[T], published: str = _CONTRIBUTIONS, flat: str = _FLAT_CONTRIBUTIONS) -> type[T]:
    """Give a let its published `__module__` and keep a resident generation's class authoritative."""
    for value in vars(contract).values():
        if callable(value) and getattr(value, "__module__", None) == __name__:
            value.__module__ = published
    contract.__module__ = published
    for path in (published, flat):
        resident = sys.modules.get(path)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
    return contract


def refresh_problem(refresh: timedelta, bounds: tuple[timedelta, timedelta]) -> str | None:
    """Why `refresh` is outside `bounds`, or None."""
    low, high = bounds
    if low <= refresh <= high:
        return None
    return f"refresh must be between {int(low.total_seconds())} s and {int(high.total_seconds())} s, not {refresh}"


@_published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class ContributionLet(Let):
    """What a module adds to the web app (ADR 0056); consumed by `system.ui`. Its id is `<module>:<name>`."""

    order: int = ORDER_DEFAULT
    """Where it sits among others of its kind, 0 first; ties go by id."""
    refresh: timedelta = timedelta(seconds=60)
    slots: Mapping[Slot, bool] = field(default_factory=dict[Slot, bool])
    """Where it may appear, each shown or hidden by default; the person turns each on or off (`hz system ui show`)."""

    def _check(self, kind: str, bounds: tuple[timedelta, timedelta]) -> None:
        if not NAME_PATTERN.fullmatch(self.name):
            msg = f"The {kind} name {self.name!r} must match {NAME_PATTERN.pattern}"
            raise ValueError(msg)
        if not ORDER_MIN <= self.order <= ORDER_MAX:
            msg = f"The {kind} {self.name!r}: order must be {ORDER_MIN} to {ORDER_MAX}, not {self.order}"
            raise ValueError(msg)
        if problem := refresh_problem(self.refresh, bounds):
            msg = f"The {kind} {self.name!r}: {problem}"
            raise ValueError(msg)
        allowed = SLOTS[kind.split(maxsplit=1)[0]]
        slots: dict[Slot, bool] = dict(self.slots) or {allowed[0]: True}
        values: list[object] = list(slots.values())
        wrong: list[object] = [*sorted(set(slots) - set(allowed)), *(v for v in values if not isinstance(v, bool))]
        if wrong:
            msg = f"The {kind} {self.name!r}: slots are {', '.join(allowed)}, each true or false; not {wrong}"
            raise ValueError(msg)
        object.__setattr__(self, "slots", MappingProxyType(slots))


def _source(kind: str, name: str, source: str) -> None:
    if not NAME_PATTERN.fullmatch(source):
        msg = f"The {kind} {name!r}: its source {source!r} must be an operation name of the same module"
        raise ValueError(msg)


@_published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class StatusLet(ContributionLet):
    """A status item: `view(result of source) -> StatusItem | None`, refreshed every `refresh`."""

    source: str
    """The read-only operation of the same module whose result `view` turns into the item."""
    view: View

    def __post_init__(self) -> None:
        """Refuse a name, order, refresh or source that can't work.

        Raises:
            ValueError: If one of them is invalid.
        """
        self._check("status item", STATUS_REFRESH)
        _source("status item", self.name, self.source)


@_published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class WidgetLet(ContributionLet):
    """A widget: `view(result of source) -> Widget | None`, refreshed every `refresh`."""

    source: str
    view: View

    def __post_init__(self) -> None:
        """Refuse a name, order, refresh or source that can't work.

        Raises:
            ValueError: If one of them is invalid.
        """
        self._check("widget", WIDGET_REFRESH)
        _source("widget", self.name, self.source)


@_published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class ActionLet(ContributionLet):
    """An action: a labelled icon button with one effect, and an optional badge viewed from `source`."""

    label: str
    """Its accessible name and tooltip."""
    icon: Icon
    effect: Navigate | OpenUrl | RunOperation | RunCommand
    source: str | None = None
    badge: View | None = None

    def __post_init__(self) -> None:
        """Check the label, icon and effect again, and that a badge comes with a source.

        Raises:
            ValueError: If the name, order, refresh, label, icon or effect is invalid, or only one of source and badge
                is given.
        """
        self._check("action", STATUS_REFRESH)
        checked = WidgetAction.model_validate({"label": self.label, "icon": self.icon, "effect": self.effect})
        object.__setattr__(self, "label", checked.label)
        object.__setattr__(self, "effect", checked.effect)
        if self.icon not in ICONS:
            msg = f"The action {self.name!r}: icon {self.icon!r} isn't one of {', '.join(sorted(ICONS))}"
            raise ValueError(msg)
        if (self.source is None) != (self.badge is None):
            msg = f"The action {self.name!r}: a badge needs a source to view, and a source a badge"
            raise ValueError(msg)
        if self.source is not None:
            _source("action", self.name, self.source)


@_published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class NavLet(Let):
    """Static Settings and sidebar navigation offered by a module, consumed by `system.ui` (ADR 0072)."""

    title: str
    icon: Icon
    order: int = ORDER_DEFAULT
    settings: NavSettings | None = None
    sidebar: Effect | None = None

    def __post_init__(self) -> None:
        """Validate shape at declaration time; the consumer checks actual Settings ownership and effects.

        Raises:
            ValueError: If the name, display values, order or target is invalid.
        """
        checked = _NavData.model_validate({name: getattr(self, name) for name in _NavData.model_fields})
        for name in _NavData.model_fields:
            object.__setattr__(self, name, getattr(checked, name))


refresh_problem.__module__ = _CONTRIBUTIONS
_source.__module__ = _CONTRIBUTIONS

__all__ = [
    "ActionLet",
    "ContributionLet",
    "NavLet",
    "StatusLet",
    "WidgetLet",
    "_published_let",
    "_source",
    "refresh_problem",
]
