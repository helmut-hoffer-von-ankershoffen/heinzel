"""Service of the capability module: the report and its health checks."""

__lazy_modules__ = [
    "heinzel.modules.system.capability._models",
]

from heinzel import Check, CheckAction, Status
from heinzel.kernel import CAPABILITIES, CORE_DISTRIBUTION, MODES, CapabilityView
from heinzel.modules.system.capability._models import AdapterInfo, CapabilityInfo, CapabilityReport, CapabilityUse

UNKNOWN_HOSTS = "unknown (configured)"
"""What the matrix says for an adapter whose hosts depend on its configuration and aren't known."""


def _module(use: CapabilityUse) -> str:
    """The module `use` belongs to: the first word of its requester (`Requester.label`)."""
    return use.requester.partition(" ")[0]


class CapabilityService:
    """Reports capabilities, adapters, bindings and requirements; never calls an adapter."""

    def __init__(self, capabilities: CapabilityView) -> None:
        """Work on the kernel's read-only view of capabilities, injected."""
        self.capabilities = capabilities

    def uses(self) -> list[CapabilityUse]:
        """Every declared requirement with its adapter, hosts and problem."""
        return [
            CapabilityUse(
                requester=use.requester,
                kind=use.kind,
                requirement=use.requirement,
                capability=use.capability,
                modes=list(use.modes),
                adapter=use.adapter,
                hosts=list(use.hosts) or ([UNKNOWN_HOSTS] if use.adapter else []),
                problem=use.problem,
                optional=use.optional,
                health_on_demand=use.health_on_demand,
                setting=use.setting,
                chosen=use.chosen,
            )
            for use in self.capabilities.matrix()
        ]

    def report(self) -> CapabilityReport:
        """Capabilities with their bindings, installed adapters, and the matrix."""
        return CapabilityReport(
            capabilities=[
                CapabilityInfo(
                    name=spec.name,
                    summary=spec.summary,
                    modes=[mode for mode in MODES if mode in spec.modes],
                    bound=self.capabilities.bound(spec.name),
                    adapters=list(self.capabilities.bindings(spec.name)[0]),
                    multiple=spec.multiple,
                    how=self.capabilities.bindings(spec.name)[1],
                )
                for spec in sorted(CAPABILITIES.values(), key=lambda spec: spec.name)
            ],
            adapters=[
                AdapterInfo(
                    adapter=adapter.let.adapter,
                    capability=adapter.let.capability,
                    modes=[mode for mode in MODES if mode in adapter.let.modes],
                    hosts=list(self.capabilities.hosts(adapter)[0]) or [UNKNOWN_HOSTS],
                    links=list(self.capabilities.links(adapter)),
                    module=adapter.module,
                    distribution=adapter.distribution,
                )
                for adapter in self.capabilities.adapters
            ],
            uses=self.uses(),
        )

    def unconnected(self, use: CapabilityUse) -> bool:
        """Whether `use` is optional and unmet only because nothing is bound: no finding, unlike a broken binding.

        For the requirement of a preview feature or of a kind of data, a connected adapter that lacks the mode is no
        finding either: whoever asks hears it then. Where a module's own setting names the adapter, only an empty
        setting is none.
        """
        if not use.optional or use.problem is None:
            return False
        if use.setting is not None:
            return use.chosen is None
        if self.capabilities.bound(use.capability) is None:
            return True
        return use.adapter is not None and self.capabilities.offered_only_when_served(use.requester)

    def deferred(self, use: CapabilityUse) -> bool:
        """Only declared on-demand, unpinned operation uses can be neutral while explicitly off."""
        return (
            use.kind == "operation"
            and use.health_on_demand
            and use.problem is not None
            and self.capabilities.binding(use.capability) == (None, "off")
        )

    def _unmet_label(self, use: CapabilityUse) -> str:
        if self.deferred(use):
            return "on-demand: not configured"
        return "optional: not connected" if self.unconnected(use) else "unmet"

    def matrix(self) -> dict[str, str]:
        """Where data can go, one entry per requirement: `requester → need` to `adapter → hosts`, or the problem."""
        return {
            f"{use.requester} → {use.requirement}": (
                f"{self._unmet_label(use)}: {use.problem}" if use.problem else f"{use.adapter} → {', '.join(use.hosts)}"
            )
            for use in self.uses()
        }

    def checks(self) -> list[Check]:
        """A check per requirement, bad binding or binding key, and used adapter whose hosts are unknown."""
        checks = [
            Check(
                name=f"binding {key}",
                status=Status.DEGRADED,
                detail=f"[capabilities] {key} names no capability",
                fix=f"Use one of {', '.join(sorted(CAPABILITIES))} (with `_` or `-`), or remove the key",
                cause="A setting names a kind of connector Heinzel doesn't know",
            )
            for key in self.capabilities.unknown_keys
        ]
        for capability, adapter in self.capabilities.unknown_bindings():
            fix, cause, action = self._serve(capability, f"{adapter} isn't installed")
            checks.append(
                Check(
                    name=f"binding {capability}",
                    status=Status.DEGRADED,
                    detail=f"{capability} is bound to {adapter!r}, which no installed module provides",
                    fix=fix,
                    cause=cause,
                    action=action,
                )
            )
        checks.extend(self._default_checks())
        checks.extend(self._overlap_checks())
        uses = self.uses()
        checks.extend(self._host_checks(uses))
        checks.extend(self._choice_checks(uses))
        for use in uses:
            if self._misnamed(use):
                continue  # one finding for the setting says it for all of them
            name = f"{use.requirement} for {use.requester}"
            if use.problem is None:
                checks.append(Check(name=name, status=Status.UP, detail=f"served by {use.adapter}"))
            elif self.deferred(use):
                checks.append(Check(name=name, status=Status.UP, detail="on-demand: intentionally not configured"))
            elif self.unconnected(use):
                why = "not connected" if use.adapter is None else f"not offered: {use.problem}"
                detail = f"optional: {why}; to use it: {self.capabilities.command(use.capability, _module(use))}"
                checks.append(Check(name=name, status=Status.UP, detail=detail))
            else:
                fix, cause, action = self._serve(use.capability)
                checks.append(
                    Check(
                        name=name,
                        status=Status.DEGRADED,
                        detail=f"{use.capability}:{','.join(use.modes)}: {use.problem}",
                        fix=fix,
                        cause=cause,
                        action=action,
                    )
                )
        return checks or [Check(name="requirements", status=Status.UP, detail="no module declares capabilities")]

    @staticmethod
    def _misnamed(use: CapabilityUse) -> bool:
        """Whether a module's own setting names an adapter that can't serve `use`."""
        return use.setting is not None and use.chosen is not None and use.problem is not None

    def _choice_checks(self, uses: list[CapabilityUse]) -> list[Check]:
        """A finding per setting that names an adapter which is not installed or can't do what is needed (ADR 0141)."""
        wrong = {use.setting: use for use in reversed(uses) if self._misnamed(use)}
        checks: list[Check] = []
        for setting, use in sorted(wrong.items(), key=lambda item: str(item[0])):
            bound = self.capabilities.bound(use.capability)
            others = [
                f"{name} (your work is in it)" if name == bound else name
                for name in self.capabilities.takers(_module(use), use.capability)
            ]
            checks.append(
                Check(
                    name=str(setting),
                    status=Status.DEGRADED,
                    detail=use.problem or "",
                    fix=(
                        f"Choose another connector in {setting} ({' or '.join(others)})"
                        if others
                        else f"Install a connector that serves {use.capability}"
                    ),
                    cause=f"A connector you chose can't be used: {use.chosen}",
                    action=CheckAction(
                        kind="settings" if others else "install",
                        connector=_module(use) if others else None,
                        capability=None if others else use.capability,
                        command=self.capabilities.command(use.capability, _module(use)),
                    ),
                )
            )
        return checks

    def _serve(self, capability: str, cause: str | None = None) -> tuple[str, str, CheckAction]:
        """The fix, cause and one action of a check whose capability nobody serves: by cause, never a command.

        The command stays in the action, for a terminal; a web head shows its own button (ADR 0145).
        """
        installed = self.capabilities.installed(capability)
        if not installed:
            return (
                f"Install a connector that serves {capability}",
                cause or f"No connector serves {capability}",
                CheckAction(kind="install", capability=capability, command=self.capabilities.command(capability)),
            )
        return (
            f"Choose which connector serves {capability} ({' or '.join(installed)})",
            cause or f"No connector is chosen for {capability}",
            CheckAction(
                kind="bind",
                capability=capability,
                adapter=installed[0] if len(installed) == 1 else None,
                command=self.capabilities.command(capability),
            ),
        )

    def _overlap_checks(self) -> list[Check]:
        """A warning per capability whose switched-on adapters open links on the same host (ADR 0161).

        Such links are refused, never misrouted, but a connector that claims another's host breaks its links.
        """
        checks: list[Check] = []
        for spec in sorted(CAPABILITIES.values(), key=lambda spec: spec.name):
            names = self.capabilities.bindings(spec.name)[0]
            if len(names) < 2:  # noqa: PLR2004 - several
                continue
            claimed: dict[str, list[str]] = {}
            for adapter in self.capabilities.adapters:
                if adapter.let.capability == spec.name and adapter.let.adapter in names:
                    for host in self.capabilities.links(adapter):
                        claimed.setdefault(host, []).append(adapter.let.adapter)
            shared = {host: owners for host, owners in sorted(claimed.items()) if len(owners) > 1}
            if shared:
                where = "; ".join(f"{host}: {' and '.join(owners)}" for host, owners in shared.items())
                checks.append(
                    Check(
                        name=f"links {spec.name}",
                        status=Status.DEGRADED,
                        detail=f"{spec.name} connectors that are on open links on the same hosts ({where}), "
                        "so those links are refused",
                        fix=f"Switch one of them off in [capabilities] {spec.name}, or ask its plugin to fix its links",
                        cause=f"Some links don't open, because two connectors for {spec.name} want the same ones",
                    )
                )
        return checks

    def _default_checks(self) -> list[Check]:
        """A check per capability served by the core's default while another module's adapter could serve it.

        Installing a second provider binds nothing (ADR 0028, ADR 0055): this says which binding to write,
        e.g. a directory of record instead of the guesses from 1:1s. Binding the default explicitly silences it.
        """
        checks: list[Check] = []
        for spec in sorted(CAPABILITIES.values(), key=lambda spec: spec.name):
            bound = self.capabilities.bound(spec.name)
            if bound is None or not self.capabilities.defaulted(spec.name):
                continue
            provided = [a for a in self.capabilities.adapters if a.let.capability == spec.name]
            default = {a.module for a in provided if a.let.adapter == bound}
            # A plugin's adapter, not another core one: the core's own options (`gateway`) are chosen, not discovered.
            others = sorted(
                {a.let.adapter for a in provided if a.module not in default and a.distribution != CORE_DISTRIBUTION}
            )
            if not others:
                continue
            key = spec.name.replace("-", "_")
            checks.append(
                Check(
                    name=f"binding {spec.name}",
                    status=Status.DEGRADED,
                    detail=f"{spec.name} is served by the default, {bound}; {', '.join(others)} could serve it",
                    fix=f"Choose the connector for {spec.name}, or {bound} to keep it",
                    cause=f"Two connectors can serve {spec.name}: {bound} and {others[0]}",
                    action=CheckAction(
                        kind="bind",
                        capability=spec.name,
                        adapter=others[0],
                        command=f"hz system config set capabilities.{key} {others[0]}",
                    ),
                )
            )
        return checks

    def _host_checks(self, uses: list[CapabilityUse]) -> list[Check]:
        """A check per adapter that is bound or serves a requirement and whose hosts couldn't be read.

        An installed adapter nobody uses doesn't make doctor degraded: it sends nothing anywhere.
        """
        used = {(use.capability, use.adapter) for use in uses}
        return [
            Check(
                name=f"hosts of {adapter.let.name}",
                status=Status.DEGRADED,
                detail=f"{problem}; shown as {UNKNOWN_HOSTS}",
                fix=(
                    f"Check the settings of {adapter.module} with `hz system config show` and set a valid URL or "
                    f"host name in your user configuration; if they are valid, report it to {adapter.distribution}"
                ),
                cause=f"Heinzel can't tell where {adapter.let.name} sends your data",
            )
            for adapter in self.capabilities.adapters
            if (adapter.let.capability, adapter.let.adapter) in used
            or self.capabilities.bound(adapter.let.capability) == adapter.let.adapter
            if (problem := self.capabilities.hosts(adapter)[1])
        ]
