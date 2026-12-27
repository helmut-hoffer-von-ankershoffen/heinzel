"""Module: the unit of functionality in Heinzelmännchen.

A module is a package whose `__init__.py` declares `module = Module(...)`. Packages below it that declare their own
`module` become its submodules. The kernel finds them on its own; nothing has to be registered by hand.
"""

import inspect
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, overload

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
    OptionsLet,
    ProviderLet,
    RequirementLet,
    ServiceLet,
    SettingsLet,
    SetupLet,
    SetupPhase,
    WorldLet,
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
from heinzel.services.ai._module_registrations import AiRegistrations
from heinzel.services.look._module_registrations import LookRegistrations, contribution_name
from heinzel.spec._model import BaseModel
from heinzel.spec._module_registrations import SERVICE_PATTERN, CodeRegistrations
from heinzel.spec._private_data import data_of, data_problem

# The historical namespace: the registrations moved to `heinzel.spec._module_registrations` and
# `heinzel.services.ai._module_registrations` and `heinzel.services.look._module_registrations`; the names stay here.
__all__ = [
    "COMMANDS",
    "MAX_PER_MODULE",
    "ORDER_DEFAULT",
    "RESERVED_NAMES",
    "SERVICE_PATTERN",
    "SETUP",
    "SETUP_PHASES",
    "ActionLet",
    "AgentWrites",
    "Any",
    "AssetType",
    "Audience",
    "BaseModel",
    "ByArguments",
    "Callable",
    "CatchUp",
    "ChatDraftTemplate",
    "Check",
    "ConfigEditor",
    "ContractTemplate",
    "ContributionLet",
    "CredentialLet",
    "HealthLet",
    "Icon",
    "InfoLet",
    "JobLet",
    "Literal",
    "Mapping",
    "Mode",
    "Module",
    "ModuleSettings",
    "NavLet",
    "NavSettings",
    "Navigate",
    "OpenUrl",
    "OperationLet",
    "OptionsLet",
    "Path",
    "PlaybookLet",
    "PlaybookSetup",
    "Prompter",
    "ProviderLet",
    "RenderableType",
    "Requirement",
    "RunCommand",
    "RunOperation",
    "ServiceLet",
    "SettingsLet",
    "SetupLet",
    "SetupPhase",
    "SignalLet",
    "SkillLet",
    "Slot",
    "Soundscape",
    "SoundscapeLet",
    "StatusLet",
    "Theme",
    "ThemeLet",
    "ThemeSignals",
    "View",
    "ViewLet",
    "ViewSlot",
    "WidgetLet",
    "WorldLet",
    "_named",
    "datetime",
    "host_of",
    "inspect",
    "overload",
    "parse_duration",
    "served_modes",
    "skills_in",
    "sourced_soundscapes",
    "sourced_themes",
    "templates_in",
    "timedelta",
]

RESERVED_NAMES = frozenset({"hz", "capabilities", "setup", "join"})
"""Names a module can't take: the kernel's and the capability bindings' tables, `hz setup` and `hz join`."""
SETUP = "setup"
"""The top-level command that runs modules' setup steps (ADR 0032), so no module may take its name."""
COMMANDS = frozenset({SETUP, "join"})
"""Reserved names that are top-level commands of the CLI head."""
_named = contribution_name
"""The historical name of a contribution's default name; the look registrations read it here at call time."""


class Module(CodeRegistrations, AiRegistrations, LookRegistrations):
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
        self._refuse_click_with_module_requires(let)
        self._refuse_data_beside_module_requires(let)
        self._lets.append(let)

    def _refuse_click_with_module_requires(self, let: Let) -> None:
        """Refuse `consent="click"` in a module that requires any capability (ADR 0186).

        The operation's own `requires=` is checked by the operation; the module's apply to it too, in either order.

        Raises:
            ValueError: If a click operation joins a module with requirements, or a requirement joins one with a
                click operation.
        """
        if isinstance(let, OperationLet) and let.consent == "click":
            clicks, needs = [let.name], [str(r.requirement) for r in self._lets if isinstance(r, RequirementLet)]
        elif isinstance(let, RequirementLet):
            clicks = [o.name for o in self._lets if isinstance(o, OperationLet) and o.consent == "click"]
            needs = [str(let.requirement)]
        else:
            return
        if clicks and needs:
            msg = (
                f"Operation {clicks[0]!r} can't save on a click: it requires {', '.join(needs)} (module requires=); "
                f'a click may touch only the plugin\'s own data. consent="click" is for a small private write the '
                f"person makes for themselves and can undo"
            )
            raise ValueError(msg)

    def _refuse_data_beside_module_requires(self, let: Let) -> None:
        """Refuse an operation that calls its data by another name than what the module requires (ADR 0193).

        Raises:
            ValueError: If the person would be asked about less than what the operation can read, in either order.
        """
        lets = (*self._lets, let)
        if needs := [each.requirement for each in lets if isinstance(each, RequirementLet)]:
            for each in lets:
                if isinstance(each, OperationLet) and (problem := data_problem(each.name, data_of(each), needs)):
                    raise ValueError(problem)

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

    @hookimpl
    def heinzel_lets(self) -> Sequence[Let]:
        """Hand the lets to the kernel."""
        return self.lets

    def __repr__(self) -> str:
        """Show the name and what the module advertises."""
        return f"Module({self.name!r}, lets={[let.name for let in self._lets]})"
