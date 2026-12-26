"""The look registrations of `Module`: themes, soundscapes, signals and web app contributions (refactor 0.9.59, K1e2).

`heinzel.kernel._module.Module` inherits them and stays the published class (ADR 0044, 0056, 0058, 0060, 0072, 0094).
They read `sourced_themes`, `sourced_soundscapes`, `parse_duration`, `MAX_PER_MODULE` and `_named` (the historical
name of `contribution_name`) on `heinzel.kernel._module` at call time when it is loaded, so setting one there (a test's
`monkeypatch`) still applies.
"""

import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from heinzel.services.look._soundscape_let import SoundscapeLet
from heinzel.services.look._soundscapes import Soundscape, sourced_soundscapes
from heinzel.services.look._theme_let import ThemeLet
from heinzel.services.look._theme_signals import ThemeSignals
from heinzel.services.look._themes import sourced_themes
from heinzel.services.look._view_let import ViewLet, ViewSlot
from heinzel.spec._basic_lets import Let
from heinzel.spec._contribution_items import NavSettings, View
from heinzel.spec._contributions import (
    MAX_PER_MODULE,
    ORDER_DEFAULT,
    About,
    Icon,
    Navigate,
    OpenUrl,
    Size,
    Slot,
)
from heinzel.spec._duration import parse_duration
from heinzel.spec._effects import RunCommand, RunOperation
from heinzel.spec._look_lets import ActionLet, ContributionLet, NavLet, SignalLet, StatusLet, WidgetLet
from heinzel.spec._themes import Theme

_PUBLISHED_MODULE = "heinzel.kernel._module"


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


def contribution_name(name: str | None, view: Callable[..., Any]) -> str:
    """A contribution's name: the given one, else the view's name with underscores as dashes."""
    return name or getattr(view, "__name__", "view").strip("_").replace("_", "-")


