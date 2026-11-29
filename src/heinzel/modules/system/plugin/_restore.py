"""The recorded plugin set: what the history says is installed, read back after a rebuilt environment dropped it (25i3).

`PluginService.recorded`, `missing_check` and `restore` use these; the install itself stays in the service.
"""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._models",
]

import contextlib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel import Check, Status
from heinzel.modules.system.plugin._models import PluginEvent, PluginInfo, PluginRestore, RecordedPlugin

RESTORE = "hz system plugin restore"
"""The command that adds back the recorded plugins the environment lacks (25i3)."""


def recorded(path: Path) -> dict[str, str] | None:
    """The history folded into `{distribution: requirement}`: the last add wins and a remove deletes the entry.

    None when there is no history or a line of it can't be parsed: nothing is guessed then.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else None
    except (OSError, UnicodeError):
        return None
    if lines is None:
        return None
    found: dict[str, str] = {}
    for line in filter(str.strip, lines):
        try:
            event = PluginEvent.model_validate_json(line)
        except ValueError:
            return None
        if event.distribution is None:
            continue
        name = str(canonicalize_name(event.distribution))
        if event.action == "remove":
            found.pop(name, None)
        elif event.action in {"add", "unpin"} and event.requirement:
            found[name] = event.requirement
        elif event.action == "develop" and event.requirement:
            found[name] = f"{name} @ {Path(event.requirement).as_uri()}"
    return found


def present(requirements: list[str] | None, loaded: Callable[[], Iterable[PluginInfo]]) -> set[str]:
    """The plugins in the environment: the uv receipt's (after hz itself), or the loaded ones outside a uv tool."""
    if requirements is None:
        return {str(canonicalize_name(p.distribution)) for p in loaded()}
    found: set[str] = set()
    for item in requirements[1:]:
        with contextlib.suppress(InvalidRequirement):
            found.add(str(canonicalize_name(Requirement(item).name)))
    return found


def missing(recorded_set: Mapping[str, str], installed: set[str]) -> list[RecordedPlugin]:
    """Each recorded plugin the environment doesn't have, with the requirement a restore adds it with."""
    return [
        RecordedPlugin(distribution=name, requirement=as_floor(requirement))
        for name, requirement in recorded_set.items()
        if name not in installed
    ]


def missing_check(
    history: Path, recorded_set: Mapping[str, str] | None, lacking: Callable[[], list[RecordedPlugin]]
) -> Check:
    """Health: every plugin the history records is in the environment; else each one and the fix."""
    name = "recorded plugins"
    if recorded_set is None:
        detail = (
            "the plugin history can't be read, so nothing is compared"
            if history.is_file()
            else "no plugin history, so nothing is compared"
        )
        return Check(name=name, status=Status.UP, detail=detail)
    if not (found := lacking()):
        return Check(name=name, status=Status.UP, detail="every recorded plugin is installed")
    names = ", ".join(p.distribution for p in found)
    verb = "is" if len(found) == 1 else "are"
    return Check(
        name=name,
        status=Status.DEGRADED,
        detail=f"{names} {verb} recorded but not installed",
        fix=f"Run `{RESTORE}`",
        cause="Plugins dropped from the environment",
    )


def preview(found: list[RecordedPlugin], *, confirm: bool) -> PluginRestore | None:
    """The answer of a restore that installs nothing (none missing, or not confirmed); None when it must install."""
    if not found:
        return PluginRestore(
            missing=[], done=confirm, restart_required=False, message="Every recorded plugin is installed."
        )
    if confirm:
        return None
    return PluginRestore(
        missing=found,
        done=False,
        restart_required=False,
        next=[f"{RESTORE} --confirm"],
        message=f"Recorded but not installed: {', '.join(p.distribution for p in found)}.",
    )


def as_floor(requirement: str) -> str:
    """An exact index pin (`name==1.2`) as a floor (`name>=1.2`), so a restored plugin follows releases again.

    Everything else stays as recorded: a git spec at its commit, a range, a path.
    """
    try:
        parsed = Requirement(requirement)
    except InvalidRequirement:
        return requirement
    specifiers = list(parsed.specifier)
    if parsed.url is not None or parsed.marker is not None or len(specifiers) != 1:
        return requirement
    only = specifiers[0]
    if only.operator != "==" or only.version.endswith(".*"):
        return requirement
    extras = f"[{','.join(sorted(parsed.extras))}]" if parsed.extras else ""
    return f"{parsed.name}{extras}>={only.version}"
