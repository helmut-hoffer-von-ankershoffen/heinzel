"""Look lets: what a module adds to the web app's look, as declarations the kernel collects (ADR 0056, 0060).

The contribution lets (status items, widgets, actions and navigation) and the theme signal let live here; the lets that
read a plugin's files are services (`heinzel.services.look._theme_let`, `_soundscape_let` and `_view_let`). Each keeps
its published path as its `__module__`, and a process that holds a class there keeps its own after a wheel swap; the
checks read their constants and helpers here at call time, which the published facade forwards a patch to.
"""

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from types import MappingProxyType
from typing import Any, cast, get_args

from pydantic import TypeAdapter, ValidationError

from heinzel.spec._basic_lets import Let
from heinzel.spec._contribution_items import MAX_ICON_NAME, NavSettings, View, WidgetAction, _NavData
from heinzel.spec._contributions import (
    ICONS,
    ORDER_DEFAULT,
    ORDER_MAX,
    ORDER_MIN,
    SLOTS,
    STATUS_REFRESH,
    WIDGET_REFRESH,
    Icon,
    Navigate,
    OpenUrl,
    Size,
    Slot,
    Text,
)
from heinzel.spec._effects import Effect, RunCommand, RunOperation
from heinzel.spec._lets import NAME_PATTERN

_CONTRIBUTIONS = "heinzel.kernel.look._contributions"
MAX_REPLACES = 4
"""How many earlier names one widget may take over."""
"""The published path of the contribution lets."""


def published_at[T](published: str) -> Callable[[type[T]], type[T]]:
    """A decorator giving a let its published `__module__` and keeping a resident generation's class authoritative."""

    def publish(contract: type[T]) -> type[T]:
        home = contract.__module__
        for value in vars(contract).values():
            if callable(value) and getattr(value, "__module__", None) == home:
                value.__module__ = published
        contract.__module__ = published
        resident = sys.modules.get(published)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
        return contract

    return publish


