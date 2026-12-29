"""Binding capabilities to adapters at runtime, and handing requesters handles limited to what they declared (ADR 0028).

`Capabilities` holds the adapters, the requirements and the bindings and resolves a capability for a requester;
`CapabilityView` is what modules may know of it. Both keep `heinzel.kernel._bindings` as their published path and
`__module__`: `Capabilities` stays kernel-internal authority there, and setting a historical name there (a test's
`monkeypatch`) reaches this module.
"""

import logging
import threading
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from typing import Any, cast

from heinzel.services.core import _activity_recorder as activity
from heinzel.services.core._capability_routing import (
    _SCHEME,  # pyright: ignore[reportPrivateUsage]
    _SHOWN,  # pyright: ignore[reportPrivateUsage]
    _WEB,  # pyright: ignore[reportPrivateUsage]
    _Handle,  # pyright: ignore[reportPrivateUsage]
    _idle,  # pyright: ignore[reportPrivateUsage]
    _InFlight,  # pyright: ignore[reportPrivateUsage]
    _link_host,  # pyright: ignore[reportPrivateUsage]
    _opaque,  # pyright: ignore[reportPrivateUsage]
    _RoutedHandle,  # pyright: ignore[reportPrivateUsage]
    _wrap,  # pyright: ignore[reportPrivateUsage]
)
from heinzel.services.core._logging import log_event
from heinzel.services.core._own_adapters import OwnAdapter
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.services.install._receipt_pins import CORE_DISTRIBUTION
from heinzel.spec._capability_bindings import (
    CAPABILITIES_SECTION,
    Adapter,
    Adapters,
    CapabilitySettings,
    CapabilityUse,
    How,
    Requester,
)
from heinzel.spec._capability_types import (
    CAPABILITIES,
    MODES,
    NO_ADAPTER,
    Capability,
    Mode,
    Requirement,
    declared_unsupported,
)
from heinzel.spec._config import ModuleSettings
from heinzel.spec._errors import HeinzelError
from heinzel.spec._lets import ProviderLet, host_of, settings_parameters
from heinzel.spec._published import publish_namespace as _publish_namespace
from heinzel.spec._text import clean_text

logger = logging.getLogger("heinzel.kernel._bindings")
"""The historical logger: log lines keep the published module's name."""

_ISSUED = 4096
"""How many ids given out by adapters are remembered, to route a later call naming one without a link."""


