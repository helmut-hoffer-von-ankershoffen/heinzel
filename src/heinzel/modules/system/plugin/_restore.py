"""The recorded plugin set: what the history says is installed, read back after a rebuilt environment dropped it (25i3).

`RecordedSet` is the part of `PluginService` that reads the record and forgets from it; the installs of `restore` stay
in the service.
"""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._change_guards",
    "heinzel.modules.system.plugin._models",
]

import contextlib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit
from urllib.request import url2pathname

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel import Check, Kernel, Status
from heinzel.kernel import Installation
from heinzel.kernel._install_source import KEPT_FOLDER
from heinzel.modules.system.plugin._change_guards import require_settled
from heinzel.modules.system.plugin._models import (
    PluginChange,
    PluginEvent,
    PluginInfo,
    PluginRestore,
    RecordedPlugin,
)
from heinzel.modules.system.plugin._receipts import PluginReceipts

RESTORE = "hz system plugin restore"
"""The command that adds back the recorded plugins the environment lacks (25i3)."""
FORGET = "hz system plugin remove"
"""Followed by a recorded plugin that is not installed, the command that drops it from the record."""


class RecordedSet:
    """The recorded set: what the history says is installed, read back after a rebuilt environment dropped it (25i3)."""

    _installation: Installation
    _kernel: Kernel
    _receipts: PluginReceipts

    if TYPE_CHECKING:  # what `PluginService` brings

        def installed(self) -> list[PluginInfo]: ...

        def _history_path(self) -> Path: ...

        def _exclusive(self) -> contextlib.AbstractContextManager[None]: ...

        def _record(self, action: Literal["remove"], distribution: str) -> None: ...

    def recorded(self) -> dict[str, str] | None:
        """The history folded into `{distribution: requirement}`; None without a readable history."""
        return recorded(self._history_path())

    def _missing(self, recorded_set: Mapping[str, str]) -> list[RecordedPlugin]:
        """Each recorded plugin the environment doesn't have, with the requirement a restore adds it with."""
        return missing(recorded_set, present(self._installation.requirements(), self.installed))

    def missing_check(self) -> Check:
        """Health: every plugin the history records is in the environment; else each one and the fix."""
        found = self.recorded()
        return missing_check(self._history_path(), found, lambda: self._missing(found or {}))

    def _forget(self, name: str) -> PluginChange | None:
        """Record the removal of a plugin the history has and the environment lacks; None for any other name.

        Raises:
            HeinzelError: If another plugin change runs, or a keep or skip was cut short: its plugin may only be away.
        """
        if name not in (self.recorded() or {}):
            return None
        with self._receipts.installing(), self._exclusive():
            lacking = {p.distribution for p in self._missing(self.recorded() or {})}
            if name not in lacking or name in {canonicalize_name(p.distribution) for p in self.installed()}:
                return None
            require_settled(self._kernel.settings.state_dir)
            self._record("remove", name)
            return forgotten(self._kernel.settings.state_dir, name, self.installed())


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
    verb = "is" if len(found) == 1 else "are"
    restorable, gone = split(found)
    return Check(
        name=name,
        status=Status.DEGRADED,
        detail="; ".join([f"{_names(found)} {verb} recorded but not installed", *map(_gone_line, gone)]),
        fix=_fix(found, restorable=bool(restorable)),
        cause="A plugin you installed is gone" if len(found) == 1 else f"{len(found)} plugins you installed are gone",
    )


def _fix(found: list[RecordedPlugin], *, restorable: bool) -> str:
    """Both ways out: add them back, if any can be, or forget each one."""
    forget = ", ".join(f"`{FORGET} {p.distribution}`" for p in found)
    one = len(found) == 1
    if not restorable:
        return f"Run {forget} to forget {'it' if one else 'them'}"
    other = f"{forget} to forget it" if one else f"forget them: {forget}"
    return f"Run `{RESTORE}`, or {other}"


def gone_path(requirement: str) -> Path | None:
    """The directory or file on this machine a requirement installs from, when it no longer exists; else None."""
    url = requirement.split(" @ ", 1)[-1]
    if not url.startswith(("file:", "git+file:")):
        return None
    location = urlsplit(url.removeprefix("git+")).path
    if url.startswith("git+"):
        location = location.split("@", 1)[0]  # the ref; a path holding `@` is refused at add
    path = Path(url2pathname(location))
    return None if path.exists() else path


def split(found: list[RecordedPlugin]) -> tuple[list[RecordedPlugin], list[RecordedPlugin]]:
    """Those a restore can add, and those whose local path is gone."""
    gone = [p for p in found if gone_path(p.requirement) is not None]
    return [p for p in found if p not in gone], gone


def _names(found: list[RecordedPlugin]) -> str:
    return ", ".join(p.distribution for p in found)


def _gone_line(plugin: RecordedPlugin) -> str:
    return f"the local path of {plugin.distribution} no longer exists ({gone_path(plugin.requirement)})"


def _unavailable_text(gone: list[RecordedPlugin]) -> str:
    """One sentence for each plugin a restore leaves out, with the command that forgets it."""
    return "".join(f" Left out: {_gone_line(p)}; `{FORGET} {p.distribution}` forgets it." for p in gone)


def forgotten(state_dir: Path, name: str, plugins: list[PluginInfo]) -> PluginChange:
    """The answer of a `remove` that only dropped `name` from the record. A kept wheel of it is never deleted."""
    message = f"Forgot {name}: it was recorded but not installed. Nothing was uninstalled and no restart is needed."
    if wheels := sorted((state_dir / KEPT_FOLDER / name).glob("*/*.whl")):
        message += f" Its kept copy stays at {', '.join(map(str, wheels))}."
    return PluginChange(
        action="remove",
        done=True,
        distribution=name,
        candidate=None,
        plugins=plugins,
        restart_required=False,
        next=[],
        message=message,
    )


def restored(added: list[RecordedPlugin], gone: list[RecordedPlugin]) -> PluginRestore:
    """The answer of a restore that installed `added` and left `gone` out."""
    return PluginRestore(
        missing=added,
        unavailable=gone,
        done=True,
        restart_required=True,
        message=f"Added back {_names(added)}; restart to load them.{_unavailable_text(gone)}",
    )


def preview(found: list[RecordedPlugin], gone: list[RecordedPlugin], *, confirm: bool) -> PluginRestore | None:
    """The answer of a restore that installs nothing (nothing to add, or not confirmed); None when it must install."""
    if not found and not gone:
        return PluginRestore(
            missing=[], done=confirm, restart_required=False, message="Every recorded plugin is installed."
        )
    if confirm and found:
        return None
    what = f"Recorded but not installed: {_names(found)}." if found else "Nothing can be restored."
    return PluginRestore(
        missing=found,
        unavailable=gone,
        done=False,
        restart_required=False,
        next=[f"{RESTORE} --confirm"] if found else [],
        message=what + _unavailable_text(gone),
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