class LookRegistrations:
    """`Module`'s offers for the web app: themes, soundscapes, theme signals, status items, widgets, actions, views."""

    name: str
    _lets: list[Let]

    if TYPE_CHECKING:

        def add(self, let: Let) -> None:
            """Advertise a let; `Module.add`."""

        operation: Callable[..., Callable[[Callable[..., Any]], Any]]
        """Advertise an operation; `Module.operation`."""

    def theme(self, source: Path | Theme) -> tuple[ThemeLet, ...]:
        """Offer themes for the web app (ADR 0044): a `Theme`, a `*.toml` file of one, or a directory of them.

        Data only, read and checked now, at import: `hz system theme list` lists them and `hz system theme use <name>`
        picks one. Two modules offering a theme of the same name: the more specific layer of the person's stack wins
        (ADR 0040), then a layer in the stack over a module outside it, then the first module by name. A theme file's
        `[[fonts]]` are `.woff2` files relative to its directory, checked now too.

        Example:
            ```python
            module.theme(Path(__file__).parent / "themes")
            ```

        Raises:
            ValueError: If a theme is malformed, is called `default` (the built-in one), a font file is missing,
                outside the theme's directory, no woff2 or over 2 MB, or the module already offers a theme of that name.
            OSError: If a theme file can't be read.
        """
        lets: list[ThemeLet] = []
        for theme, directory in _published("sourced_themes", sourced_themes)(source):
            let = ThemeLet(name=theme.name, theme=theme, directory=directory)
            self.add(let)
            lets.append(let)
        return tuple(lets)

    def soundscape(self, source: Path | Soundscape) -> tuple[SoundscapeLet, ...]:
        """Offer soundscapes for the web app (ADR 0058): a `Soundscape`, a `*.toml` file of one, or a directory of them.

        Data only, read and checked now, at import: `hz system sound list` lists them and `hz system sound use <name>`
        picks one. Audio files are source-relative and checked (path, size, licence, signature); streams name
        a `STREAM_PROVIDERS` host and video id, never a URL; tracks use https hosts in `MEDIA_ORIGINS` (ADR 0166).
        For duplicate names, more specific layers win, as for themes (ADR 0044).

        Example:
            ```python
            module.soundscape(Path(__file__).parent / "soundscapes")
            ```

        Raises:
            ValueError: If a soundscape is malformed, is called `off`, an audio file doesn't pass its checks, or the
                module already offers a soundscape of that name.
            OSError: If a soundscape file can't be read.
        """
        lets: list[SoundscapeLet] = []
        for soundscape, directory in _published("sourced_soundscapes", sourced_soundscapes)(source):
            let = SoundscapeLet(name=soundscape.name, soundscape=soundscape, directory=directory)
            self.add(let)
            lets.append(let)
        return tuple(lets)

    def signals[F: Callable[..., ThemeSignals]](
        self, *, every: str | timedelta, name: str | None = None
    ) -> Callable[[F], F]:
        """Publish signals themes follow (ADR 0060): a read-only operation returning `ThemeSignals`, read every `every`.

        `system.theme` calls it at most once per interval and hands its values to the web app, whose theme picks the
        variant they match; it is an ordinary operation too, so `hz <module> <name>` shows what it publishes. Keep it
        cheap and quick: it runs while the web app asks for the signals, and a failure only leaves them unknown.

        Example:
            ```python
            @module.signals(every="15m")
            def now(service: WeatherService) -> ThemeSignals:
                \"\"\"The weather now, for themes.\"\"\"
                return ThemeSignals(weather=service.now().kind, sunrise=..., sunset=...)
            ```

        Args:
            every: How long its values hold, 1m to 1d, e.g. `15m`.
            name: The operation's name; defaults to the function name with underscores as dashes.

        Raises:
            ValueError: If the interval is malformed or out of range, or the function has no docstring.
        """
        interval = _published("parse_duration", parse_duration)(every)

        def decorate(target: F) -> F:
            self.operation(name=name)(target)
            self.add(SignalLet(name=name or target.__name__.strip("_").replace("_", "-"), func=target, every=interval))
            return target

        return decorate

    def status[F: View](
        self,
        *,
        source: str,
        name: str | None = None,
        order: int = ORDER_DEFAULT,
        refresh: str | timedelta = "60s",
        slots: Mapping[Slot, bool] | None = None,
    ) -> Callable[[F], F]:
        """Add an item to the web app's status bar (ADR 0056): a pure view over one of this module's operations.

        `system.ui` runs `source`, a read-only operation of this module that takes no required argument, as a head
        would, and calls the view with its result; the view returns a `StatusItem`, or None to show nothing. The view
        takes nothing injected and does no I/O: what it needs comes from the result.

        Example:
            ```python
            @module.status(source="clock")
            def primary_zone(times: list[ZoneTime]) -> StatusItem | None:
                return StatusItem(text=times[0].zone, live=LiveClock(zone=times[0].zone)) if times else None
            ```

        Args:
            source: The operation's name in this module, e.g. `clock`.
            name: The item's name; defaults to the view's name with underscores as dashes.
            order: Where it sits, 0 to 1000, lower first; 500 by default.
            refresh: How often the app asks again, 15s to 1d, e.g. `60s` or `5m`.
            slots: Where it appears and whether by default: `footer` (the status bar) and `sidebar` (the bottom of the
                navigation); `{"footer": True}` by default. The person turns each on or off.

        Raises:
            ValueError: If the name, source, order, refresh or a slot is invalid, or the module offers three items
                already.
        """
        interval = _published("parse_duration", parse_duration)(refresh)

        def decorate(view: F) -> F:
            let = StatusLet(
                name=_published("_named", contribution_name)(name, view),
                source=source,
                view=view,
                order=order,
                refresh=interval,
                slots=dict(slots or {"footer": True}),
            )
            self._contribute("status", let)
            return view

        return decorate

    def widget[F: View](  # noqa: PLR0913 - keyword-only data of one widget
        self,
        *,
        source: str,
        name: str | None = None,
        order: int = ORDER_DEFAULT,
        refresh: str | timedelta = "5m",
        replaces: Sequence[str] = (),
        menu_bar: Size | None = None,
        today: bool = True,
        detail: str | Navigate | None = None,
    ) -> Callable[[F], F]:
        """Add a widget to the web app's Today screen (ADR 0056): a pure view over one of this module's operations.

        Like `status`, but the view returns a card, list, metric, progress or graphic widget, or None.

        Args:
            source: The operation's name in this module, e.g. `clock`.
            name: The widget's name; defaults to the view's name with underscores as dashes.
            order: Where it sits, 0 to 1000, lower first; 500 by default.
            refresh: How often the app asks again, 60s to 1d; `5m` by default.
            replaces: Earlier names of this module's widgets this one takes over, up to four, e.g.
                `("forecast-today",)`: whether the person hid the old one carries over, and the old id still works.
            menu_bar: The room a section of the Mac's menu bar window gives it, `small`, `medium` or `wide`; none by
                default: the widget is not offered there. The person turns each section on or off on that Mac.
            today: Whether it shows on Today unless the person hides it; `False` for a widget made for the menu bar.
            detail: The page with the whole story, an in-app path such as `/doctor` or `/?panel=example:inspector`:
                the card shows an Open button in its corner that goes there. None (the default): no Open button. A
                view of a card with several may name its own page (`WidgetView.detail`).

        Raises:
            ValueError: If the name, source, order, refresh, menu bar size, detail page or a replaced name is
                invalid, or the module offers four widgets already.
        """
        interval = _published("parse_duration", parse_duration)(refresh)

        def decorate(view: F) -> F:
            let = WidgetLet(
                name=_published("_named", contribution_name)(name, view),
                source=source,
                view=view,
                order=order,
                refresh=interval,
                slots={"today": today},
                replaces=tuple(replaces) if not isinstance(replaces, str) else (replaces,),
                menu_bar=menu_bar,
                detail=cast("Navigate | None", detail),
            )
            self._contribute("widget", let)
            return view

        return decorate

    def action(  # noqa: PLR0913 - keyword-only data of one action
        self,
        name: str,
        *,
        label: str,
        icon: Icon,
        effect: Navigate | OpenUrl | RunOperation | RunCommand,
        order: int = ORDER_DEFAULT,
        source: str | None = None,
        badge: View | None = None,
        badge_label: str | None = None,
        refresh: str | timedelta = "60s",
        plugin_icon: str | None = None,
    ) -> ActionLet:
        """Add a button to the web app's header (ADR 0056): a label, an icon and one effect, with an optional badge.

        Example:
            ```python
            module.action("team-clock", label="Team clock", icon="clock", effect=RunCommand(command="hz clock"))
            ```

        Args:
            name: Lowercase and dashed, e.g. `team-clock`.
            label: Its accessible name and tooltip.
            icon: One of `Icon`.
            plugin_icon: An icon of your own, `icons/<name>.svg` in your package, drawn instead of `icon`.
            effect: What a click does: `Navigate`, `OpenUrl`, `RunOperation` (an operation of this module; one that
                writes runs only after the person confirms the exact call) or `RunCommand`.
            order: Where it sits, 0 to 1000, lower first.
            source: A read-only operation of this module whose result `badge` views.
            badge: A pure function of `source`'s result returning a count, up to four characters, or None.
            badge_label: What the badge measures, e.g. `Open reviews`. The app adds its value. Defaults to the label.
            refresh: How often the app asks for the badge again, 15s to 1d.

        Raises:
            ValueError: If a value is invalid, only one of source and badge is given, or the module offers two actions
                already.
        """
        let = ActionLet(
            name=name,
            label=label,
            icon=icon,
            effect=effect,
            order=order,
            source=source,
            badge=badge,
            # A process updating in place may still hold the previous generation's ActionLet.
            **({"badge_label": badge_label} if hasattr(ActionLet, "badge_label") else {}),
            refresh=_published("parse_duration", parse_duration)(refresh),
            slots={"header": True},
            plugin_icon=plugin_icon,
        )
        self._contribute("action", let)
        return let

    def view(  # noqa: PLR0913 - metadata of one installed view
        self,
        directory: Path,
        *,
        name: str,
        source: str,
        title: str,
        fallback: str,
        abi: int,
        slot: ViewSlot = "panel",
        order: int = 500,
        refresh: int = 60,
        section: str | None = None,
        route: str | None = None,
        actions: Mapping[str, Navigate | OpenUrl | RunOperation | RunCommand] | None = None,
        plugin_icon: str | None = None,
        about: About | None = None,
    ) -> ViewLet:
        """Declare a checked local factory bundle using the shared view SDK (ADR 0094).

        `about` says where the page's numbers come from; the app shows it behind a small (i) in the page's corner.

        Raises:
            ValueError: If its metadata, bundle or name is invalid.
        """
        let = ViewLet(
            name=name,
            directory=directory,
            source=source,
            title=title,
            fallback=fallback,
            abi=abi,
            slot=slot,
            order=order,
            refresh=refresh,
            section=section,
            route=route,
            actions=dict(actions or {}),
            plugin_icon=plugin_icon,
            # A process updating in place may still hold the previous generation's ViewLet.
            **cast("dict[str, Any]", {"about": about} if hasattr(ViewLet, "about") else {}),
        )
        self.add(let)
        return let

    def nav(  # noqa: PLR0913 - static data of one navigation entry, by keyword
        self,
        name: str = "main",
        *,
        title: str,
        icon: Icon,
        order: int = ORDER_DEFAULT,
        settings: NavSettings | None = None,
        sidebar: Navigate | OpenUrl | RunOperation | RunCommand | None = None,
        plugin_icon: str | None = None,
        source: str | None = None,
        waiting: View | None = None,
        waiting_label: str | None = None,
    ) -> NavLet:
        """Declare checked Settings/sidebar metadata; no new page or plugin renderer is registered (ADR 0072).

        Settings prefixes must belong to this module or its descendants and have active settings. The consumer
        verifies them after discovery, resolves any sidebar operation through the same contribution effect gate,
        and omits unavailable providers. Existing Settings declarations retain a generic compatibility entry.

        The sidebar entry may carry a small number: how many things wait for the person.

        Example:
            ```python
            # `drafts` is an operation of this module that lists what its own folder keeps
            module.nav(
                title="Harbor",
                icon="inbox",
                sidebar=Navigate(path="/plugins/harbor/drafts"),
                source="drafts",
                waiting=len,
                waiting_label="to read",
            )
            ```

        Args:
            name: Lowercase and dashed; `main` for the only entry.
            title: What the entry says.
            icon: One of `Icon`.
            order: Where it sits, 0 to 1000, lower first.
            settings: The module's own Settings sections and the heading they stand under.
            sidebar: What a click on the sidebar entry does.
            plugin_icon: An icon of your own, `icons/<name>.svg` in your package, drawn instead of `icon`.
            source: A read-only operation of this module without required arguments or capabilities (`requires=`): it
                is asked about once a minute, so it answers from state the plugin keeps, never from a service.
            waiting: A pure function of `source`'s result returning how many things wait; 0 or None shows nothing, and
                more than 99 shows as 99+.
            waiting_label: What follows the number when a screen reader says it, e.g. `to read`; `waiting` if left out.

        Raises:
            ValueError: If a value or target is invalid, the name is duplicated, only one of source and waiting is
                given, a number has no sidebar entry, or four entries already exist.
        """
        # A process updating in place may still hold the previous generation's NavLet.
        number: dict[str, Any] = (
            {"source": source, "waiting": waiting, "waiting_label": waiting_label} if hasattr(NavLet, "waiting") else {}
        )
        let = NavLet(
            name=name,
            title=title,
            icon=icon,
            order=order,
            settings=settings,
            sidebar=sidebar,
            plugin_icon=plugin_icon,
            **number,
        )
        self._contribute("nav", let)
        return let

    def _contribute(self, kind: str, let: ContributionLet | NavLet) -> None:
        limit = _published("MAX_PER_MODULE", MAX_PER_MODULE)[kind]
        if sum(isinstance(existing, type(let)) for existing in self._lets) >= limit:
            msg = f"Module {self.name!r} offers {limit} {kind} contributions already, the most one module may"
            raise ValueError(msg)
        if isinstance(let, WidgetLet):
            _replaces_once(let, [w for w in self._lets if isinstance(w, WidgetLet)])
        self.add(let)


def _replaces_once(let: WidgetLet, widgets: list[WidgetLet]) -> None:
    """A replaced name belongs to no current widget of the module and to one replacing widget only.

    Raises:
        ValueError: If `let` replaces a current widget, is replaced by one, or shares a replaced name.
    """
    for other in widgets:
        if let.name in other.replaces or other.name in let.replaces:
            msg = f"The widget {let.name!r}: {other.name!r} is a current widget; one can't replace the other"
            raise ValueError(msg)
        if shared := sorted(set(let.replaces) & set(other.replaces)):
            msg = f"The widget {let.name!r}: {', '.join(shared)} is replaced by {other.name!r} already"
            raise ValueError(msg)


__all__ = ["LookRegistrations", "contribution_name"]