class Capabilities:
    """The adapters, the requirements and the bindings; resolves a capability for a requester (ADR 0028).

    Kernel-internal: modules get a `CapabilityView`, which reports but hands out nothing.
    """

    fan_out_timeout: float = 20.0
    """Seconds each adapter has to answer a read asked of several at once; one that takes longer is reported."""
    fan_out_cap: int = 4
    """Fan-out calls one adapter may have running at once; more are reported busy, so threads stay bounded."""

    def __init__(  # noqa: PLR0913, PLR0917 - everything the kernel registered
        self,
        adapters: Iterable[Adapter],
        requesters: Iterable[Requester],
        owners: Mapping[Callable[..., Any], Requester],
        settings: CapabilitySettings,
        build: Callable[[Callable[..., Any]], Any],
        unknown_keys: Iterable[str] = (),
        compiled: Callable[[], Iterable[Requester]] = list,
        settings_of: Callable[[type[ModuleSettings]], ModuleSettings] | None = None,
        feature_on: Callable[[str], bool] = users_feature_enabled,
        own: Iterable[OwnAdapter] = (),
    ) -> None:
        """Hold what the kernel registered.

        Args:
            adapters: Every registered adapter; two with one adapter name for one capability are ambiguous.
            requesters: Every module, operation and job, in registration order.
            owners: Every function that may ask for a capability, with the requester it acts for.
            settings: The bindings.
            build: Calls an adapter factory with injection, e.g. `Kernel.call`.
            unknown_keys: Keys of the `[capabilities]` table that name no capability, e.g. typos.
            compiled: Requesters of jobs compiled from data (ADR 0021), asked afresh for every matrix.
            settings_of: The effective settings of a class, e.g. `Kernel.resolve`, for hosts that settings decide;
                such hosts are unknown without it.
            feature_on: Whether a feature flag or switch is on now, for requirements that belong to one.
            own: The connectors built-in modules' own settings name, in place of the bound ones (ADR 0141).
        """
        self.adapters: dict[tuple[str, str], list[Adapter]] = {}
        for adapter in adapters:
            self.adapters.setdefault((adapter.let.capability, adapter.let.adapter), []).append(adapter)
        self.requesters = [r for r in requesters if r.requires]
        self._owners = dict(owners)
        self.settings = settings
        self.unknown_keys = tuple(unknown_keys)
        self._compiled = compiled
        self._build = build
        self._settings_of = settings_of
        self._feature_on = feature_on
        self._own = {(chosen.module, chosen.capability): chosen for chosen in own}
        self._instances: dict[tuple[str, str], object] = {}
        # By adapter, not by name: two adapters may share a name (an ambiguous binding) and differ in hosts.
        self._hosts: dict[Adapter, tuple[tuple[str, ...], str | None]] = {}
        self._links: dict[tuple[Adapter, str], tuple[str, ...]] = {}
        # Which adapters gave out an id, newest last, so an id without a link goes back to it (ADR 0161).
        self._issued: dict[tuple[str, str], frozenset[str]] = {}
        self._issuing = threading.Lock()  # the web head routes from several threads at once
        self.in_flight = _InFlight(self.fan_out_cap)

    def adapter_for(self, requirement: Requirement) -> tuple[Adapter | None, str | None]:
        """The adapter that serves `requirement` (pinned or bound), and why it can't, if it can't.

        With several bound (ADR 0161) it is the first that can: one that is not there or only reads takes nothing from
        the others (ADR 0200). When none can, the first bound says why, as it does when no mode is asked for.
        """
        if requirement.adapter is None and requirement.modes:
            for adapter in self._serving(requirement.capability, requirement.modes):
                if requirement.modes <= adapter.let.modes:
                    return adapter, None
        name = requirement.adapter or self.bound(requirement.capability)
        if name is None or name == NO_ADAPTER:
            return None, "no adapter bound"
        candidates = self.adapters.get((requirement.capability, name), [])
        if not candidates:
            return None, f"no installed module provides {requirement.capability} as {name!r}"
        if len(candidates) > 1:
            providers = " and ".join(f"{a.module} ({a.distribution})" for a in candidates)
            return None, f"the adapter name {name!r} is ambiguous: {providers} both provide {requirement.capability}"
        adapter = candidates[0]
        if missing := requirement.modes - adapter.let.modes:
            serves = ",".join(m for m in MODES if m in adapter.let.modes)
            return adapter, f"{name} serves only {serves}, not {','.join(m for m in MODES if m in missing)}"
        return adapter, None

    def serving(self, module: str, requirement: Requirement) -> tuple[Adapter | None, str | None]:
        """As `adapter_for`, for `module`: through the connector its own setting names, if it has one (ADR 0141)."""
        own = self._own.get((module, requirement.capability))
        if own is None:
            return self.adapter_for(requirement)
        pinned = own.pin(requirement)
        adapter, problem = self.adapter_for(pinned)
        if problem is None:
            return adapter, None
        name = None if pinned.adapter == NO_ADAPTER else pinned.adapter
        found = self.adapters.get((requirement.capability, pinned.adapter or ""), [])
        missing = requirement.modes - adapter.let.modes if adapter else frozenset[Mode]()
        return adapter, own.problem(name, len(found), missing)

    def _granted(self, requester: Requester, capability: str) -> tuple[Requirement | None, frozenset[Mode]]:
        """What `requester` declared for `capability`, pinned to its module's own connector, and its modes."""
        requirement, modes = requester.grant(capability)
        own = self._own.get((requester.module, capability))
        return (requirement if own is None or requirement is None else own.pin(requirement)), modes

    def takers(self, module: str, capability: str) -> list[str]:
        """The installed adapters that serve every mode `module` declares for `capability`, for it to choose from."""
        modes = frozenset[Mode]().union(
            *(r.modes for q in self.requesters if q.module == module for r in q.requires if r.capability == capability)
        )
        return [
            name
            for name in self.installed(capability)
            if self.adapter_for(Requirement(capability, modes, name))[1] is None
        ]

    def matrix(self) -> list[CapabilityUse]:
        """Who needs what, in which modes, through which adapter and hosts, and what is unmet.

        Leaves out the requirements of a module that only provides adapters while none of them serves anyone: such
        a module reads nothing then, so its needs are neither a use nor a doctor finding.
        """
        rows: list[tuple[Requester, CapabilityUse]] = []
        for requester in (*self.requesters, *(r for r in self._compiled() if r.requires)):
            if requester.health_feature and not self._feature_on(requester.health_feature):
                continue
            for requirement in requester.requires:
                adapter, problem = self.serving(requester.module, requirement)
                own = self._own.get((requester.module, requirement.capability))
                use = CapabilityUse(
                    requester=requester.label,
                    kind=requester.kind,
                    requirement=str(requirement),
                    capability=requirement.capability,
                    modes=tuple(m for m in MODES if m in requirement.modes),
                    adapter=adapter.let.adapter if adapter else None,
                    hosts=self.hosts_of(adapter)[0] if adapter else (),
                    problem=problem,
                    optional=requester.optional or bool(requester.health_feature or requester.data),
                    health_on_demand=(
                        requester.health_on_demand and requirement in requester.requires and requirement.adapter is None
                    ),
                    setting=own.setting if own else None,
                    chosen=own.name() if own else None,
                )
                rows.append((requester, use))
        idle = _idle(rows)
        return [use for requester, use in rows if requester not in idle]

    def offered_only_when_served(self, label: str) -> bool:
        """Whether the requester `label` offers only what is served: of a feature, or for a kind of data."""
        return any(r.health_feature or r.data for r in self.requesters if r.label == label)

    def hosts_of(self, adapter: Adapter) -> tuple[tuple[str, ...], str | None]:
        """The host names `adapter` reaches, and why they are unknown if its settings decide them and it failed.

        Never raises and never repeats a setting's value: a URL may carry a token, and so may an exception's message.
        """
        let = adapter.let
        if let.configured_hosts is None:
            return let.hosts, None
        if adapter not in self._hosts:
            self._hosts[adapter] = self._configured_hosts(let)
        return self._hosts[adapter]

    def _configured_hosts(
        self, let: ProviderLet, source: Callable[..., Iterable[str]] | None = None, what: str = "hosts"
    ) -> tuple[tuple[str, ...], str | None]:
        function = cast("Callable[..., Iterable[str]]", source or let.configured_hosts)
        if self._settings_of is None:
            return (), f"the {what} of {let.name} come from its settings, which nothing provides"
        try:
            settings = {name: self._settings_of(model) for name, model in settings_parameters(function).items()}
            result: object = function(**settings)
            # A plugin may return anything; a lone string is one host, not a sequence of letters.
            values = [result] if isinstance(result, str) else list(cast("Iterable[object]", result))
        except Exception as exc:  # noqa: BLE001 - isolate plugins: their settings or hosts never break info or doctor
            # No traceback and no message: pydantic's and a plugin's messages may repeat a URL with a token in it,
            # and warnings reach the terminal.
            name = getattr(function, "__qualname__", repr(function))
            log_event(
                logger,
                "kernel.hosts.read_failed",
                level=logging.WARNING,
                adapter=let.name,
                source=name,
                error=type(exc).__name__,
            )
            return (), f"the {what} of {let.name} come from its settings, which couldn't be read ({type(exc).__name__})"
        hosts = [host_of(value) if isinstance(value, str) else None for value in values]
        if invalid := [str(number) for number, host in enumerate(hosts, 1) if host is None]:
            return (), (
                f"the {what} of {let.name} come from its settings, but value {', '.join(invalid)} of {len(hosts)} is "
                f"not a host name or URL"
            )
        if not hosts:
            return (), f"the {what} of {let.name} come from its settings, which name no host"
        return tuple(dict.fromkeys(cast("list[str]", hosts))), None

    def unknown_bindings(self) -> list[tuple[str, str]]:
        """Bindings that name an adapter no installed module provides, as (capability, adapter)."""
        return [
            (name, bound)
            for name in CAPABILITIES
            for bound in self.settings.bound_all(name)
            if (name, bound) not in self.adapters
        ]

    def links_of(self, adapter: Adapter) -> tuple[str, ...]:
        """The hosts of the links `adapter` opens (ADR 0161): its declared links, else the hosts it reaches."""
        let = adapter.let
        if let.links:
            return let.links
        if let.configured_links is not None:
            key = (adapter, "links")
            if key not in self._links:
                self._links[key] = self._configured_hosts(let, let.configured_links, "links")[0]
            return self._links[key]
        return self.hosts_of(adapter)[0]

    def bindings(self, capability: str) -> tuple[tuple[str, ...], How]:
        """Every adapter that serves `capability`, the default first, and how they were chosen (ADR 0161).

        Several only for a capability that allows them (`Capability.multiple`) and a configured list; otherwise the
        one of `binding`, or none.
        """
        spec = CAPABILITIES.get(capability)
        if spec is not None and spec.multiple and self.settings.configured(capability):
            names = self.settings.bound_all(capability)
            if len(names) > 1:
                return names, "configured"
        bound, how = self.binding(capability)
        return ((bound,) if bound is not None else ()), how

    def _serving(self, capability: str, modes: frozenset[Mode]) -> list[Adapter]:
        """The bound adapters of `capability` that are installed once and serve some of `modes`, in binding order."""
        serving: list[Adapter] = []
        for name in self.bindings(capability)[0]:
            candidates = self.adapters.get((capability, name), [])
            if len(candidates) == 1 and modes & candidates[0].let.modes:
                serving.append(candidates[0])
        return serving

    def absent(self, capability: str) -> list[tuple[str, str]]:
        """The bound adapters of `capability` that can't be asked at all, and why: nobody else would name them."""
        why = {0: "its plugin is not installed or did not load", 2: "two plugins provide it"}
        counts = ((name, len(self.adapters.get((capability, name), []))) for name in self.bindings(capability)[0])
        return [(name, why[min(count, 2)]) for name, count in counts if count != 1]

    def remember(self, capability: str, refs: Iterable[str | None], source: str) -> None:
        """Note that `source` gave out `refs`, so a later call naming one without a link goes back to it.

        An id two adapters gave out is remembered with both, so naming it alone is refused, never guessed.
        """
        with self._issuing:
            for ref in refs:
                if ref:
                    sources = self._issued.pop((capability, ref), frozenset[str]())
                    self._issued[capability, ref] = sources | {source}
            while len(self._issued) > _ISSUED:
                del self._issued[next(iter(self._issued))]

    def pick(self, capability: str, ref: str, names: Iterable[str]) -> tuple[str, str]:
        """The adapter of `names` that `ref` belongs to, and `ref` as that adapter takes it (ADR 0161).

        A link (http or https only, read as a browser reads it) goes to the one adapter whose links hold its host;
        `<adapter>:<id>` names the adapter for an id, and for a link only if that adapter opens its host; an id goes
        back to the one adapter that gave it out.

        Raises:
            HeinzelError: If none or several of `names` could hold it, or it is a link no adapter may open; the
                message names the choices and what to pass.
        """
        names = tuple(names)
        text = ref.strip()
        head, colon, rest = text.partition(":")
        named = head if colon and head in names and rest else None
        target = rest if named else text
        # After a named connector, only an http or https link is a link; anything else is that connector's id.
        scheme = _SCHEME.match(target)
        is_id = named is not None and (scheme is None or scheme.group(1).lower() not in _WEB)
        host = None if is_id else _link_host(target, capability)
        if host is None:
            _opaque(target, capability)
        if host is not None:
            adapters = [a for name in names for a in self.adapters.get((capability, name), [])[:1]]
            matches = [a.let.adapter for a in adapters if host in self.links_of(a)]
            if named is not None:
                if named in matches:
                    return named, target
                msg = f"{named} doesn't open links on {host}, so it can't be named for one; pass the link alone."
                raise HeinzelError(msg)
            if len(matches) == 1:
                return matches[0], target
            if matches:
                msg = (
                    f"Links on {host} could belong to {' or '.join(matches)}: their {capability} connectors both open "
                    f"them. Switch one of them off, or fix its declared links."
                )
                raise HeinzelError(msg)
            known = "; ".join(
                f"{a.let.adapter} opens {', '.join(self.links_of(a)) or 'no declared hosts'}" for a in adapters
            )
            msg = f"No {capability} connector that is on opens links on {host} ({known})."
            raise HeinzelError(msg)
        if named is not None:
            return named, target
        shown = clean_text(text)[:_SHOWN]
        with self._issuing:
            owners = sorted(self._issued.get((capability, text), frozenset[str]()) & set(names))
        if len(owners) == 1:
            return owners[0], text
        choices = owners or list(names)
        where = f"came from both {' and '.join(choices)}" if owners else f"could be in {' or '.join(choices)}"
        msg = f"{shown!r} {where}: pass its link, or name the connector, e.g. {choices[0]}:{shown}."
        raise HeinzelError(msg)

    def route(self, capability: str, method: str, arguments: Mapping[str, object]) -> str | None:
        """The adapter a call of `method` with `arguments` goes to while several serve `capability` (ADR 0161).

        None while one serves it, or for a method that names no item: then the default serves it, as `bound` says.

        Raises:
            HeinzelError: If the item names none or several of the adapters.
        """
        spec = CAPABILITIES.get(capability)
        names = self.bindings(capability)[0]
        if spec is None or len(names) < 2 or method not in spec.routes:  # noqa: PLR2004 - several
            return None
        ref = arguments.get(spec.routes[method])
        if not isinstance(ref, str):
            return None
        return self.pick(capability, ref, names)[0]

    def binding(self, capability: str) -> tuple[str | None, How]:
        """The adapter that serves `capability` unless a requirement pins another, and how it was chosen (ADR 0055).

        A configured binding wins, `none` included. Otherwise the only installed adapter of the capability serves
        it automatically: installing it was the choice, and there is nothing to choose between; except for a
        capability that is never automatic (`mail`), which waits for the person's binding. An adapter registered
        with `automatic=False` waits for it too and does not count here. With several, the core's default serves,
        if the capability has one; else nothing until the person picks one.
        """
        if self.settings.configured(capability):
            bound = self.settings.bound(capability)
            return (bound, "configured") if bound is not None else (None, "off")
        ready = [
            name
            for name in self.installed(capability)
            if any(adapter.let.automatic for adapter in self.adapters[capability, name])
        ]
        default = self.settings.bound(capability)
        spec = CAPABILITIES.get(capability)
        if spec is not None and spec.automatic and len(ready) == 1 and ready[0] != default:
            return ready[0], "automatic"
        if default is not None:
            return default, "default"
        return None, "unbound"

    def bound(self, capability: str) -> str | None:
        """The adapter that serves `capability` unless a requirement pins another: `binding` without the how."""
        return self.binding(capability)[0]

    def handle(self, capability: Capability, func: Callable[..., Any]) -> object:
        """The handle `func` gets for `capability`, for the injector.

        An optional operation (`optional=True`) whose own requirement isn't served gets a handle whose every method
        raises why; anything else `handle_for` refuses is refused here.

        Raises:
            HeinzelError: If `func` acts for no requester, or `handle_for` refuses.
        """
        requester = self._owners.get(func)
        if requester is None:
            name = getattr(func, "__qualname__", repr(func))
            msg = (
                f"{name} asks for {capability.protocol.__name__}, but only operations, jobs, services, info and "
                f"health providers of a registered module can declare capabilities."
            )
            raise HeinzelError(msg)
        requirement, modes = self._granted(requester, capability.name)
        own = any(r.capability == capability.name for r in requester.requires)
        if requester.optional and own and requirement is not None and modes:
            wanted = Requirement(capability.name, modes, requirement.adapter)
            adapter, problem = self.adapter_for(wanted)
            if adapter is None or problem is not None:
                # An optional operation learns that nothing serves it on its first call, not when it is injected:
                # it asks `CapabilityView.serves` first and degrades instead of failing (`hz org agenda`).
                unmet = self._unmet(requester, wanted, problem)
                label = f"{capability.name}:unserved for {requester.label}"
                return _Handle({}, dict.fromkeys(capability.handle_methods, unmet), label)
        return self.handle_for(requester, capability)

    def handle_for(self, requester: Requester, capability: Capability) -> object:
        """The handle `requester` gets for `capability`: limited to the modes declared, granted and served.

        The seam for code that runs on a requester's behalf without being its function, such as the compiler of
        workflow contracts (ADR 0021): it builds a `Requester` from the contract's declarations and asks here.

        Raises:
            HeinzelError: If the requester didn't declare the capability, has no usable mode, or no adapter serves it.
        """
        requirement, modes = self._granted(requester, capability.name)
        if requirement is None:
            msg = (
                f"{requester.label} asks for {capability.protocol.__name__} without declaring it; add "
                f'`requires=["{capability.name}:read"]` to its operation, job or module.'
            )
            raise HeinzelError(msg)
        if not modes:
            msg = (
                f"{requester.label} declared {requirement} but may not use it: only publish operations may write; "
                f"declare `{capability.name}:read`."
            )
            raise HeinzelError(msg)
        wanted = Requirement(capability.name, modes, requirement.adapter)
        if wanted.adapter is None and len(self.bindings(capability.name)[0]) > 1:
            return self._routed(requester, capability, requirement, modes)
        adapter, problem = self.adapter_for(wanted)
        if adapter is None or problem is not None:
            raise HeinzelError(self._unmet(requester, wanted, problem))
        # A reader's adapter is built on its first call, not here: a requester that never calls it, such as a setup
        # step that drafts only when asked, doesn't fail because what the adapter itself needs is unbound. A publish
        # operation's adapters are built here, so that one whose factory fails stops it before anything is written.
        if requester.publishes:
            built = self._instance(adapter, capability)
            instance: Callable[[], object] = lambda: built  # noqa: E731 - one object, built once
        else:
            instance = partial(self._instance, adapter, capability)
        return self._handle(
            requester,
            capability,
            requirement,
            modes,
            instance,
            source=adapter.let.adapter,
            plugin=self._plugin(adapter),
        )

    @staticmethod
    def _plugin(adapter: Adapter) -> str | None:
        """The plugin distribution an adapter's CPU time is charged to; None for the core's own (ADR 0184)."""
        return None if adapter.distribution == CORE_DISTRIBUTION else adapter.distribution

    def handles(self, capability: Capability, func: Callable[..., Any]) -> "Adapters[Any]":
        """Read handles on every installed adapter of `capability` for `func`, by adapter name (ADR 0057).

        For the module that owns choosing among them, such as `ai.access`: it lists them all, not just the bound one.
        Read modes only, whatever the requester publishes; each adapter is built on its first call. An adapter name two
        modules provide is left out, as binding to it would be refused.

        Raises:
            HeinzelError: If `func` acts for no requester, or its requester didn't declare `capability` for reading.
        """
        requester = self._owners.get(func)
        if requester is None:
            name = getattr(func, "__qualname__", repr(func))
            msg = f"{name} asks for every adapter of {capability.name}, but only a registered module's functions can."
            raise HeinzelError(msg)
        requirement, _ = requester.grant(capability.name)
        inspection = requirement is None
        if inspection:
            requirement = next((r for r in requester.inspects if r.capability == capability.name), None)
        modes = (requirement.modes if requirement else frozenset[Mode]()) - {"write"}
        if requirement is None or not modes:
            msg = (
                f"{requester.label} asks for every adapter of {capability.name} without declaring it; add "
                f'`requires=["{capability.name}:read"]` to its operation or module.'
            )
            raise HeinzelError(msg)
        handles: dict[str, object] = {}
        for name in self.installed(capability.name):
            adapter, problem = self.adapter_for(Requirement(capability.name, modes, name))
            if adapter is None or problem is not None:
                continue
            instance = partial(self._instance, adapter, capability)
            handles[name] = self._handle(
                requester,
                capability,
                requirement,
                modes,
                instance,
                inspection=inspection,
                source=name,
                plugin=self._plugin(adapter),
            )
        return Adapters(handles)

    def _routed(
        self, requester: Requester, capability: Capability, requirement: Requirement, modes: frozenset[Mode]
    ) -> "_RoutedHandle":
        """A handle on every bound adapter of `capability` that serves some of `modes` (ADR 0161).

        Raises:
            HeinzelError: If none of them is installed once and serves any of `modes`.
        """
        serving = self._serving(capability.name, modes)
        if not serving:
            wanted = Requirement(capability.name, modes)
            problem = self.adapter_for(wanted)[1] or "no bound adapter serves these modes"
            raise HeinzelError(self._unmet(requester, wanted, problem))
        handles = {
            adapter.let.adapter: (
                adapter,
                self._handle(
                    requester,
                    capability,
                    requirement,
                    modes & adapter.let.modes,
                    partial(self._instance, adapter, capability),
                    source=adapter.let.adapter,
                    plugin=self._plugin(adapter),
                ),
            )
            for adapter in serving
        }
        # Only for its refusals: a method `requester` may not call at all says why, as with one adapter.
        refusals = self._handle(requester, capability, requirement, modes, lambda: None)
        return _RoutedHandle(self, capability, handles, refusals, modes)

    @staticmethod
    def _handle(  # noqa: PLR0913 - explicit inspection restriction in addition to existing mode authority
        requester: Requester,
        capability: Capability,
        requirement: Requirement,
        modes: frozenset[Mode],
        instance: Callable[[], object],
        *,
        inspection: bool = False,
        source: str | None = None,
        plugin: str | None = None,
    ) -> "_Handle":
        """A handle with the methods of `modes`; every other method raises why `requester` can't call it."""
        allowed: dict[str, Callable[..., Any]] = {}
        denied: dict[str, str] = {}
        for name, mode in capability.handle_methods.items():
            if name in capability.core_only:
                denied[name] = f"Only hz itself calls {capability.name}.{name} (ADR 0160); {requester.label} can't."
                continue
            if inspection and (name not in capability.inspection_methods or mode != "read"):
                denied[name] = f"{requester.label} may only inspect {capability.name}; {name} needs an operation grant."
                continue
            if mode in modes:
                allowed[name] = _wrap(instance, capability, name, source, plugin)
                continue
            if mode in requirement.modes:
                why = "only publish operations (read_only=False) may write"
            else:
                why = f"declare `{capability.name}:{','.join(m for m in MODES if m in requirement.modes | {mode})}`"
            denied[name] = f"{requester.label} can't call {capability.name}.{name}, which needs {mode}: {why}."
        label = f"{capability.name}:{','.join(m for m in MODES if m in modes)} for {requester.label}"
        return _Handle(allowed, denied, label)

    def _unmet(self, requester: Requester, wanted: Requirement, problem: str | None) -> str:
        """Why no adapter serves `wanted` for `requester`, ending with what to do."""
        if (requester.module, wanted.capability) in self._own:
            why = self.serving(requester.module, wanted)[1] or problem or ""
            return f"{why[:1].upper()}{why[1:]}: {self.fix(wanted.capability, requester.module)}."
        return f"{requester.label} needs {wanted}: {problem}. {self.fix(wanted.capability)}"

    def _instance(self, adapter: Adapter, capability: Capability) -> object:
        key = (adapter.let.capability, adapter.let.adapter)
        if key not in self._instances:
            instance = self._build(adapter.let.factory)
            unsupported = declared_unsupported(instance, capability)
            served = [m for m, mode in capability.methods.items() if mode in adapter.let.modes and m not in unsupported]
            if missing := [m for m in served if not callable(getattr(instance, m, None))]:
                msg = f"Adapter {adapter.let.name} of {adapter.module} lacks {', '.join(missing)} of {capability.name}."
                raise HeinzelError(msg)
            self._instances[key] = instance
        return self._instances[key]

    def forget(self, stale: Callable[[Callable[..., Any]], bool]) -> None:
        """Drop what settings decided: every adapter's hosts and links, and each adapter built from stale settings.

        The kernel calls it when a long-running head takes up changed settings: the next doctor, matrix or call
        reads the hosts again and builds such an adapter afresh. Callers holding an old adapter keep it.
        """
        self._hosts.clear()
        self._links.clear()
        built = [key for key in self._instances if any(stale(a.let.factory) for a in self.adapters.get(key, []))]
        for key in built:
            self._instances.pop(key, None)

    def instance(self, capability: str, name: str) -> tuple[Adapter, object]:
        """The adapter `name` of `capability` itself, built once, for the kernel's own trusted callers (ADR 0159).

        Not a requester's handle: no mode is checked. Only the kernel calls it, for hz's own AI engine.

        Raises:
            HeinzelError: If no adapter or two adapters of `capability` have that name, or it can't be built.
        """
        if (clicked := activity.clicked()) is not None:
            msg = f"{clicked} can't use the {capability} adapter {name!r}: a click may touch only its own data."
            raise HeinzelError(msg)
        candidates = self.adapters.get((capability, name), [])
        if len(candidates) != 1:
            why = "is installed" if not candidates else "is unambiguous"
            msg = f"No {capability} adapter called {name!r} {why}."
            raise HeinzelError(msg)
        return candidates[0], self._instance(candidates[0], CAPABILITIES[capability])

    def lacks(self, capability: str, method: str) -> bool:
        """Whether what serves `capability` can't do `method`, or nothing serves it."""
        declared = CAPABILITIES[capability]
        mode = declared.methods.get(method)
        adapter = self.serving("", Requirement(capability, frozenset({mode})))[0] if mode is not None else None
        return adapter is None or method in declared_unsupported(self._instance(adapter, declared), declared)

    def installed(self, capability: str) -> list[str]:
        """The names of the installed adapters of `capability`, sorted."""
        return sorted({adapter for (name, adapter) in self.adapters if name == capability})

    def command(self, capability: str, module: str | None = None) -> str:
        """The command line that serves `capability`: bind the first installed adapter, or find a plugin with one.

        For a `module` whose own setting names its connector, the one that sets it (ADR 0141).
        """
        if module is not None and (own := self._own.get((module, capability))):
            return own.command(self.takers(module, capability))
        installed = self.installed(capability)
        if not installed:
            return f"hz system plugin search --text {capability}"
        return f"hz system config set {CAPABILITIES_SECTION}.{capability.replace('-', '_')} {installed[0]}"

    def fix(self, capability: str, module: str | None = None) -> str:
        """What to do so that `capability` is served, for `module`, ending with the command line that does it."""
        if module is not None and (own := self._own.get((module, capability))):
            return own.fix(self.takers(module, capability), self.bound(capability))
        installed = self.installed(capability)
        if not installed:
            return f"Find a plugin that provides {capability}: {self.command(capability)}"
        return f"Bind an installed adapter ({', '.join(installed)}): {self.command(capability)}"

    @property
    def view(self) -> "CapabilityView":
        """A read-only view for modules: reports, never handles."""
        return CapabilityView(self)


