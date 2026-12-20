"""The update service's report: what became of each plugin, the installed versions, and what a failure left running.

`UpdateInstall` builds on it (`_update_install`).
"""

__lazy_modules__ = [
    "heinzel.modules.system._models",
    "heinzel.modules.system.updater._update_rules",
]

import json
import shlex
from collections.abc import Collection, Mapping

from packaging.utils import canonicalize_name
from packaging.version import Version

from heinzel import HeinzelError
from heinzel.kernel import CorePin
from heinzel.modules.system._models import PluginUpdate
from heinzel.modules.system.updater._update_heads import UpdateHeads
from heinzel.modules.system.updater._update_rules import AGREED, Installed, Mode, blocking_plugins, pinned_ref

NEEDS = "It needs "
"""How the reason of a plugin taken out with the plugin it needs begins (`_drop_dependents`)."""


NOT_REMOVED = "No plugin was removed."
"""Ends the refusal of an update that a skipped or kept plugin doesn't allow."""


class UpdateReport(UpdateHeads):
    """Reports an update: each plugin's outcome, the versions installed, and what a failure left running."""

    @staticmethod
    def plugin_name(pin: CorePin) -> str:
        """The canonical distribution name of a plugin's requirement."""
        return str(canonicalize_name(pin.name.partition("[")[0]))

    def skip_reason(self, name: str, version: str | None) -> str:
        """Why an update left a held plugin as it was."""
        raise NotImplementedError

    def _plugin_updates(  # noqa: PLR0913, PLR0917 - the plugins and everything known about each
        self,
        plugins: list[CorePin],
        modes: dict[str, Mode],
        reasons: dict[str, str],
        before: dict[str, Installed],
        after: dict[str, Installed],
        skipped: Collection[str],
    ) -> list[PluginUpdate]:
        """Report each plugin: upgraded, unchanged, skipped, or failed with what became of it."""
        updates = list[PluginUpdate]()
        for plugin in plugins:
            name = self.plugin_name(plugin)
            old, new = before.get(name), after.get(name)
            old_version, new_version = (old.version if old else None), (new.version if new else None)
            if name in skipped:
                reason = self.skip_reason(name, new_version)
                updates.append(
                    PluginUpdate(
                        distribution=name,
                        status="skipped",
                        before=old_version,
                        after=new_version,
                        reason=reason,
                        checked=False,
                    )
                )
                continue
            match modes[name]:
                case "drop":
                    handle = plugin.requirement
                    add = f"hz system plugin add {shlex.quote(handle)} --confirm"
                    reason = (
                        f"{reasons[name]} It was taken out of the installation with it (disabled), and hz was updated "
                        f"without them. Once the plugin it needs is back: {add}"
                        if reasons[name].startswith(NEEDS)
                        else f"{reasons[name]} It does not allow the new hz, so it was taken out of the installation "
                        f"(disabled), and hz was updated without it. Once a release allows the new hz: {add}"
                    )
                    updates.append(
                        PluginUpdate(
                            distribution=name,
                            status="failed",
                            before=old_version,
                            after=None,
                            disabled=True,
                            reason=reason,
                            next=[add],
                        )
                    )
                case "keep":
                    reason = (
                        f"{reasons[name]} It stays at {old_version or 'its version'}, which still works with the new "
                        "hz; update it when its maintainers release a version that does."
                    )
                    updates.append(
                        PluginUpdate(
                            distribution=name, status="failed", before=old_version, after=new_version, reason=reason
                        )
                    )
                case _:
                    changed = (
                        old is not None
                        and new is not None
                        and (old.version, old.revision) != (new.version, new.revision)
                    )
                    updates.append(
                        PluginUpdate(
                            distribution=name,
                            status="upgraded" if changed else "unchanged",
                            before=old_version,
                            after=new_version,
                            pinned=None if name in AGREED.get().asked else pinned_ref(plugin),
                        )
                    )
        return updates

    def _unchanged(self, plugin: CorePin, before: Mapping[str, Installed], failure: str | None) -> PluginUpdate:
        name = self.plugin_name(plugin)
        version = before[name].version if name in before else None
        return PluginUpdate(
            distribution=name,
            status="failed" if failure else "unchanged",
            before=version,
            after=version,
            reason=failure,
            pinned=pinned_ref(plugin),
            checked=False,
        )

    def _plugin_versions(self, *, strict: bool = False) -> dict[str, Installed]:
        """Get plugin versions; ordinary pre-update reports can tolerate an unavailable runtime.

        Raises:
            HeinzelError: If strict post-update inspection cannot read the inventory.
        """
        try:
            items = json.loads(self._installation.hz("system", "plugin", "list", "--json"))
            return {
                canonicalize_name(str(i["distribution"])): Installed(str(i["version"]), i.get("revision"))
                for i in items
            }
        except (HeinzelError, ValueError, KeyError, TypeError) as exc:
            if strict:
                msg = "The updated plugin inventory could not be verified."
                raise HeinzelError(msg) from exc
            return {}

    @staticmethod
    def _verify_plugin_versions(metadata: dict[str, str], actual: dict[str, Installed]) -> None:
        for name, version in metadata.items():
            if name != "heinzel" and (name not in actual or Version(actual[name].version) != Version(version)):
                msg = "The updated plugin inventory does not match its inspected metadata."
                raise HeinzelError(msg)

    def _failure(  # noqa: PLR0913 - retain the exact environment for recovery
        self,
        pin: CorePin,
        plugins: list[CorePin],
        current: str,
        target: str | None,
        output: str,
        *,
        environment: Mapping[str, str],
        original: str | None,
    ) -> str:
        """What failed, which plugins are named in it, and that the previous hz still works or was put back."""
        to = f" to {target}" if target else ""
        blocking = [] if NOT_REMOVED in output else blocking_plugins([p.requirement for p in plugins], output)
        named = (
            f" The plugin{'s' if len(blocking) > 1 else ''} {', '.join(blocking)} could not be kept either."
            if blocking
            else ""
        )
        headline = f"Could not update hz {current}{to}.{named}"
        recovery = self._still_working(pin, plugins, current, environment, original)
        return "\n".join(filter(None, [headline, recovery, output]))

    def _still_working(
        self, pin: CorePin, plugins: list[CorePin], current: str, environment: Mapping[str, str], original: str | None
    ) -> str:
        """Probe only the captured generation; otherwise try restoring the old receipt without executing it.

        uv replaces a tool environment only once the new one resolved and installed, so a failed `uv tool install`
        usually leaves the previous one in place. A restore is not proof that the old bytes were restored.
        """
        if self._same_generation(original):
            try:
                return f"hz {self._version()} is still installed, with every plugin."
            except HeinzelError:
                pass
        restore = self._installation.tool_install_command(
            pin.requirement, [p.requirement for p in plugins], original=True
        )
        try:
            restored = self._installation.attempt(restore, f"Restoring hz {current}", environment, recovery=True)
            if restored.returncode == 0 and self._same_generation(original):
                return f"hz {self._version()} was restored, with every plugin."
        except HeinzelError:
            pass
        return f"hz may not start; restore it with: {self._installation.tool_restore_hint(restore)}"
