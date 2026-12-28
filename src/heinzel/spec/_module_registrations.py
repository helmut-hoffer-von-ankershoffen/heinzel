"""The operation, job, provider and other code registrations of `Module` (refactor 0.9.59, K1e1).

`heinzel.kernel._module.Module` inherits them and stays the published class. The checks read `NAME_PATTERN`,
`SERVICE_PATTERN`, `parse_duration`, `parse_requirements`, `served_modes` and `host_of` on `heinzel.kernel._module` at
call time when it is loaded, so setting one there (a test's `monkeypatch`) still applies.
"""

import inspect
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, cast, overload

from pydantic import BaseModel
from rich.console import RenderableType

from heinzel.spec._agent_write_policy import AgentWrites, ByArguments
from heinzel.spec._basic_lets import CredentialLet, InfoLet, Let, OptionsLet, ServiceLet
from heinzel.spec._capability_types import Mode, Requirement, parse_requirements
from heinzel.spec._config import ModuleSettings
from heinzel.spec._duration import parse_duration
from heinzel.spec._health import Check, HealthLet
from heinzel.spec._lets import (
    NAME_PATTERN,
    Audience,
    CatchUp,
    Consent,
    JobLet,
    OperationLet,
    ProviderLet,
    RequirementLet,
    SettingsLet,
    host_of,
    served_modes,
)
from heinzel.spec._private_data import DataKind
from heinzel.spec._world import World, WorldLet

_PUBLISHED_MODULE = "heinzel.kernel._module"
SERVICE_PATTERN = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$")
"""A qualified module name a credential may be kept under, e.g. `system.credential`."""


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