_published_let = published_at(_CONTRIBUTIONS)
_published_signal = published_at("heinzel.kernel.look._theme_signals")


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
    replaces: tuple[str, ...] = ()
    """Names this module's widget had before, e.g. `("forecast-today",)`: what the person chose for the old id (hidden
    from Today, say) carries over to this one, so a renamed or merged widget is neither lost nor shown twice."""
    menu_bar: Size | None = None
    """The room a section of the Mac's menu bar window gives it (`small`, `medium` or `wide`); none: not offered
    there. Whether it shows is the person's choice on that Mac, so this is no slot."""
    detail: Navigate | None = None
    """The page with the whole story, which the card's Open button goes to, e.g. `Navigate(path="/doctor")`; none: the
    card has no Open button. A view of the card may name its own (`WidgetView.detail`)."""

    def __post_init__(self) -> None:
        """Refuse a name, order, refresh, source, size or replaced name that can't work.

        Raises:
            ValueError: If one of them is invalid.
        """
        self._check("widget", WIDGET_REFRESH)
        if self.menu_bar is not None and self.menu_bar not in get_args(Size):
            msg = f"The widget {self.name!r}: menu_bar is one of {', '.join(get_args(Size))}, not {self.menu_bar!r}"
            raise ValueError(msg)
        _source("widget", self.name, self.source)
        detail = cast("object", self.detail)  # a dataclass checks no types: a plugin may pass a path or anything
        if detail is not None and not isinstance(detail, Navigate):
            try:
                object.__setattr__(self, "detail", Navigate.model_validate({"path": detail}))
            except ValidationError:
                msg = f"The widget {self.name!r}: detail is an in-app path such as '/doctor', not {detail!r}"
                raise ValueError(msg) from None
        raw = cast("object", self.replaces)  # a dataclass checks no types: a plugin may pass anything
        replaces = tuple(cast("list[object] | tuple[object, ...]", raw)) if isinstance(raw, list | tuple) else None
        if replaces is None or len(replaces) > MAX_REPLACES:
            msg = f"The widget {self.name!r}: replaces is up to {MAX_REPLACES} earlier names of this module's widgets"
            raise ValueError(msg)
        for old in replaces:
            if not isinstance(old, str) or not NAME_PATTERN.fullmatch(old) or old == self.name:
                msg = f"The widget {self.name!r}: it can't replace {old!r}; name an earlier widget of this module"
                raise ValueError(msg)
        if len(set(replaces)) != len(replaces):
            msg = f"The widget {self.name!r}: replaces names each earlier widget once"
            raise ValueError(msg)
        object.__setattr__(self, "replaces", replaces)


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
    badge_label: str | None = None
    """What the badge measures, without its current value."""
    plugin_icon: str | None = None
    """An icon of the plugin's own (`<package>/icons/<name>.svg`), drawn instead of `icon` where the app can."""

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
        own = cast("object", self.plugin_icon)  # a dataclass checks no types: a plugin may pass anything
        if own is not None and not (isinstance(own, str) and len(own) <= MAX_ICON_NAME and NAME_PATTERN.fullmatch(own)):
            msg = f"The action {self.name!r}: plugin_icon names a file in icons/, lowercase and dashed, not {own!r}"
            raise ValueError(msg)
        if (self.source is None) != (self.badge is None):
            msg = f"The action {self.name!r}: a badge needs a source to view, and a source a badge"
            raise ValueError(msg)
        if self.badge_label is not None:
            if self.badge is None:
                msg = f"The action {self.name!r}: a badge label needs a badge"
                raise ValueError(msg)
            object.__setattr__(self, "badge_label", TypeAdapter(Text).validate_python(self.badge_label))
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
    plugin_icon: str | None = None
    source: str | None = None
    """The read-only operation of the same module whose result `waiting` counts; it answers from kept state."""
    waiting: View | None = None
    """How many things wait for the person, shown as a small number on the sidebar entry; 0 and None show nothing."""
    waiting_label: str | None = None
    """What follows the number when it is said, e.g. `to read`; it fits one and many."""

    def __post_init__(self) -> None:
        """Validate shape at declaration time; the consumer checks actual Settings ownership and effects.

        Raises:
            ValueError: If the name, display values, order or target is invalid, only one of source and waiting is
                given, or a number has no sidebar entry to stand on.
        """
        checked = _NavData.model_validate({name: getattr(self, name) for name in _NavData.model_fields})
        for name in _NavData.model_fields:
            object.__setattr__(self, name, getattr(checked, name))
        if (self.source is None) != (self.waiting is None):
            msg = f"The navigation entry {self.name!r}: a waiting number needs a source to count, and a source a number"
            raise ValueError(msg)
        if self.source is None or self.waiting is None:
            if self.waiting_label is not None:
                msg = f"The navigation entry {self.name!r}: a waiting label needs a waiting number"
                raise ValueError(msg)
            return
        _source("navigation entry", self.name, self.source)
        if not callable(cast("object", self.waiting)):
            msg = f"The navigation entry {self.name!r}: waiting is a function of its source's result"
            raise ValueError(msg)  # noqa: TRY004 - a declaration error like the others here
        if self.sidebar is None:
            msg = f"The navigation entry {self.name!r}: a waiting number shows on a sidebar entry; declare sidebar="
            raise ValueError(msg)
        label = "waiting" if self.waiting_label is None else self.waiting_label
        object.__setattr__(self, "waiting_label", TypeAdapter(Text).validate_python(label))


MIN_EVERY = timedelta(minutes=1)
MAX_EVERY = timedelta(days=1)


@_published_signal
@dataclass(frozen=True, kw_only=True, slots=True)
class SignalLet(Let):
    """A read-only operation of a module that publishes `ThemeSignals` (`@module.signals`); read by `system.theme`."""

    func: Callable[..., Any]
    """The operation's function; called with the kernel's injection, returning `ThemeSignals`."""
    every: timedelta
    """How long its values hold: `system.theme` calls it at most once per interval."""

    def __post_init__(self) -> None:
        """Refuse an interval under a minute or over a day.

        Raises:
            ValueError: If `every` is out of range.
        """
        if not MIN_EVERY <= self.every <= MAX_EVERY:
            msg = f"Signals {self.name!r} refresh every 1m to 1d, not {self.every}"
            raise ValueError(msg)


refresh_problem.__module__ = _CONTRIBUTIONS
_source.__module__ = _CONTRIBUTIONS

__all__ = [
    "MAX_EVERY",
    "MAX_REPLACES",
    "MIN_EVERY",
    "ActionLet",
    "ContributionLet",
    "NavLet",
    "SignalLet",
    "StatusLet",
    "WidgetLet",
    "_published_let",
    "_source",
    "published_at",
    "refresh_problem",
]
