"""Module: the unit of functionality in Heinzelmännchen.

A module is a package whose `__init__.py` declares `module = Module(...)`. Packages below it that declare their own
`module` become its submodules. The kernel finds them on its own; nothing has to be registered by hand.
"""

import inspect
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, overload

from pydantic import BaseModel
from rich.console import RenderableType

from heinzel.kernel._config import ConfigEditor, ModuleSettings
from heinzel.kernel._duration import parse_duration
from heinzel.kernel._layers import LayerLet
from heinzel.kernel._lets import (
    NAME_PATTERN,
    SETUP_PHASES,
    Audience,
    CatchUp,
    Check,
    CredentialLet,
    HealthLet,
    InfoLet,
    JobLet,
    Let,
    OperationLet,
    ProviderLet,
    RequirementLet,
    ServiceLet,
    SettingsLet,
    SetupLet,
    SetupPhase,
    host_of,
    served_modes,
)
from heinzel.kernel._prerequisites import Homebrew, ManualInstall, PrerequisiteContext, PrerequisiteLet
from heinzel.kernel._prompter import Prompter
from heinzel.kernel._sign_in import Grant, SignInLet, SignInProvider, grants_of
from heinzel.kernel._spec import hookimpl
from heinzel.kernel.ai._agent_writes import AgentWrites, ByArguments
from heinzel.kernel.ai._capabilities import CAPABILITIES, Mode, Requirement, parse_requirements
from heinzel.kernel.ai._playbooks import (
    AssetType,
    ChatDraftTemplate,
    ContractTemplate,
    PlaybookLet,
    PlaybookSetup,
    templates_in,
)
from heinzel.kernel.ai._skills import SkillLet, skills_in
from heinzel.kernel.look._contributions import (
    MAX_PER_MODULE,
    ORDER_DEFAULT,
    ActionLet,
    ContributionLet,
    Icon,
    Navigate,
    NavLet,
    NavSettings,
    OpenUrl,
    RunCommand,
    RunOperation,
    Slot,
    StatusLet,
    View,
    WidgetLet,
)
from heinzel.kernel.look._soundscapes import Soundscape, SoundscapeLet, sourced_soundscapes
from heinzel.kernel.look._theme_signals import SignalLet, ThemeSignals
from heinzel.kernel.look._themes import Theme, ThemeLet, sourced_themes
from heinzel.kernel.look._views import ViewLet, ViewSlot
from heinzel.spec._module_registrations import SERVICE_PATTERN, CodeRegistrations

# The historical namespace: the registrations moved to `heinzel.spec._module_registrations`, the names stay here.
__all__ = [
    "COMMANDS",
    "RESERVED_NAMES",
    "SERVICE_PATTERN",
    "SETUP",
    "AgentWrites",
    "Audience",
    "BaseModel",
    "ByArguments",
    "CatchUp",
    "Check",
    "CredentialLet",
    "HealthLet",
    "InfoLet",
    "JobLet",
    "Literal",
    "Mode",
    "Module",
    "ModuleSettings",
    "OperationLet",
    "ProviderLet",
    "RenderableType",
    "Requirement",
    "ServiceLet",
    "SettingsLet",
    "datetime",
    "host_of",
    "served_modes",
]

RESERVED_NAMES = frozenset({"hz", "capabilities", "setup", "join"})
"""Names a module can't take: the kernel's and the capability bindings' tables, `hz setup` and `hz join`."""
SETUP = "setup"
"""The top-level command that runs modules' setup steps (ADR 0032), so no module may take its name."""
COMMANDS = frozenset({SETUP, "join"})
"""Reserved names that are top-level commands of the CLI head."""


def _named(name: str | None, view: Callable[..., Any]) -> str:
    return name or getattr(view, "__name__", "view").strip("_").replace("_", "-")


