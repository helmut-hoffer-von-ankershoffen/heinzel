"""Temporary requirements for a manual update, and the receipt policy they leave behind.

The plan names a version for hz and each plugin it asked. uv gets each as a transient exact constraint (`name==version`)
beside the receipt's own policy, only for this run: one attempt at a time, so a plugin stepped back to the version it
has isn't held to its new one too. Afterwards the guards are taken out of the receipt again (as the automatic update
does), so its `>=` floors keep following releases. If the metadata names another version anyway, the tool folder is
put back from its copy and the person is asked to look at the plan again. When a plugin falls back to its installed
index version, the receipt follows its original requirement again.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._update_rules",
]

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

from heinzel import HeinzelError
from heinzel.kernel import CorePin, Installation, ToolConstraintPolicy
from heinzel.modules.system.updater._update_rules import Installed, Mode
from heinzel.services.core._restart_first import RESTART_FIRST


class Held:
    """What one agreed install holds exactly, and the receipt policy to keep."""

    def __init__(
        self,
        exact: Mapping[str, str],
        receipt: bytes | None = None,
        policy: ToolConstraintPolicy | None = None,
        *older: object,
        instead: Mapping[str, str] | None = None,
    ) -> None:
        """`exact` is the version each distribution must end at, by canonical name; empty when nothing is held.

        `instead` is what `exact` changes to before a plugin would be taken out (`give_way`).

        Raises:
            HeinzelError: In an older hz that has replaced its files: it gives no receipt, or also a copy to put back.
                Its steps are not these; nothing is installed.
        """
        if receipt is None or older:
            raise HeinzelError(RESTART_FIRST)
        self.exact = exact
        self.instead = instead or {}
        self.receipt = receipt
        self.policy = policy

    def give_way(self) -> bool:
        """Hold `instead` from now on; whether that changes anything, which it does once at most."""
        if not self.instead:
            return False
        self.exact, self.instead = {**self.exact, **self.instead}, {}
        return True

    def spares(self, suspects: Sequence[str], modes: dict[str, Mode], untouchable: Collection[str]) -> bool:
        """Give way before a plugin is taken out: each was tried at the version it has, or none is left to step down.

        hz then stays, so every plugin is tried at its new version again: one that stepped down for hz's new version
        would be installed at one commit and follow its branch no more.
        """
        if (suspects and all(modes[name] == "new" for name in suspects)) or not self.give_way():
            return False
        modes.update(dict.fromkeys(modes.keys() - set(untouchable), "new"))
        return True

    def settle_guards(self, installation: Installation, modes: Mapping[str, Mode], selected: list[str]) -> list[str]:
        """Remove the guards used to install the agreed versions, or return the versions uv installed instead."""
        if self.policy is None or not (added := guards(self.exact, modes)):
            return []
        metadata = installation.verify_installed_requirements(selected)
        if differ := disagreeing(added, metadata):
            return [f"{name} {metadata.get(name, 'nothing')}" for name in differ]
        installation.remove_transient_tool_constraint(
            expected=installation.startup_fingerprint(), original=self.policy, added=added
        )
        return []

    def restore_index_requirements(
        self,
        installation: Installation,
        plugins: Sequence[CorePin],
        modes: Mapping[str, Mode],
        before: Mapping[str, Installed],
    ) -> None:
        """Keep the old versions for this install and restore the index requirements that allowed them."""
        kept: dict[str, str] = {}
        for plugin in plugins:
            if plugin.kind != "index":
                continue
            requirement = Requirement(plugin.requirement)
            name = canonicalize_name(requirement.name)
            if (
                modes[name] == "keep"
                and (installed := before.get(name)) is not None
                and requirement.specifier != SpecifierSet(f"=={installed.version}")
            ):
                kept[name] = plugin.requirement
        if kept:
            generation = installation.startup_fingerprint()
            installation.verify_installed_requirements(
                list(kept.values()), constraints=tuple(f"{name}=={before[name].version}" for name in kept)
            )
            installation.restore_receipt_requirements(expected=generation, original=self.receipt, names=list(kept))


def guards(exact: Mapping[str, str], modes: Mapping[str, Mode]) -> tuple[str, ...]:
    """The exact constraints of one attempt: hz, and each plugin that goes in at its new version (`new`)."""
    return tuple(
        f"{name}=={version}" for name, version in exact.items() if name == "heinzel" or modes.get(name) == "new"
    )


def within(constraints: Sequence[str], exact: Mapping[str, str], current: str) -> dict[str, str]:
    """`exact` as the constraints of an installation whose pins are kept allow it.

    hz stays at `current` where they don't allow its release. Nothing is held beside a constraint that names a file:
    that one holds hz by itself.
    """
    own = [item for item in map(Requirement, constraints) if canonicalize_name(item.name) == "heinzel"]
    if any(item.url is not None for item in own):
        return {}
    allowed = all(item.specifier.contains(exact["heinzel"], prereleases=True) for item in own)
    return {**exact, "heinzel": exact["heinzel"] if allowed else current}


def attempt_constraints(base: Path | None, added: tuple[str, ...], scratch: Path) -> Path | None:
    """The constraints file of one attempt: the receipt's own policy, then `added`; `base` alone without any."""
    if not added:
        return base
    lines = base.read_text(encoding="utf-8").splitlines() if base is not None else []
    path = scratch / "constraints.txt"
    path.write_text("\n".join([*lines, *added]) + "\n", encoding="utf-8")
    return path


def disagreeing(added: tuple[str, ...], metadata: Mapping[str, str]) -> list[str]:
    """Each held distribution whose installed metadata names another version than the plan."""
    held = dict(item.split("==", 1) for item in added)
    return [
        name for name, version in held.items() if name not in metadata or Version(metadata[name]) != Version(version)
    ]
