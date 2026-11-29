"""An update a person agreed to installs exactly the versions of that plan, or nothing.

The plan names a version for hz and each plugin it asked. uv gets each as a transient exact constraint (`name==version`)
beside the receipt's own policy, only for this run: one attempt at a time, so a plugin stepped back to the version it
has isn't held to its new one too. Afterwards the guards are taken out of the receipt again (as the automatic update
does), so its `>=` floors keep following releases. If the metadata names another version anyway, the tool folder is
put back from its copy and the person is asked to look at the plan again.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._update_rules",
]

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from packaging.version import Version

from heinzel.kernel import ToolConstraintPolicy
from heinzel.modules.system.updater._announced import ToolSnapshot
from heinzel.modules.system.updater._update_rules import Before, Mode


@dataclass
class Held:
    """What one agreed install holds exactly, the receipt policy to keep, and the copy to put back from."""

    exact: Mapping[str, str]
    """The version each distribution must end at, by canonical name; empty when nothing is held."""
    policy: ToolConstraintPolicy | None = None
    snapshot: ToolSnapshot | None = None
    before: Before | None = None


def guards(exact: Mapping[str, str], modes: Mapping[str, Mode]) -> tuple[str, ...]:
    """The exact constraints of one attempt: hz, and each plugin that goes in at its new version (`new`)."""
    return tuple(
        f"{name}=={version}" for name, version in exact.items() if name == "heinzel" or modes.get(name) == "new"
    )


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