class CodeRegistrations:
    """`Module`'s decorators for code it advertises: operations, jobs, services, adapters, settings, info, health."""

    name: str
    _lets: list[Let]

    if TYPE_CHECKING:

        def add(self, let: Let) -> None:
            """Advertise a let; `Module.add`."""

    @overload
    def operation[F: Callable[..., Any]](self, func: F, /) -> F: ...

    @overload
    def operation[F: Callable[..., Any]](
        self,
        /,
        *,
        name: str | None = None,
        read_only: bool = True,
        private: bool = False,
        render: Callable[[Any], RenderableType] | None = None,
        exit_code: Callable[[Any], int] | None = None,
        heads: Iterable[str] | None = None,
        requires: Iterable[str] = (),
        optional: bool = False,
        health_on_demand: bool = False,
        health_feature: str = "",
        audience: Audience = "expert",
        aliases: Iterable[str] = (),
        agents: AgentWrites | ByArguments | None = None,
        request_body_limit: int | None = None,
        reversible: bool = False,
        destructive: bool = False,
        consent: Consent = "confirm",
        data: DataKind | None = None,
        contained: bool = False,
    ) -> Callable[[F], F]: ...

    def operation[F: Callable[..., Any]](  # noqa: PLR0913 - keyword-only options of a decorator
        self,
        func: F | None = None,
        /,
        *,
        name: str | None = None,
        read_only: bool = True,
        private: bool = False,
        render: Callable[[Any], RenderableType] | None = None,
        exit_code: Callable[[Any], int] | None = None,
        heads: Iterable[str] | None = None,
        requires: Iterable[str] = (),
        optional: bool = False,
        health_on_demand: bool = False,
        health_feature: str = "",
        audience: Audience = "expert",
        aliases: Iterable[str] = (),
        agents: AgentWrites | ByArguments | None = None,
        request_body_limit: int | None = None,
        reversible: bool = False,
        destructive: bool = False,
        consent: Consent = "confirm",
        data: DataKind | None = None,
        contained: bool = False,
    ) -> F | Callable[[F], F]:
        """Advertise a function as an operation. Its docstring is required: it becomes the help text.

        Args:
            func: The function, when used as a bare decorator.
            name: Operation name; defaults to the function name with underscores as dashes.
            read_only: False if the operation changes state; heads use this for confirmations and default HTTP verbs.
            private: Require authenticated identity; hide from unauthenticated network heads.
            render: How human-facing heads present the result; the JSON form is the default.
            exit_code: Maps the result to an exit code for heads that have one; 0 when not given.
            heads: Restrict the operation to these heads, e.g. `{"cli"}` for interactive ones; all heads by default.
            requires: Capabilities it asks for by type besides its module's (ADR 0028), e.g. `["tracker:read"]`;
                `write` modes only with `read_only=False`.
            optional: True if it does without its own `requires` when nothing serves them, asking
                `CapabilityView.serves` first: an unmet one is then no doctor finding, and its handle refuses only
                when called. Read-only operations only.
            health_on_demand: Health-only deferral of own unpinned requirements when explicitly unbound.
                Runtime validation and injection remain mandatory; this does not make execution optional.
            health_feature: Health only: the feature flag or switch the own requirements belong to. Listed only while
                it is on; unmet for want of an adapter or a mode, they are no finding. Execution is unchanged.
            audience: `everyday` to list it in help, completion and the web app's navigation for everyone; `expert`
                (the default) lists it in expert mode only. It runs either way (ADR 0041).
            aliases: Deprecated old CLI/MCP paths retained for one minor release, e.g. `["workflow run"]` (ADR 0051).
            request_body_limit: Maximum JSON POST body size, including reads.
            agents: Governs agent calls for writes (ADR 0162): `direct` runs; `approve` waits for the person
                (sending, deleting, paying, publishing, credentials, installing code); `never` is theirs (confirm,
                approve); `propose` or nothing keeps prior behaviour. `ByArguments` makes calls stricter; match
                the strictest effect.
            reversible: True if the person can undo what it writes (ADR 0186).
            destructive: True if it deletes or removes something (ADR 0186).
            consent: How the app asks before a plugin view runs it: `confirm` (a dialog, the default) or `click`
                (saves on the person's genuine click; only for a private, reversible, non-destructive write with
                `agents="never"`; ADR 0186).
            data: The kind of the person's data it reads or changes: `work-items`, `mail`, `calendar`,
                `documents` or `messages` (chats such as Slack). It lets the owner's Heinzel ask for it in the chat;
                without it a private operation stays unknown to every agent (ADR 0193).
            contained: True if no text of its arguments leaves hz, except a choice from what hz already holds.
                Without it a turn that nobody watches may not call it after it has read the person's data.

        Raises:
            ValueError: If the docstring is missing, the audience unknown, a requirement is malformed or writes from
                a read-only operation, a publish operation is optional, an alias isn't a command path, `consent`
                is `click` on an operation that doesn't qualify, or `data` isn't the kind of what it requires.
        """
        requirements = self._requirements(requires)
        old_paths = tuple(aliases)
        names = _published("NAME_PATTERN", NAME_PATTERN)
        if bad := [a for a in old_paths if not a.split() or not all(names.fullmatch(w) for w in a.split())]:
            msg = f"Operation aliases must be command paths of lowercase words, e.g. 'workflow run'; got {bad!r}"
            raise ValueError(msg)

        def decorate(target: F) -> F:
            summary = inspect.getdoc(target)
            if not summary:
                msg = f"Operation {target.__qualname__} needs a docstring; it is the help text in every head."
                raise ValueError(msg)
            self.add(
                OperationLet(
                    name=name or target.__name__.strip("_").replace("_", "-"),
                    func=target,
                    summary=summary.splitlines()[0],
                    read_only=read_only,
                    private=private,
                    render=render,
                    exit_code=exit_code,
                    heads=frozenset(heads) if heads is not None else None,
                    requires=requirements,
                    optional=optional,
                    health_on_demand=health_on_demand,
                    health_feature=health_feature,
                    audience=audience,
                    aliases=tuple(" ".join(a.split()) for a in old_paths),
                    agents=agents,
                    request_body_limit=request_body_limit,
                    reversible=reversible,
                    destructive=destructive,
                    consent=consent,
                    data=data,
                    contained=contained,
                )
            )
            return target

        return decorate(func) if func is not None else decorate

    def job[F: Callable[..., Any]](  # noqa: PLR0913 - keyword-only options of a decorator
        self,
        *,
        schedule: str = "",
        every: str | timedelta | None = None,
        resident: bool = False,
        max_parallel: int = 1,
        overlap: Literal["skip", "queue"] = "skip",
        name: str | None = None,
        scope: Literal["personal"] = "personal",
        timeout: str | timedelta = "15m",
        retries: int = 0,
        catch_up: CatchUp | Literal["latest", "all", "skip"] = CatchUp.LATEST,
        idempotency: Callable[[datetime], str] | None = None,
        requires: Iterable[str] = (),
    ) -> Callable[[F], F]:
        """Advertise a function as a job the daemon runs on a schedule (ADR 0020, 0169). Its docstring is required.

        The function asks for services by type, like an operation, returns its result and never prints. Give exactly
        one trigger: `schedule`, `every` or `resident`.

        Args:
            schedule: Five-field cron expression in local time, e.g. `0 9 * * MON`.
            every: Run at slots this far apart, e.g. `30s` or `10m`.
            resident: Keep one run going; the resident service starts it again whenever it exits.
            max_parallel: How many runs of this job may run at once.
            overlap: A slot due while `max_parallel` runs are going: `skip` it or `queue` it.
            name: Job name; defaults to the function name with underscores as dashes.
            scope: Who runs it; only `personal` (the owner's daemon) for now.
            timeout: How long one run may take, e.g. `15m`.
            retries: How often a failing run is retried within the same tick.
            catch_up: Missed slots: `latest` runs once, `all` once per slot, `skip` none.
            idempotency: Key of the run for a slot; `<job>@<slot>` by default.
            requires: Capabilities it asks for by type besides its module's (ADR 0028); read modes only.

        Raises:
            ValueError: If the docstring is missing, the name, schedule, timeout or retries are invalid, or a
                requirement is malformed or writes.
        """
        duration = _published("parse_duration", parse_duration)(timeout)
        interval = _published("parse_duration", parse_duration)(every) if every is not None else None
        requirements = self._requirements(requires)

        def decorate(target: F) -> F:
            summary = inspect.getdoc(target)
            if not summary:
                msg = f"Job {target.__qualname__} needs a docstring; it describes the job wherever it is listed."
                raise ValueError(msg)
            self.add(
                JobLet(
                    name=name or target.__name__.strip("_").replace("_", "-"),
                    func=target,
                    summary=summary.splitlines()[0],
                    schedule=schedule,
                    every=interval,
                    resident=resident,
                    max_parallel=max_parallel,
                    overlap=overlap,
                    scope=scope,
                    timeout=duration,
                    retries=retries,
                    catch_up=CatchUp(catch_up),
                    idempotency=idempotency,
                    requires=requirements,
                )
            )
            return target

        return decorate

    def service[T](self, provides: type[T], factory: Callable[..., T] | None = None) -> None:
        """Advertise a service the kernel injects wherever `provides` is asked for.

        Args:
            provides: The type operations ask for.
            factory: Builds the instance; its own parameters are injected. Defaults to `provides` itself.
        """
        self.add(ServiceLet(name=provides.__name__, provides=provides, factory=factory or provides))

    def _requirements(self, requires: Iterable[str]) -> tuple[Requirement, ...]:
        """Parse a function's requirements; a pin must agree with the module's pin for the same capability.

        Raises:
            ValueError: If a requirement is malformed, or pins another adapter than the module does.
        """
        requirements = _published("parse_requirements", parse_requirements)(requires)
        pins = {let.name: let.requirement.adapter for let in self._lets if isinstance(let, RequirementLet)}
        for requirement in requirements:
            if requirement.capability in pins and pins[requirement.capability] != requirement.adapter:
                module_pin = pins[requirement.capability] or "none"
                msg = (
                    f"Requirement {requirement} conflicts with the pin of module {self.name!r} for "
                    f"{requirement.capability} ({module_pin}): one adapter per capability"
                )
                raise ValueError(msg)
        return requirements

    def provides[F: Callable[..., Any]](  # noqa: PLR0913 - keyword-only options of a decorator
        self,
        capability: str,
        *,
        modes: Iterable[Mode],
        hosts: Iterable[str] | Callable[..., Iterable[str]] = (),
        name: str | None = None,
        links: Iterable[str] | Callable[..., Iterable[str]] = (),
        automatic: bool = True,
    ) -> Callable[[F], F]:
        """Advertise a class (or factory) as an adapter of a capability (ADR 0028); usable as a class decorator.

        The kernel builds one instance, injecting the factory's parameters (settings, `Credentials`), and hands
        requesters a handle limited to the modes they declared and this adapter serves.

        Args:
            capability: The capability implemented, e.g. `tracker`; the factory's instances implement its protocol.
            modes: The modes served: `{"read"}` or `{"read", "write"}`.
            hosts: Hosts the adapter sends data to, shown by `hz system capability list`, `hz system info` and doctor:
                host names (a URL is reduced to its host), or, when its settings decide them, a function that takes
                this module's settings by type and returns host names or URLs, such as
                `def hosts(settings: AcmeSettings) -> list[str]: return [settings.api_url]`. It is called when the
                matrix is built, gets nothing but settings, and must not do I/O; when it fails or returns no valid
                host, the hosts show as `unknown (configured)` and doctor says why. A setting that decides hosts
                has no place in `allowed_in_project`, so a project `hz.toml` can't redirect data.
            name: Name bindings use (`[capabilities] tracker = "<name>"`); defaults to the module name.
            links: Hosts of the web addresses people open the adapter's items at, such as `docs.example.com`, as
                host names or a function of settings like `hosts`. When several adapters serve a capability, a link
                on one of these hosts goes to this adapter (ADR 0161); without links, its `hosts` decide.
            automatic: Whether it may serve without a binding when it is the only adapter of the capability
                (ADR 0055). With False it serves only once a person chose it: Settings offers it, and hz does not
                count it when it looks whether exactly one is installed. Use it for an adapter that comes along
                with a plugin people install for something else, so nobody loses the connector they have.

        Raises:
            ValueError: If the capability, a mode or the name is unknown or malformed, a host or link is not a host
                name or URL, or the hosts or links function takes anything but settings.
        """
        adapter = name or self.name
        served = _published("served_modes", served_modes)(capability, modes, adapter)
        configured = hosts if callable(hosts) else None
        static = () if callable(hosts) else tuple(_published("host_of", host_of)(host) or host for host in hosts)
        configured_links = links if callable(links) else None
        static_links = () if callable(links) else tuple(_published("host_of", host_of)(host) or host for host in links)

        def decorate(factory: F) -> F:
            self.add(
                ProviderLet(
                    name=f"{adapter}:{capability}",
                    adapter=adapter,
                    capability=capability,
                    modes=served,
                    hosts=static,
                    factory=factory,
                    configured_hosts=configured,
                    links=static_links,
                    configured_links=configured_links,
                    automatic=automatic,
                )
            )
            return factory

        return decorate

    def settings[S: ModuleSettings](self, model: type[S]) -> type[S]:
        """Declare the module's settings; usable as a class decorator.

        Values come from the module's table in the configuration files (`[example]`, `[system.changelog]`) and from
        `HZ_<MODULE>__<FIELD>` environment variables. Operations and services ask for `model` to get them.
        """
        self.add(SettingsLet(name=model.__name__, model=model))
        return model

    def options[F: Callable[..., Iterable[str] | Mapping[str, str]]](self, setting: str) -> Callable[[F], F]:
        """Offer the known values of the setting `setting` (`section.key`, e.g. `team.layer`) in Settings.

        The decorated function may ask for injected services; it returns the values, or each value with its label.
        """

        def decorate(func: F) -> F:
            self.add(OptionsLet(name=setting, provider=func))
            return func

        return decorate

    def world[F: Callable[..., World | None]](self, func: F) -> F:
        """Give the workspace a world: what its projects are and how they belong together (ADR 0229).

        A Heinzel hears the short text at the start of a talk, as data and never as an order. The function may ask for
        injected services and runs in the background, so the text may follow what the plugin knows. A module has at
        most one.

        Example:
            ```python
            @module.world
            def our_world() -> World:
                return World(title="Birchwood", text={"en": "Birchwood is a small town ..."}, whole="birch.world.show")
            ```

        Raises:
            ValueError: If the module has a world already.
        """
        if any(isinstance(let, WorldLet) for let in self._lets):
            msg = f"Module {self.name!r} has a world already"
            raise ValueError(msg)
        self.add(WorldLet(name=self.name, provider=func))
        return func

    def info[F: Callable[..., dict[str, Any] | BaseModel]](self, func: F) -> F:
        """Advertise a section for `hz system info`."""
        self.add(InfoLet(name=self.name, provider=func))
        return func

    @overload
    def health[F: Callable[..., list[Check]]](self, func: F, /) -> F: ...

    @overload
    def health[F: Callable[..., list[Check]]](self, /, *, live: bool = False) -> Callable[[F], F]: ...

    def health[F: Callable[..., list[Check]]](
        self, func: F | None = None, /, *, live: bool = False
    ) -> F | Callable[[F], F]:
        """Advertise health checks: offline ones for `hz system doctor`, or with `live=True` a connection test.

        A live provider may reach the network, with a short timeout of its own, and makes one cheap read-only call,
        such as asking the vendor's CLI who it is signed in as; it runs only on demand (`hz system connector test`),
        never in doctor, which stays offline (ADR 0035, ADR 0055). A module has at most one of each.

        An offline provider has up to 15 seconds, less after others that did not answer (ADR 0015). Then doctor reports
        that it did not answer and goes on without it; it runs again once that run has come back. So give what it waits
        for a shorter limit of its own.

        Args:
            func: The provider, when used as a bare decorator.
            live: Whether it tests the connection rather than checking local state.
        """

        def decorate(target: F) -> F:
            self.add(HealthLet(name=f"{self.name} live" if live else self.name, provider=target, live=live))
            return target

        return decorate if func is None else decorate(func)

    def credential(
        self, name: str, *, purpose: str, service: str | None = None, required: bool = True
    ) -> CredentialLet:
        """Declare a secret the module needs; pass the returned let to `Credentials.get` to read its value.

        Args:
            name: Lowercase, dash-separated, e.g. `api-token`.
            required: Whether missing this secret alone degrades health; conditional authentication belongs in the
                owning feature health check when False.
            purpose: What it is for and where to get one, e.g. "GitHub token with repo scope, from github.com/settings".
            service: Keep it under another service to share it between modules, a qualified module name such as
                `github` or `system.credential`; defaults to this module's.

        Raises:
            ValueError: If the name or service is malformed, or the purpose is empty.
        """
        names = _published("NAME_PATTERN", NAME_PATTERN)
        services = _published("SERVICE_PATTERN", SERVICE_PATTERN)
        if not names.fullmatch(name):
            msg = f"Credential name {name!r} must match {names.pattern}"
            raise ValueError(msg)
        if service is not None and not services.fullmatch(service):
            msg = f"Credential service {service!r} must be a qualified module name matching {services.pattern}"
            raise ValueError(msg)
        if not purpose.strip():
            msg = f"Credential {name!r} needs a purpose; people see it when it is missing"
            raise ValueError(msg)
        let = CredentialLet(name=name, purpose=purpose, service=service, required=required)
        self.add(let)
        return let
