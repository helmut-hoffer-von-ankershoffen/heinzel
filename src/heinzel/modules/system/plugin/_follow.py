"""Keep the plugin history at what is installed, so a restore never offers an older version (ADR 0047).

A plugin moves in more ways than an add: an automatic update, `hz system update`, the installer, or an older hz whose
updates wrote nothing. So the history is compared with the tool's own receipt after every update and whenever the web
server starts, and a plugin that moved, or that no line names yet, gets an `add` line. `add` is the action every
released hz already reads; `recorded_by` says that the updater wrote it, not that someone added the plugin.
"""

__lazy_modules__ = ["heinzel.modules.system.plugin._models", "heinzel.modules.system.plugin._restore"]

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel.kernel import Installation
from heinzel.modules.system.plugin._models import PluginEvent
from heinzel.modules.system.plugin._restore import as_floor, recorded


def moved(installation: Installation, history: Path) -> list[PluginEvent]:
    """A new line for each installed plugin whose last recorded requirement isn't the installed one.

    None outside a uv tool or with a history that can't be read. A plugin installed from a file or folder of this
    machine is left out: `develop` records its own, and a kept copy stands in for the source that is recorded.
    A `HeinzelError` of the installation (metadata that can't be read safely) passes through.
    """
    known = recorded(history)
    if known is None and history.exists():
        return []
    entries = [Requirement(item) for item in (installation.requirements() or [])[1:]]
    remote = {
        str(canonicalize_name(r.name)): r for r in entries if not (r.url or "").startswith(("file:", "git+file:"))
    }
    if not remote:
        return []
    versions = installation.installed_versions(list(remote))
    last = _last_events(history)
    lines: list[PluginEvent] = []
    for name, requirement in remote.items():
        if (version := versions.get(name)) is None:
            continue
        wanted = _exact(requirement, version)
        before, latest = last.get(name, (None, None))
        if _same(wanted, (known or {}).get(name)) or (not requirement.url and _unmoved(latest, version)):
            continue  # an unpin names no version in its requirement, but the plugin has not moved since
        lines.append(
            PluginEvent(
                at=datetime.now(UTC),
                action="add",
                distribution=name,
                requirement=wanted,
                source="git" if (requirement.url or "").startswith("git+") else "pypi" if not requirement.url else None,
                version=version,
                publisher=before.publisher if before else None,
                private_repository=before.private_repository if before else None,
                recorded_by="updater",
            )
        )
    return lines


def follow(installation: Installation, history: Path, *, settled: bool) -> list[str]:
    """Record every plugin that moved and name it; with `settled` only from a tool that is as last recorded.

    What `moved` and `append` raise passes through.
    """
    lines = moved(installation, history)
    if not lines or (settled and not installation.startup_state_matches()):
        return []
    append(history, lines)
    return [line.distribution for line in lines if line.distribution]


def append(history: Path, lines: list[PluginEvent]) -> None:
    """Add `lines` to the history; an `OSError` passes through."""
    history.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with history.open("a", encoding="utf-8") as file:
        file.write("".join(f"{line.model_dump_json()}\n" for line in lines))


def _exact(requirement: Requirement, version: str) -> str:
    """The requirement as recorded: from an index at the installed version, anything else as the receipt has it.

    A range with an upper bound stays as chosen: the version alone would lose the bound.
    """
    if requirement.url is not None or requirement.marker is not None:
        return str(requirement)
    if any(item.operator not in {"==", ">="} or item.version.endswith(".*") for item in requirement.specifier):
        return str(requirement)
    extras = f"[{','.join(sorted(requirement.extras))}]" if requirement.extras else ""
    return f"{requirement.name}{extras}=={version}"


def _same(wanted: str, known: str | None) -> bool:
    """Whether a restore from `known` would ask for the same as one from `wanted`."""
    if known is None:
        return False
    try:
        return Requirement(as_floor(wanted)) == Requirement(as_floor(known))
    except InvalidRequirement:
        return False


def _unmoved(latest: PluginEvent | None, version: str) -> bool:
    """Whether the last line already names an index plugin at the installed version."""
    if latest is None or latest.version != version or latest.requirement is None or latest.action == "develop":
        return False
    return " @ " not in latest.requirement


def _last_events(history: Path) -> Mapping[str, tuple[PluginEvent | None, PluginEvent]]:
    """Each plugin's last add (its publisher, whether it is private) and its last line that sets a requirement."""
    if not history.is_file():
        return {}
    found: dict[str, tuple[PluginEvent | None, PluginEvent]] = {}
    for text in filter(str.strip, history.read_text(encoding="utf-8").splitlines()):
        event = PluginEvent.model_validate_json(text)
        if not event.distribution:
            continue
        name = str(canonicalize_name(event.distribution))
        if event.action == "remove":
            found.pop(name, None)
        elif event.action in {"add", "develop", "unpin"}:
            found[name] = (event if event.action == "add" else found.get(name, (None, event))[0], event)
    return found
