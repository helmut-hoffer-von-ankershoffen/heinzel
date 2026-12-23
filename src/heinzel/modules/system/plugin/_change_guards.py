"""What a change of plugins checks around uv: held plugins, a keep cut short, repositories that can't be read."""

import contextlib
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import urlsplit

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import Installation
from heinzel.kernel._install_source import cut_short_change, missing_kept_copies


def distributions_in_spec(spec: str) -> set[str]:
    """Best-effort guess of the distribution a spec installs, so adding a plugin again replaces the old copy."""
    names: set[str] = set()
    with contextlib.suppress(InvalidRequirement):
        names.add(canonicalize_name(Requirement(spec).name))
    parts = urlsplit(spec.split(" @ ", 1)[-1].removeprefix("git+"))
    key, _, subdirectory = parts.fragment.partition("=")
    if key == "subdirectory" and subdirectory.strip("/"):
        # A monorepo: the plugin is named after its directory, not after the repository or the ref.
        tail = subdirectory.rstrip("/").rsplit("/", 1)[-1]
    else:
        # The ref after `@` may hold slashes (`@feat/x`), so the repository is what comes before it.
        tail = parts.path.split("@", 1)[0].rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    if tail:
        names.add(canonicalize_name(tail))
    return names


def require_settled(state_dir: Path) -> None:
    """Refuse a change while an earlier keep or skip is not put back.

    Raises:
        HeinzelError: If one was cut short.
    """
    if cut_short_change(state_dir):
        msg = "An earlier keep or skip of a plugin was cut short. Run `hz system keep` first, then try again."
        raise HeinzelError(msg)


def require_kept_copies(installation: Installation, command: list[str]) -> None:
    """Refuse a command that installs a held plugin's kept copy which is gone.

    Raises:
        HeinzelError: If one is missing.
    """
    used = [p for p in installation.plugin_pins() if p.ref and any(Path(p.ref).name in c for c in command)]
    if gone := missing_kept_copies(used):
        raise HeinzelError(gone)


def run_uv(  # noqa: PLR0913, PLR0917 - what Installation.run takes, and what explains its failure
    installation: Installation,
    probe: Callable[[str], str | None],
    command: list[str],
    failure: str,
    activity: str,
    environment: Mapping[str, str] | None,
    constraints: tuple[str, ...] = (),
) -> None:
    """Run uv; a failure beside a plugin whose repository can't be read says how to get past it.

    Raises:
        HeinzelError: If uv fails.
    """
    try:
        if constraints:
            installation.run(command, failure, activity, environment, additional_constraints=constraints)
        else:
            installation.run(command, failure, activity, environment)
    except HeinzelError as exc:
        if hint := _keep_hint(installation, probe, command):
            msg = f"{exc}\n{hint}"
            raise HeinzelError(msg) from exc
        raise


def _keep_hint(installation: Installation, probe: Callable[[str], str | None], command: list[str]) -> str | None:
    """How to keep each installed plugin that `command` reinstalls from a repository that can't be read."""
    if command[1:3] != ["tool", "install"]:
        return None
    lines: list[str] = []
    names: list[str] = []
    for pin in installation.plugin_pins():
        if pin.git is None or not any(pin.git in part for part in command) or (reason := probe(pin.git)) is None:
            continue
        name = str(canonicalize_name(pin.name.partition("[")[0]))
        lines.append(f"Can't read the repository of {name}: {reason}.")
        if not reason.endswith(("(network error)", "in a terminal on that Mac")):  # neither lasts
            names.append(name)
    if names:
        keep = " && ".join(f"hz system keep {name}" for name in names)
        lines.append(f"To keep it as installed and go on, first run: {keep}")
    return "\n".join(lines) or None


def held_while_changing(
    installation: Installation, command: list[str], adding: str | None, alongside: frozenset[str] = frozenset()
) -> tuple[str, ...]:
    """Keep the other index plugins at their installed versions while one plugin changes.

    The receipt names them without a version, so a reinstall would upgrade each to the newest release as a side
    effect. These are transient: `hz system update` still moves them. Whatever `adding` names is what the person
    asked to change, so it stays free.
    """
    if not installation.is_tool or command[1:3] != ["tool", "install"]:
        return ()
    changing: set[str] = set(alongside)
    if adding:
        changing |= distributions_in_spec(adding)
    names: list[str] = []
    for index, part in enumerate(command):
        if part == "--with":
            requirement = Requirement(command[index + 1])
            name = canonicalize_name(requirement.name)
            if not requirement.url and not requirement.specifier and name not in changing:
                names.append(name)
    versions = installation.installed_versions(names) if names else {}
    return tuple(f"{name}=={versions[name]}" for name in names if name in versions)