class CapabilityView:
    """What modules may know about capabilities: bindings, adapters, the matrix and fixes; no handles (ADR 0028).

    `hz system capability` and `hz system runner` ask for it by type. Asking for a capability goes through a
    declaration (`requires=`) and injection, never through this view.
    """

    __slots__ = ("_capabilities",)

    def __init__(self, capabilities: Capabilities) -> None:
        """Wrap the kernel's capabilities."""
        self._capabilities = capabilities

    @property
    def adapters(self) -> list[Adapter]:
        """Every registered adapter, by capability and name."""
        return [adapter for _, group in sorted(self._capabilities.adapters.items()) for adapter in group]

    @property
    def unknown_keys(self) -> tuple[str, ...]:
        """Keys of the `[capabilities]` table that name no capability, e.g. typos."""
        return self._capabilities.unknown_keys

    def bound(self, capability: str) -> str | None:
        """The adapter that serves `capability`: configured, chosen automatically or the default; None if none."""
        return self._capabilities.bound(capability)

    def binding(self, capability: str) -> tuple[str | None, How]:
        """The adapter that serves `capability`, and how it was chosen: configured, automatic, default, off, unbound."""
        return self._capabilities.binding(capability)

    def bindings(self, capability: str) -> tuple[tuple[str, ...], How]:
        """Every adapter that serves `capability`, the default first, and how they were chosen (ADR 0161)."""
        return self._capabilities.bindings(capability)

    def links(self, adapter: Adapter) -> tuple[str, ...]:
        """The hosts of the links `adapter` opens: its declared links, else the hosts it reaches (ADR 0161)."""
        return self._capabilities.links_of(adapter)

    def defaulted(self, capability: str) -> bool:
        """Whether `capability` is served by the core's default, because nothing is configured or chosen."""
        return self._capabilities.binding(capability)[1] == "default"

    def hosts(self, adapter: Adapter) -> tuple[tuple[str, ...], str | None]:
        """The host names `adapter` reaches, and why they are unknown when its settings decide them and that failed."""
        return self._capabilities.hosts_of(adapter)

    def matrix(self) -> list[CapabilityUse]:
        """Who needs what, in which modes, through which adapter and hosts, and what is unmet."""
        return self._capabilities.matrix()

    def unknown_bindings(self) -> list[tuple[str, str]]:
        """Bindings that name an adapter no installed module provides, as (capability, adapter)."""
        return self._capabilities.unknown_bindings()

    def offered_only_when_served(self, requester: str) -> bool:
        """Whether an adapter without the mode `requester` needs is no finding: for a feature, or a kind of data."""
        return self._capabilities.offered_only_when_served(requester)

    def serves(self, requirement: Requirement, module: str | None = None) -> tuple[str | None, str | None]:
        """The adapter that would serve `requirement` and why it can't, if it can't; builds no adapter.

        With `module`, as the operations of that module get it: a built-in module's own setting may name the adapter
        instead of the binding (ADR 0141).
        """
        adapter, problem = self._capabilities.serving(module or "", requirement)
        return (adapter.let.adapter if adapter else None), problem

    def lacks(self, capability: str, method: str) -> bool:
        """Whether what serves `capability` can't do an optional `method` (ADR 0160), to say so before it is needed."""
        return self._capabilities.lacks(capability, method)

    def installed(self, capability: str) -> list[str]:
        """The names of the installed adapters of `capability`, sorted."""
        return self._capabilities.installed(capability)

    def takers(self, module: str, capability: str) -> list[str]:
        """The installed adapters that serve every mode `module` declares for `capability`, for it to choose from."""
        return self._capabilities.takers(module, capability)

    def command(self, capability: str, module: str | None = None) -> str:
        """The command line that serves `capability`, for `module` if its own setting names its adapter."""
        return self._capabilities.command(capability, module)

    def fix(self, capability: str, module: str | None = None) -> str:
        """What to do so that `capability` is served, for `module`, ending with the command line that does it."""
        return self._capabilities.fix(capability, module)


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._bindings")
