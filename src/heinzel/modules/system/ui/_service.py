"""Service of the ui module: runs each contribution's source, views its result, and builds the calls the app runs."""

__lazy_modules__ = [
    "heinzel.modules.system.ui._click",
    "heinzel.modules.system.ui._effects",
    "heinzel.modules.system.ui._models",
    "heinzel.modules.system.ui._pages",
]

import inspect
import json
import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

from heinzel import (
    ActionLet,
    Config,
    ConfigEditor,
    ContributionLet,
    HeinzelError,
    Kernel,
    LocalWebRuntime,
    ModuleRecord,
    Navigate,
    NavLet,
    NavSettings,
    OperationLet,
    RunCommand,
    RunOperation,
    SettingsLet,
    Slot,
    StatusItem,
    StatusLet,
    ViewLet,
    WidgetLet,
    WidgetView,
    WidgetViews,
    clean_text,
)
from heinzel.kernel import (
    Badge,
    Effect,
    LayerLet,
    OperationCall,
    Widget,
    operation_path,
    plugin_icons,
    public_parameters,
)
from heinzel.kernel._text import display_name
from heinzel.modules.system.ui._click import SaveOnClickChoices
from heinzel.modules.system.ui._effects import map_effects
from heinzel.modules.system.ui._models import (
    ActionEntry,
    ContributionInfo,
    Entry,
    Kind,
    NavEntry,
    SaveOnClick,
    StatusEntry,
    UiSettings,
    ViewEntry,
    Waiting,
    WidgetEntry,
)
from heinzel.modules.system.ui._pages import own_page, page_problem

HEAD = "web"
"""The head the app calls operations through; a source or an operation effect must be exposed there."""
MAX_PROBLEM = 280
SECTION = "system.ui"
KEY = f"{SECTION}.contributions"
VIEWS_KEY = f"{SECTION}.views"

KINDS: dict[Kind, type[ContributionLet]] = {"status": StatusLet, "action": ActionLet, "widget": WidgetLet}
_ITEM = TypeAdapter(StatusItem | None)
_WIDGET: TypeAdapter[Any] = TypeAdapter(Widget | None)
_VIEWS: TypeAdapter[Any] = TypeAdapter(WidgetViews)
_VIEW_ID: TypeAdapter[str] = TypeAdapter(Annotated[str, WidgetView.model_fields["id"]])


def _widget_shape(value: object) -> Any:  # noqa: ANN401 - a Widget, WidgetViews or None
    """Check a widget view's result against the shape it means, so a problem names that shape's fields alone."""
    several = isinstance(value, dict) and "views" in value
    return (_VIEWS if several else _WIDGET).validate_python(value)


_BADGE: TypeAdapter[Any] = TypeAdapter(Badge | None)
_COUNT: TypeAdapter[int | None] = TypeAdapter(Annotated[int, Field(strict=True, ge=0)] | None)


def _counts(let: NavLet) -> tuple[str | None, Callable[[Any], Any] | None]:
    """What counts the things waiting behind an entry; none for a NavLet a plugin made before there were numbers."""
    return getattr(let, "source", None), getattr(let, "waiting", None)


class Unusable(Exception):  # noqa: N818 - a reason, not a crash
    """Why a contribution's declaration can't work; its message is safe to show."""


def _on_head(operation: OperationLet, head: str) -> bool:
    """Whether a head exposes `operation`; `mcp` covers both MCP transports, as the heads read it."""
    return operation.heads is None or head in operation.heads


def _problems(exc: ValidationError) -> str:
    """Where a value is wrong and why, without the value itself."""
    return "; ".join(
        f"{'.'.join(map(str, e['loc']))}: {e['msg']}" if e["loc"] else e["msg"] for e in exc.errors(include_input=False)
    )


def _safe(text: str) -> str:
    return " ".join(clean_text(text).split())[:MAX_PROBLEM]


@dataclass(frozen=True, slots=True)
class Contribution:
    """A contribution with the module offering it."""

    record: ModuleRecord
    let: ContributionLet

    @property
    def id(self) -> str:
        """`<module>:<name>`."""
        return f"{self.record.qualname}:{self.let.name}"