class Module(CodeRegistrations):
    """Declares a module and collects the lets it advertises.

    Example:
        ```python
        module = Module("example", "Show how a Heinzelmännchen module is built.")


        @module.operation
        def hello(name: Annotated[str, Field(description="Who to greet.")] = "world") -> str:
            \"\"\"Greet someone.\"\"\"
            return f"Hello, {name}!"
        ```
    """

    def __init__(  # noqa: PLR0913 - explicit, independent module declarations
        self,
        name: str,
        summary: str,
        *,
        essential: bool = False,
        requires: Iterable[str] = (),
        renamed_from: str | None = None,
        inspects: Iterable[str] = (),
    ) -> None:
        """Declare a module.

        Args:
            name: Lowercase, dash-separated name; becomes the command group and the prefix of tool names.
            summary: One sentence on what the module is for.
            essential: Can't be disabled; for the few built-ins needed to repair a broken setup (`system`).
            requires: Capabilities the whole module reads (ADR 0028), e.g. `["tracker:read", "documents:read"]`;
                `write` is declared on the publish operation that writes, never here.
            inspects: Offline adapter inventory grants, e.g. `["ai-access:read"]`; never bound handles, live
                actions or health requirements (ADR 0130).
            renamed_from: The module's old name, for the one minor release both work (ADR 0051): its settings table
                and `HZ_<OLD>__*` variables fill in what the new ones don't set, and the daemon runs a job asked for
                by its old id. Old command paths are each operation's `aliases`.

        Raises:
            ValueError: If the name or the old name is not a valid module name or is reserved, or a requirement is
                malformed or writes.
        """
        if not NAME_PATTERN.fullmatch(name):
            msg = f"Module name {name!r} must match {NAME_PATTERN.pattern}"
            raise ValueError(msg)
        if name in RESERVED_NAMES:
            what = f"the command `hz {name}`" if name in COMMANDS else f"`[{name}]`, a kernel configuration table"
            msg = f"Module name {name!r} is reserved: it is {what}"
            raise ValueError(msg)
        if renamed_from is not None and (not NAME_PATTERN.fullmatch(renamed_from) or renamed_from in RESERVED_NAMES):
            msg = f"Module {name!r} can't be renamed from {renamed_from!r}: not a module name a module could have had"
            raise ValueError(msg)
        requirements = parse_requirements(requires)
        if writes := [str(r) for r in requirements if "write" in r.modes]:
            msg = (
                f"Module {name!r} can't require {', '.join(writes)}: declare write on the publish operation that "
                f"writes, `@module.operation(read_only=False, requires=[...])`"
            )
            raise ValueError(msg)
        self.inspects = parse_requirements(inspects)
        for inspection in self.inspects:
            capability = CAPABILITIES[inspection.capability]
            if (
                inspection.adapter
                or ("read" not in inspection.modes or "write" in inspection.modes)
                or not capability.inspection_methods
            ):
                msg = f"Module {name!r} inspection {inspection} must name an unpinned read inventory capability"
                raise ValueError(msg)
        self.name = name
        self.summary = summary
        self.essential = essential
        self.renamed_from = renamed_from
        self._lets: list[Let] = []
        for requirement in requirements:
            self.add(RequirementLet(name=requirement.capability, requirement=requirement))

    @property
    def lets(self) -> tuple[Let, ...]:
        """Everything this module advertises, in declaration order."""
        return tuple(self._lets)

    def add(self, let: Let) -> None:
        """Advertise a let. The decorators below cover the common kinds.

        Raises:
            ValueError: If the module already advertises a let of the same kind and name.
        """
        if any(type(existing) is type(let) and existing.name == let.name for existing in self._lets):
            msg = f"Module {self.name!r} already has a {type(let).__name__} named {let.name!r}"
            raise ValueError(msg)
        self._lets.append(let)

    def sign_in[F: Callable[..., SignInProvider]](self, *, grants: Iterable[Grant]) -> Callable[[F], F]:
        """Advertise the connector's sign-in: a provider that runs its vendor's own flow for the person (ADR 0136).

        The kernel builds the provider from the decorated class or function, injecting its parameters, only when
        `hz system connector` needs it. `grants` are what the sign-in can ask for, each with its plain-words
        explanation and vendor scopes; a first sign-in asks for the `default` ones, any other only when the person
        allows it. Once per module.

        Args:
            grants: Every grant the sign-in can ask for.

        Raises:
            ValueError: If a grant is malformed, a name repeats, there are none, or the module already has a sign-in.
        """
        declared = grants_of(grants)

        def decorate(target: F) -> F:
            self.add(SignInLet(name=self.name, factory=target, grants=declared))
            return target

        return decorate

    def prerequisite(  # noqa: PLR0913 - a declaration's complete portable metadata
        self,
        name: str,
        *,
        purpose: str,
        linux: ManualInstall,
        macos: Homebrew | ManualInstall | None = None,
        title: str = "",
        when: PrerequisiteContext = "setup",
        version_args: tuple[str, ...] = ("--version",),
        minimum_version: str | None = None,
        requires_apple_developer_tools: bool = False,
        condition: str = "",
        needed: Callable[..., bool] | None = None,
    ) -> PrerequisiteLet:
        """Declare an external tool once for installation, setup, doctor and generated documentation.

        `needed` is an optional injected read-only predicate; `condition` explains it without executing it when
        exporting documentation. This declaration neither starts a program nor replaces the module's setup step.
        `requires_apple_developer_tools` marks the tool's macOS /usr/bin launcher; other copies need no such guard.

        Raises:
            ValueError: If the declaration is invalid or this module already declares the executable.
            TypeError: If the Apple developer-tools flag is not a boolean.
        """
        prerequisite = PrerequisiteLet(
            name=name,
            purpose=purpose,
            linux=linux,
            macos=macos,
            title=title,
            when=when,
            version_args=version_args,
            minimum_version=minimum_version,
            requires_apple_developer_tools=requires_apple_developer_tools,
            condition=condition,
            needed=needed,
        )
        self.add(prerequisite)
        return prerequisite

    @overload
    def setup[F: Callable[..., Any]](self, func: F, /) -> F: ...

    @overload
    def setup[F: Callable[..., Any]](
        self, /, *, required: bool = False, phase: SetupPhase = "connect"
    ) -> Callable[[F], F]: ...

    def setup[F: Callable[..., Any]](
        self, func: F | None = None, /, *, required: bool = False, phase: SetupPhase = "connect"
    ) -> F | Callable[[F], F]:
        """Advertise the module's interactive setup step (ADR 0032): `hz setup <module>`, and part of `hz setup`.

        The function asks for `Prompter` and whatever else it needs by type, like an operation, and writes through
        `ConfigEditor` and `Credentials`. Its docstring is required: the first line introduces the step.

        Args:
            func: The function, when used as a bare decorator.
            required: `hz setup` runs it without offering to skip it; optional steps can be skipped.
            phase: Where in `hz setup` it runs: `identity`, `membership`, `connect` (the default: tools, credentials,
                bindings), `work` or `run` (ADR 0032, amended).

        Raises:
            ValueError: If the docstring is missing, the phase unknown, or the module already has a step.
        """
        if phase not in SETUP_PHASES:
            msg = f"Setup phase {phase!r} is not one of {', '.join(SETUP_PHASES)}"
            raise ValueError(msg)

        def decorate(target: F) -> F:
            summary = inspect.getdoc(target)
            if not summary:
                msg = f"Setup step {target.__qualname__} needs a docstring; it introduces the step."
                raise ValueError(msg)
            self.add(
                SetupLet(name=self.name, func=target, summary=summary.splitlines()[0], required=required, phase=phase)
            )
            return target

        return decorate(func) if func is not None else decorate

    def playbook(  # noqa: PLR0913 - independent playbook declarations remain explicit
        self,
        summary: str,
        *,
        assets: Iterable[AssetType] = (),
        templates: Iterable[Path | ContractTemplate] = (),
        chat_drafts: Iterable[ChatDraftTemplate] = (),
        defaults: Mapping[str, Any] | None = None,
        setup: bool = True,
    ) -> PlaybookLet:
        """Advertise the module's playbook (ADR 0037): asset types, template contracts and recommended settings.

        Data only, one per module: `hz heinzel playbooks` lists it, `hz heinzel discover` evaluates its hints
        through read-only capability handles, and `hz heinzel new --template <module>:<name>` writes its templates.
        Unless `setup` is False, it also declares the module's setup step (ADR 0032): `hz setup <module>` and
        `hz setup` propose the recommended settings, the assets the hints find and the templates, and apply only what
        the person accepts. A module with its own setup step passes `setup=False` and asks for `PlaybookSetup` in it.

        Args:
            summary: What the playbook is for, in one sentence.
            assets: The asset types it knows, with discovery hints.
            templates: Template contracts: `ContractTemplate`s, `*.prose.md` files or directories of them, typically
                `Path(__file__).parent / "templates"`; read now, at import.
            chat_drafts: Bounded untrusted text for chat preview and proposals, never legacy workflow templates.
            defaults: Recommended settings by `<section>.<key>`, e.g. `{"capabilities.tracker": "github"}`.
            setup: Declare the module's setup step that walks through the playbook.

        Raises:
            ValueError: If the playbook is malformed or the module already has one.
            OSError: If a template file can't be read.
        """
        if setup and any(isinstance(existing, SetupLet) for existing in self._lets):
            msg = (
                f"Module {self.name!r} already has a setup step; pass module.playbook(..., setup=False) and ask "
                "for heinzel.kernel.PlaybookSetup in it"
            )
            raise ValueError(msg)
        let = PlaybookLet(
            name=self.name,
            summary=summary,
            assets=tuple(assets),
            templates=templates_in(templates),
            chat_drafts=tuple(chat_drafts),
            defaults=dict(defaults or {}),
        )
        self.add(let)
        if setup:

            def walk(playbooks: PlaybookSetup, prompter: Prompter, editor: ConfigEditor) -> None:
                playbooks.run(let, prompter, editor)

            walk.__doc__ = f"Playbook: {let.summary}"
            walk.__qualname__ = f"{self.name}.playbook_setup"
            self.setup(walk)
        return let

    def layer(self, *, parent: str | None = None, site: str | None = None, roles: Iterable[str] = ()) -> LayerLet:
        """Declare that this module's plugin is a layer of a company's tree (ADR 0040); once per module.

        Layers are untyped: a layer without a parent is the root (the company), and company, org, site and team are
        labels hz derives from where a layer sits. Name a layer by its path from the root, joined with dashes
        (`acme`, `acme-payments`, `acme-payments-checkout`, `acme-lisbon`), so its name says where it sits; doctor
        hints at a name that doesn't. List the parent's and the site's plugins as dependencies of this one, so
        installing a team installs its stack.

        Example:
            ```python
            module = Module("acme-payments-checkout", "The Checkout team of Acme Payments.")
            module.layer(parent="acme-payments", site="acme-lisbon", roles=["checkout-captain"])
            ```

        Args:
            parent: The module name of the layer above, e.g. `acme-payments`; none for the root.
            site: The module name of a site layer this layer is at, e.g. `acme-lisbon`; a site sits beside the org
                tree, under the company, and is never one of this layer's parents.
            roles: Roles this layer adds to the core vocabulary for everyone whose stack includes it.

        Raises:
            ValueError: If the module is a layer already (a layer has one parent), a name is malformed, or the layer
                is its own parent or site, or its parent is its site.
        """
        if any(isinstance(existing, LayerLet) for existing in self._lets):
            msg = f"Module {self.name!r} is a layer already; a layer has one parent and at most one site"
            raise ValueError(msg)
        let = LayerLet(name=self.name, parent=parent, site=site, roles=tuple(roles))
        self.add(let)
        return let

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
        for theme, directory in sourced_themes(source):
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
        for soundscape, directory in sourced_soundscapes(source):
            let = SoundscapeLet(name=soundscape.name, soundscape=soundscape, directory=directory)
            self.add(let)
            lets.append(let)
        return tuple(lets)

    def skill(self, source: Path) -> tuple[SkillLet, ...]:
        """Offer skills (ADR 0061): a skill's directory with a `SKILL.md`, or a directory of them.

        Data only, read and checked now, at import: `hz system skill list` lists them, Pydantic AI turns and MCP
        clients read them through `Skills`, and `hz system skill export` hands chosen ones to Claude Code. Of two
        modules offering a skill of the same name, the more specific layer of the person's stack wins (ADR 0040); a
        plugin outside the stack never hides a core skill. Scripts a skill ships are text: nothing in hz runs them.

        Example:
            ```python
            module.skill(Path(__file__).parent / "skills")
            ```

        Raises:
            ValueError: If a skill breaks a rule of ADR 0061 (frontmatter, sizes, text only, links, a secret, its
                name), or the module already offers a skill of that name.
        """
        lets: list[SkillLet] = []
        for skill, directory in skills_in(source):
            let = SkillLet(name=skill.name, skill=skill, directory=directory)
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
        interval = parse_duration(every)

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
        interval = parse_duration(refresh)

        def decorate(view: F) -> F:
            let = StatusLet(
                name=_named(name, view),
                source=source,
                view=view,
                order=order,
                refresh=interval,
                slots=dict(slots or {"footer": True}),
            )
            self._contribute("status", let)
            return view

        return decorate

    def widget[F: View](
        self, *, source: str, name: str | None = None, order: int = ORDER_DEFAULT, refresh: str | timedelta = "5m"
    ) -> Callable[[F], F]:
        """Add a widget to the web app's Today screen (ADR 0056): a pure view over one of this module's operations.

        Like `status`, but the view returns a card, list, metric, progress or graphic widget, or None.

        Args:
            source: The operation's name in this module, e.g. `clock`.
            name: The widget's name; defaults to the view's name with underscores as dashes.
            order: Where it sits, 0 to 1000, lower first; 500 by default.
            refresh: How often the app asks again, 60s to 1d; `5m` by default.

        Raises:
            ValueError: If the name, source, order or refresh is invalid, or the module offers four widgets already.
        """
        interval = parse_duration(refresh)

        def decorate(view: F) -> F:
            let = WidgetLet(
                name=_named(name, view), source=source, view=view, order=order, refresh=interval, slots={"today": True}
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
        refresh: str | timedelta = "60s",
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
            effect: What a click does: `Navigate`, `OpenUrl`, `RunOperation` (an operation of this module; one that
                writes runs only after the person confirms the exact call) or `RunCommand`.
            order: Where it sits, 0 to 1000, lower first.
            source: A read-only operation of this module whose result `badge` views.
            badge: A pure function of `source`'s result returning a count, up to four characters, or None.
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
            refresh=parse_duration(refresh),
            slots={"header": True},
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
    ) -> ViewLet:
        """Declare a checked local factory bundle using the shared view SDK (ADR 0094).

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
    ) -> NavLet:
        """Declare checked Settings/sidebar metadata; no new page or plugin renderer is registered (ADR 0072).

        Settings prefixes must belong to this module or its descendants and have active settings. The consumer
        verifies them after discovery, resolves any sidebar operation through the same contribution effect gate,
        and omits unavailable providers. Existing Settings declarations retain a generic compatibility entry.

        Raises:
            ValueError: If a value or target is invalid, the name is duplicated, or four entries already exist.
        """
        let = NavLet(name=name, title=title, icon=icon, order=order, settings=settings, sidebar=sidebar)
        self._contribute("nav", let)
        return let

    def _contribute(self, kind: str, let: ContributionLet | NavLet) -> None:
        limit = MAX_PER_MODULE[kind]
        if sum(isinstance(existing, type(let)) for existing in self._lets) >= limit:
            msg = f"Module {self.name!r} offers {limit} {kind} contributions already, the most one module may"
            raise ValueError(msg)
        self.add(let)

    @hookimpl
    def heinzel_lets(self) -> Sequence[Let]:
        """Hand the lets to the kernel."""
        return self.lets

    def __repr__(self) -> str:
        """Show the name and what the module advertises."""
        return f"Module({self.name!r}, lets={[let.name for let in self._lets]})"