class UiService:
    """What modules contribute to the web app (ADR 0056): status items, actions and widgets, each one isolated."""

    def __init__(self, kernel: Kernel, editor: ConfigEditor) -> None:
        """Create the service; the kernel and the configuration editor are injected."""
        self._kernel = kernel
        self._editor = editor
        self.clicks = SaveOnClickChoices(kernel, editor)

    def chosen(self) -> dict[str, dict[Slot, bool]]:
        """Read current contribution and slot choices so the web server observes terminal changes."""
        try:
            found = {
                key: dict(value) for key, value in Config.load().settings(UiSettings, SECTION).contributions.items()
            }
        except (ValidationError, HeinzelError):  # a broken table must not take the app's surfaces with it
            return {}
        return _carried(found, self.replaced())

    def replaced(self) -> dict[str, str]:
        """Each widget id a module retired, e.g. `weather:forecast-today`, and the id of the widget that took over."""
        return {
            f"{c.record.qualname}:{old}": c.id
            for c in self.contributions(WidgetLet)
            if isinstance(c.let, WidgetLet)
            for old in c.let.replaces
        }

    def current(self, item: str) -> str:
        """`item`, or the id of the widget that replaced it."""
        return self.replaced().get(item, item)

    def _in_user_file(self) -> dict[str, dict[Slot, bool]]:
        """The choices in the user file alone: a toggle writes there, never copying a site file's or a variable's.

        Raises:
            HeinzelError: If the user file's table isn't valid, rather than overwriting what the person wrote.
        """
        config = Config.load()
        for file, content in config.layers:
            if file.scope == "user":
                table = Config(files=(), data=content).section(SECTION)
                try:
                    found = UiSettings.model_validate({"contributions": table.get("contributions", {})})
                except ValidationError as exc:
                    msg = f"`[{SECTION}] contributions` in {file.path} isn't valid; fix or remove it first"
                    raise HeinzelError(msg) from exc
                return _carried({key: dict(value) for key, value in found.contributions.items()}, self.replaced())
        return {}

    def slots(
        self, contribution: "Contribution", chosen: dict[str, dict[Slot, bool]] | None = None
    ) -> dict[Slot, bool]:
        """Each slot the contribution may show in, and whether it does: its default unless the person decided."""
        decided = (self.chosen() if chosen is None else chosen).get(contribution.id, {})
        return {slot: decided.get(slot, default) for slot, default in contribution.let.slots.items()}

    def listing(self) -> list[ContributionInfo]:
        """Every contribution with where it may show and whether it does, without running anything."""
        chosen = self.chosen()
        found: list[ContributionInfo] = []
        for kind, let_type in KINDS.items():
            for contribution in self.contributions(let_type):
                let = contribution.let
                title = let.label if isinstance(let, ActionLet) else let.name.replace("-", " ").capitalize()
                found.append(
                    ContributionInfo(
                        id=contribution.id,
                        module=contribution.record.qualname,
                        kind=kind,
                        title=title,
                        slots=self.slots(contribution, chosen),
                        defaults=dict(let.slots),
                        replaces=[
                            f"{contribution.record.qualname}:{old}"
                            for old in (let.replaces if isinstance(let, WidgetLet) else ())
                        ],
                        detail=self.detail(contribution) if isinstance(let, WidgetLet) else None,
                    )
                )
        return found

    def show(self, item: str, slot: str | None, *, shown: bool) -> list[ContributionInfo]:
        """Show or hide a contribution in a slot: writes `[system.ui] contributions` to the user file.

        Raises:
            HeinzelError: If no contribution has that id, or the slot is none it may show in, or isn't given when it
                may show in several.
        """
        item = self.current(item)  # a retired widget's id still names the widget that took over
        every = [c for let_type in KINDS.values() for c in self.contributions(let_type)]
        contribution = next((c for c in every if c.id == item), None)
        if contribution is None:
            msg = (
                f"No contribution {item!r}; `hz system ui list` shows them: {', '.join(c.id for c in every) or 'none'}"
            )
            raise HeinzelError(msg)
        allowed = list(contribution.let.slots)
        picked: Slot | None = next((s for s in allowed if s == slot or (slot is None and len(allowed) == 1)), None)
        if picked is None:
            msg = f"{item} shows in {', '.join(allowed)}; name one with --slot"
            raise HeinzelError(msg)
        chosen = self._in_user_file()
        decided: dict[Slot, bool] = dict(chosen.get(item, {}))
        decided[picked] = shown
        chosen[item] = decided
        self._editor.write(KEY, chosen, "user")
        return self.listing()

    def restore(self, slot: Slot) -> list[ContributionInfo]:
        """Bring back everything the person hid from a slot that shows there by default, in one write.

        Raises:
            HeinzelError: If the user file's table isn't valid, rather than overwriting what the person wrote.
        """
        chosen = self._in_user_file()
        every = [c for let_type in KINDS.values() for c in self.contributions(let_type)]
        hidden = [c.id for c in every if c.let.slots.get(slot) and chosen.get(c.id, {}).get(slot) is False]
        if hidden:
            for item in hidden:
                chosen[item] = {**chosen[item], slot: True}
            self._editor.write(KEY, chosen, "user")
        return self.listing()

    def contributions[L: ContributionLet](self, kind: type[L]) -> list[Contribution]:
        """Every contribution of a kind, sorted by order, then id."""
        found = [Contribution(record, let) for record, let in self._kernel.lets(kind)]
        return sorted(found, key=lambda c: (c.let.order, c.id))

    def status(self, item: str | None = None) -> list[StatusEntry]:
        """The status items, each with its value or its problem; only `item` when given."""
        entries: list[StatusEntry] = []
        for contribution in self._pick(StatusLet, item):
            let = contribution.let
            assert isinstance(let, StatusLet)  # noqa: S101 - picked by kind
            value, problem = self._viewed(
                contribution.record, contribution.id, let.source, let.view, _ITEM.validate_python
            )
            if value is not None:
                value, problem = self._with_effects(contribution.record, value)
            if isinstance(value, StatusItem):  # the host alone says where an icon loads from
                value = value.model_copy(update={"icon_src": self.icon_src(contribution.record, value.plugin_icon)})
            entries.append(StatusEntry(**self._entry(contribution, problem), item=value))
        return entries

    def widgets(self, item: str | None = None) -> list[WidgetEntry]:
        """The widgets, each with its value or its problem; only `item` when given."""
        entries: list[WidgetEntry] = []
        selected = self._selected()
        for contribution in self._pick(WidgetLet, item):
            let = contribution.let
            assert isinstance(let, WidgetLet)  # noqa: S101 - picked by kind
            value, problem = self._viewed(contribution.record, contribution.id, let.source, let.view, _widget_shape)
            if value is not None:
                value, problem = self._with_effects(contribution.record, value)
            views, first = (value.views, value.views[0].widget) if isinstance(value, WidgetViews) else (None, value)
            entries.append(
                WidgetEntry(
                    **self._entry(contribution, problem),
                    widget=first,
                    views=views,
                    selected=selected.get(contribution.id) if views else None,
                    menu_bar=let.menu_bar,
                    title=_widget_title(first, let.name),
                    detail=self.detail(contribution),
                )
            )
        return entries

    def detail(self, contribution: Contribution) -> Navigate | None:
        """The page a widget card opens: the one it declares, else its module's own page (`_pages.own_page`).

        A page that does not exist opens nothing: the card shows no Open button and `problems` names it.
        """
        let = contribution.let
        assert isinstance(let, WidgetLet)  # noqa: S101 - only widgets have a detail page
        page = let.detail or self.own_page(contribution.record)
        return page if page is not None and self.page_problem(page.path) is None else None

    def missing_page(self, contribution: Contribution) -> str | None:
        """Why the page a widget declares or its module offers does not exist, or none when it does or there is none."""
        let = contribution.let
        assert isinstance(let, WidgetLet)  # noqa: S101 - only widgets have a detail page
        page = let.detail or self.own_page(contribution.record)
        return None if page is None else self.page_problem(page.path)

    def own_page(self, record: ModuleRecord) -> Navigate | None:
        """The module's own page: its sidebar entry's destination, else its page view; none when it has neither."""
        navs = [let for owner, let in self._kernel.lets(NavLet) if owner.qualname == record.qualname]
        views = [let for owner, let in self._kernel.lets(ViewLet) if owner.qualname == record.qualname]
        return own_page(navs, views)

    def page_problem(self, path: str) -> str | None:
        """Why `path` opens no page of the app (a core page, a module's page view or a panel), or none."""
        lets = list(self._kernel.lets(ViewLet))
        routes = [let.route for _, let in lets if let.slot == "page" and let.route]
        panels = [f"{owner.qualname}:{let.name}" for owner, let in lets if let.slot == "panel"]
        return page_problem(path, routes, panels)

    def _selected(self) -> dict[str, str]:
        """The chosen view of each widget; a retired id's choice counts for the widget that replaced it."""
        try:
            found = dict(Config.load().settings(UiSettings, SECTION).views)
        except (ValidationError, HeinzelError):  # a broken table must not take the cards with it
            return {}
        for old, new in self.replaced().items():
            if old in found:
                found.setdefault(new, found[old])
        return found

    def select(self, item: str, view: str) -> list[ContributionInfo]:
        """Remember which view of a widget card shows: writes `[system.ui] views` to the user file.

        Raises:
            HeinzelError: If no widget has that id, `view` is no view's name, or the user file's table isn't valid.
        """
        item = self.current(item)
        known = [c.id for c in self.contributions(WidgetLet)]
        if item not in known:
            msg = f"No widget {item!r}; there are: {', '.join(known) or 'none'}"
            raise HeinzelError(msg)
        try:
            _VIEW_ID.validate_python(view)
        except ValidationError as exc:
            msg = f"{view!r} is no view's name: {_problems(exc)}"
            raise HeinzelError(msg) from exc
        chosen: dict[str, str] = {}
        for file, content in Config.load().layers:  # the user file alone, as `_in_user_file` reads
            if file.scope == "user":
                try:
                    table = Config(files=(), data=content).section(SECTION)
                    chosen = UiSettings.model_validate({"views": table.get("views", {})}).views
                except ValidationError as exc:
                    msg = f"`[{SECTION}] views` in {file.path} isn't valid; fix or remove it first"
                    raise HeinzelError(msg) from exc
        if chosen.get(item) != view:
            self._editor.write(VIEWS_KEY, {**chosen, item: view}, "user")
        return self.listing()

    def actions(self, item: str | None = None) -> list[ActionEntry]:
        """The actions, each with its effect and badge, or its problem; only `item` when given."""
        entries: list[ActionEntry] = []
        for contribution in self._pick(ActionLet, item):
            let = contribution.let
            assert isinstance(let, ActionLet)  # noqa: S101 - picked by kind
            badge, problem = None, None
            try:
                effect: Effect | None = self.resolve(contribution.record, let.effect)
            except Unusable as exc:
                effect, problem = None, str(exc)
            except Exception as exc:  # noqa: BLE001 - isolation boundary, as in _viewed
                effect, problem = None, f"{contribution.id} failed: {type(exc).__name__}"
            if problem is None and let.source is not None and let.badge is not None:
                badge, problem = self._viewed(
                    contribution.record, contribution.id, let.source, let.badge, _BADGE.validate_python
                )
            entries.append(
                ActionEntry(
                    **self._entry(contribution, problem),
                    label=let.label,
                    icon=let.icon,
                    icon_src=self.icon_src(contribution.record, let.plugin_icon),
                    effect=effect,
                    badge=badge,
                    badge_label=getattr(let, "badge_label", None),
                )
            )
        return entries

    def _prepared_view(self, record: ModuleRecord, let: ViewLet) -> ViewLet:
        let = let.prepared()
        if let.abi != 1 or not let.files or let.diagnostic:
            msg = "Build a compatible view bundle for this plugin before opening its view"
            raise Unusable(msg)
        if let.section is not None and let.section != record.qualname:
            msg = "A view may only claim its own module's Settings"
            raise Unusable(msg)
        if let.slot == "page" and let.route != f"/plugins/{record.qualname.replace('.', '/')}/{let.name}":
            msg = "A page view must use its owned /plugins/<module>/<view> route"
            raise Unusable(msg)
        self.source(record, let.source)
        return let

    def views(self) -> list[ViewEntry]:
        """Project installed active views; resolve sources through the ordinary operation boundary."""
        entries: list[ViewEntry] = []
        for record, declaration in self._kernel.lets(ViewLet):
            let = declaration
            problem, source = None, None
            actions: dict[str, Effect] = {}
            try:
                let = self._prepared_view(record, let)
                source = self._call(record, RunOperation(operation=let.source))
                choices = self.clicks.choices()
                actions = {
                    name: self.resolve(record, effect, view=True, choices=choices)
                    for name, effect in let.actions.items()
                }
            except Unusable as exc:
                problem = str(exc)
            except Exception as exc:  # noqa: BLE001 - isolate installed providers
                problem = f"View unavailable: {type(exc).__name__}"
            if problem is not None:
                source, actions = None, {}
            entries.append(
                ViewEntry(
                    id=f"{record.qualname}:{let.name}",
                    module=record.qualname,
                    plugin=None if record.origin.builtin else record.origin.distribution,
                    title=let.title,
                    icon_src=self.icon_src(record, let.plugin_icon),
                    fallback=let.fallback,
                    slot=let.slot,
                    order=let.order,
                    refresh=let.refresh,
                    abi=let.abi,
                    section=let.section,
                    route=let.route,
                    bundle=None if problem else f"/plugin-assets/{record.qualname}/{let.fingerprint}/{let.entry}",
                    styles=[]
                    if problem
                    else [
                        f"/plugin-assets/{record.qualname}/{let.fingerprint}/{name}"
                        for name, _ in let.files
                        if name.endswith(".css")
                    ],
                    actions=actions if not problem else {},
                    source=source,
                    problem=problem,
                )
            )
        return sorted(entries, key=lambda entry: (entry.order, entry.id))

    def navigation(self) -> list[NavEntry]:
        """Project active navigation declarations and generic legacy Settings entries without running sources."""
        entries = [self._navigation(record, let) for record, let in self._kernel.lets(NavLet)]
        claimed = [prefix for entry in entries if entry.settings for prefix in entry.settings.sections]
        seen: set[str] = set()
        for record, let in self._kernel.lets(SettingsLet):
            section = record.qualname
            if section in seen or any(section == prefix or section.startswith(f"{prefix}.") for prefix in claimed):
                continue
            seen.add(section)
            title = " ".join(
                clean_text(let.model.section_title or display_name(record.module.name, record.module.summary)).split()
            )
            fallback = NavLet(
                name="settings",
                title=(title or record.module.name)[:80],
                icon="code",
                settings=NavSettings(sections=(section,), group=_fallback_group(record)),
            )
            entries.append(self._navigation(record, fallback, declared=False))
        return sorted(entries, key=lambda entry: (entry.order, entry.id))

    def waiting(self) -> list[Waiting]:
        """The number on each sidebar entry that declares one, each isolated; the only place its source runs."""
        found: list[tuple[int, Waiting]] = []
        for record, let in self._kernel.lets(NavLet):
            source, count = _counts(let)
            if source is None or count is None:
                continue
            item = f"{record.qualname}:{let.name}"
            try:
                self._kept(record, source)
            except Unusable as exc:
                found.append((let.order, Waiting(id=item, problem=f"{item}: {exc}")))
                continue
            value, problem = self._viewed(record, item, source, count, _COUNT.validate_python)
            found.append((let.order, Waiting(id=item, count=value, problem=problem)))
        return [entry for _, entry in sorted(found, key=lambda pair: (pair[0], pair[1].id))]

    def _kept(self, record: ModuleRecord, name: str) -> OperationLet:
        """The source of a waiting number, which reads what the plugin keeps and never asks a service.

        It runs every minute for as long as the app is open.

        Raises:
            Unusable: If the operation can't be a source, or requires a capability.
        """
        operation = self.source(record, name)
        if operation.requires:
            needs = ", ".join(str(requirement) for requirement in operation.requires)
            msg = f"its source `{name}` requires {needs}; a waiting number is counted from what the plugin keeps"
            raise Unusable(msg)
        return operation

    def _navigation(self, record: ModuleRecord, let: NavLet, *, declared: bool = True) -> NavEntry:
        settings, sidebar, problem = let.settings, let.sidebar, None
        try:
            if settings is not None:
                self._navigation_settings(record, settings)
            if sidebar is not None:
                sidebar = self.resolve(record, sidebar)
        except Unusable as exc:
            settings, sidebar, problem = None, None, str(exc)
        except Exception as exc:  # noqa: BLE001 - isolate a provider, never expose an unexpected exception's text
            settings, sidebar, problem = None, None, f"{record.qualname}:{let.name} failed: {type(exc).__name__}"
        return NavEntry(
            id=f"{record.qualname}:{let.name}" if declared else f"{record.qualname}:@settings",
            module=record.qualname,
            declared=declared,
            plugin=None if record.origin.builtin else record.origin.distribution,
            title=let.title,
            icon=let.icon,
            icon_src=self.icon_src(record, let.plugin_icon),
            order=let.order,
            settings=settings,
            sidebar=sidebar,
            waiting_label=getattr(let, "waiting_label", None) if sidebar is not None else None,
            problem=problem,
        )

    def _navigation_settings(self, record: ModuleRecord, settings: NavSettings) -> None:
        for prefix in settings.sections:
            if prefix != record.qualname and not prefix.startswith(f"{record.qualname}."):
                msg = f"Settings prefix {prefix!r} is not owned by this module"
                raise Unusable(msg)
            owners = [
                owner
                for owner, _ in self._kernel.lets(SettingsLet)
                if owner.qualname == prefix or owner.qualname.startswith(f"{prefix}.")
            ]
            if not owners or any(owner.origin != record.origin for owner in owners):
                msg = f"Settings prefix {prefix!r} has no active settings owned by this provider"
                raise Unusable(msg)

    def problems(self) -> list[tuple[str, str]]:
        """What keeps a declaration from working, without running anything: `(id, problem)` for doctor."""
        found: list[tuple[str, str]] = []
        for kind in (StatusLet, ActionLet, WidgetLet):
            for contribution in self.contributions(kind):
                let = contribution.let
                try:
                    source = getattr(let, "source", None)
                    if source is not None:
                        self.source(contribution.record, source)
                    if isinstance(let, ActionLet):
                        self.resolve(contribution.record, let.effect)
                except Unusable as exc:
                    found.append((contribution.id, str(exc)))
                if isinstance(let, WidgetLet) and (missing := self.missing_page(contribution)):
                    found.append((contribution.id, missing))
        found.extend((entry.id, entry.problem) for entry in self.navigation() if entry.problem is not None)
        for record, nav in self._kernel.lets(NavLet):
            source, _ = _counts(nav)
            try:
                if source is not None:
                    self._kept(record, source)
            except Unusable as exc:
                found.append((f"{record.qualname}:{nav.name}", str(exc)))
        found.extend((entry.id, entry.problem) for entry in self.views() if entry.problem is not None)
        found.extend(self.icon_problems())
        return found

    def source(self, record: ModuleRecord, name: str) -> OperationLet:
        """The read-only operation `name` of `record`'s module that a view may read.

        Raises:
            Unusable: If there is none, it writes, takes a required argument, or the web head doesn't expose it.
        """
        operation = self._operation(record, name)
        if not operation.read_only:
            msg = f"its source `{name}` writes; a contribution reads a read-only operation"
            raise Unusable(msg)
        if not _on_head(operation, HEAD):
            msg = f"its source `{name}` isn't exposed on the web head, so the app may not show what it returns"
            raise Unusable(msg)
        if any(p.default is inspect.Parameter.empty for p in public_parameters(self._kernel, operation)):
            msg = f"its source `{name}` takes a required argument; a source is called without arguments"
            raise Unusable(msg)
        return operation

    def resolve(
        self,
        record: ModuleRecord,
        effect: Effect,
        *,
        view: bool = False,
        choices: Mapping[str, SaveOnClick] | None = None,
    ) -> Effect:
        """`effect` with what only the server may say: an operation's call, whether a command runs as typed.

        A plugin view's action (`view`) also gets how the app asks (ADR 0186); every other surface asks in a dialog.

        Raises:
            Unusable: If an operation effect names no operation of the module the web head exposes, or its arguments
                don't fit the operation.
        """
        if isinstance(effect, RunOperation):
            call = self._call(record, effect)
            if view:
                operation = self._operation(record, effect.operation)
                known = self.clicks.choices() if choices is None else choices
                call = self.clicks.consent(record, operation, call, known)
            return effect.model_copy(update={"call": call})
        if isinstance(effect, RunCommand):
            return effect.model_copy(update={"runs": self.runs(effect.command)})
        return effect

    def runs(self, command: str) -> bool:
        """Whether `command` names a read-only operation the CLI exposes, so the terminal may press Enter for it."""
        words = shlex.split(command)[1:]
        best: tuple[int, bool] = (0, False)
        for record, operation in self._kernel.lets(OperationLet):
            path = operation_path(self._kernel, record, operation)
            if len(path) > best[0] and tuple(words[: len(path)]) == path and _on_head(operation, "cli"):
                best = (len(path), operation.read_only)
        return best[1]

    def _call(self, record: ModuleRecord, effect: RunOperation) -> OperationCall:
        operation = self._operation(record, effect.operation)
        if not _on_head(operation, HEAD):
            msg = f"its operation `{effect.operation}` isn't exposed on the web head"
            raise Unusable(msg)
        parameters = {p.name: p for p in public_parameters(self._kernel, operation)}
        body = operation.private and not operation.read_only
        _check_names(effect, parameters, body=body)
        arguments: dict[str, JsonValue] = {}
        query: dict[str, str | bool | int | float] = {}
        for name, value in effect.arguments.items():
            try:
                adapter: TypeAdapter[Any] = TypeAdapter(parameters[name].annotation)
                validated = adapter.validate_python(value)
                arguments[name] = adapter.dump_python(validated, mode="json")
            except ValidationError as exc:
                msg = f"`{effect.operation}` argument {name}: {_problems(exc)}"
                raise Unusable(msg) from exc
            if not body:
                argument = arguments[name]
                if not isinstance(argument, str | bool | int | float):
                    msg = f"`{effect.operation}` structured argument {name} needs a private mutation with a JSON body"
                    raise Unusable(msg)
                query[name] = argument
        path = operation_path(self._kernel, record, operation)
        words = ["hz", *path]
        for name, value in arguments.items():
            text = value if isinstance(value, str) else json.dumps(value)
            words += [f"--{name.replace('_', '-')}", shlex.quote(text)]
        summary = next(iter((inspect.getdoc(operation.func) or operation.summary).splitlines()), operation.name)
        return OperationCall(
            method="GET" if operation.read_only else "POST",
            path="/" + "/".join(path),
            query=query,
            body=arguments if body else None,
            command=" ".join(words),
            summary=summary,
            read_only=operation.read_only,
            confirm=effect.confirm,
            confirm_detail=effect.confirm_detail,
            show_command=effect.show_command,
            # A process whose files were replaced under it may still hold the classes without these.
            **{
                word: getattr(effect, word, None)
                for word in ("saving", "saved", "not_saved")
                if word in OperationCall.model_fields
            },
        )

    def _operation(self, record: ModuleRecord, name: str) -> OperationLet:
        for owner, operation in self._kernel.lets(OperationLet):
            if owner.qualname == record.qualname and operation.name == name:
                if not self._kernel.available(operation.func):
                    msg = f"`{name}` needs a module that is turned off"
                    raise Unusable(msg)
                return operation
        msg = f"module {record.qualname} has no operation `{name}`"
        raise Unusable(msg)

    def _pick[L: ContributionLet](self, kind: type[L], item: str | None) -> list[Contribution]:
        found = self.contributions(kind)
        if item is None:
            return found
        item = self.current(item)
        picked = [c for c in found if c.id == item]
        if not picked:
            known = ", ".join(c.id for c in found) or "none"
            msg = f"No contribution {item!r}; there are: {known}"
            raise HeinzelError(msg)
        return picked

    def _viewed(
        self, record: ModuleRecord, item: str, source: str, view: Callable[[Any], Any], shape: Callable[[Any], Any]
    ) -> tuple[Any, str | None]:
        """The view of the source's result, checked against its shape; or None and why, never a traceback."""
        try:
            operation = self.source(record, source)
            result = self._kernel.invoke(operation)
            value = view(result)
            if isinstance(value, BaseModel):
                value = value.model_dump()  # validated again below, so a model built without checks can't pass
            return shape(value), None
        except Unusable as exc:
            return None, f"{item}: {exc}"
        except HeinzelError as exc:
            return None, _safe(f"{item}: {exc}")
        except ValidationError as exc:
            return None, _safe(f"{item} returned something the app can't show: {_problems(exc)}")
        except Exception as exc:  # noqa: BLE001 - isolation boundary: one broken contribution never breaks the others
            return None, f"{item} failed: {type(exc).__name__}"

    def _with_effects[T: BaseModel](self, record: ModuleRecord, value: T) -> tuple[T | None, str | None]:
        """`value` with every effect in it resolved; None and why when one can't work."""
        try:
            # A web-owned operation can hot-apply settings without changing the startup Settings snapshot. Project
            # sign-in links only for origins the live listener currently accepts; CLI/MCP keep their configured set.
            sign_in_origins = self._kernel.settings.ui_allowed_origins
            try:
                runtime = self._kernel.resolve(LocalWebRuntime)
                if runtime.port is not None:
                    sign_in_origins = runtime.loaded_origins
            except HeinzelError:
                pass  # This kernel hosts no web listener, so only its configured origins are valid.
            return map_effects(
                value,
                lambda effect: self.resolve(record, effect),
                sign_in_origins=sign_in_origins,
            ), None
        except Unusable as exc:
            return None, f"{record.qualname}: {exc}"
        except Exception as exc:  # noqa: BLE001 - isolation boundary, as in _viewed
            return None, f"{record.qualname} failed: {type(exc).__name__}"

    def icon_src(self, record: ModuleRecord, name: str | None) -> str | None:
        """Where the app loads the module's own icon `name`, or None: the closed icon shows then."""
        return plugin_icons.plugin_icon_url(self._kernel.modules, record, name)

    def icon_problems(self) -> list[tuple[str, str]]:
        """Icons a plugin declares or ships that can't be drawn, as `(id, problem)`."""
        declared: dict[str, set[str]] = {}
        lets: list[tuple[ModuleRecord, ActionLet | NavLet | ViewLet]] = [
            *self._kernel.lets(ActionLet),
            *self._kernel.lets(NavLet),
            *self._kernel.lets(ViewLet),
        ]
        for record, let in lets:
            if let.plugin_icon is not None:
                declared.setdefault(record.qualname, set()).add(let.plugin_icon)
        return [
            (f"{record.qualname}:icons/{name}.svg", problem)
            for record in self._kernel.modules
            if not record.origin.builtin
            for name, problem in plugin_icons.plugin_icon_problems(
                self._kernel.modules, record, declared.get(record.qualname, set())
            )
        ]

    def _entry(self, contribution: Contribution, problem: str | None) -> dict[str, Any]:
        record = contribution.record
        return Entry(
            id=contribution.id,
            module=record.qualname,
            plugin=None if record.origin.builtin else record.origin.distribution,
            order=contribution.let.order,
            refresh=int(contribution.let.refresh.total_seconds()),
            slots=self.slots(contribution),
            problem=problem,
        ).model_dump()


def _widget_title(widget: object, name: str) -> str:
    """The widget's own title when it has one, else its name in words."""
    own = getattr(widget, "title", None)
    return (
        " ".join(str(own).split())[:80] if isinstance(own, str) and own.strip() else name.replace("-", " ").capitalize()
    )


def _carried(chosen: dict[str, dict[Slot, bool]], replaced: Mapping[str, str]) -> dict[str, dict[Slot, bool]]:
    """`chosen` with each retired id's choices under the id that replaced it; a choice made for the new id wins."""
    for old, new in replaced.items():
        if old in chosen:
            chosen[new] = {**chosen.pop(old), **chosen.get(new, {})}
    return chosen


def _check_names(effect: RunOperation, parameters: Mapping[str, inspect.Parameter], *, body: bool) -> None:
    """Fixed arguments and typed inputs name the operation's parameters once each, and cover the required ones.

    Raises:
        Unusable: If a name is unknown, typed into an operation without a JSON body, both fixed and typed, or missing.
    """
    if unknown := sorted((set(effect.arguments) | set(effect.inputs)) - set(parameters)):
        msg = f"`{effect.operation}` takes no argument {', '.join(unknown)}"
        raise Unusable(msg)
    if effect.inputs and not body:
        msg = f"`{effect.operation}` takes what a person types only as a private mutation with a JSON body"
        raise Unusable(msg)
    if both := sorted(set(effect.arguments) & set(effect.inputs)):
        msg = f"`{effect.operation}` argument {', '.join(both)} is both fixed and typed"
        raise Unusable(msg)
    given = set(effect.arguments) | set(effect.inputs)
    if missing := sorted(n for n, p in parameters.items() if p.default is inspect.Parameter.empty and n not in given):
        msg = f"`{effect.operation}` needs {', '.join(missing)}"
        raise Unusable(msg)


def _fallback_group(record: ModuleRecord) -> Literal["preferences", "organisation"]:
    """Where an undeclared Settings page goes: a layer is part of the organisation, the rest are preferences."""
    return "organisation" if any(isinstance(let, LayerLet) for let in record.module.lets) else "preferences"
