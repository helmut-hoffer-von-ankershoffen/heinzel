"""Scoped standard-app installation; existing tools use the kernel's guarded recovery path."""

import hashlib
import json
import os
import platform
import re
import shlex
import stat
import subprocess
import sys
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from email.parser import BytesParser
from importlib.metadata import distributions
from itertools import islice
from pathlib import Path
from typing import Any, NoReturn, cast
from urllib.parse import parse_qs, urlsplit

from packaging.requirements import Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from heinzel import HeinzelError, Progress
from heinzel.heads._kept_versions import Kept, keep
from heinzel.kernel import Installation, run_bounded_process, subprocess_environment
from heinzel.services.install import _tool_links
from heinzel.services.install._reinstall_advice import repair_command, tool_version

ENTRYPOINTS = ("hz", "hz-install", "heinzel")
MAX_WHEEL = 128 * 1024 * 1024
MAX_METADATA = 1024 * 1024
MAX_METADATA_TOTAL = 16 * MAX_METADATA
MAX_SITE_DIRS = 32
MAX_SITE_ENTRIES = 10000
MAX_HEADER_LENGTH = 256
MAX_MANAGED_PYTHONS = 1024
MAX_MANAGED_PATH = 4096
VERSION_ERROR = "Installed app versions cannot be safely inspected; inspect or update the composition manually."


@dataclass(frozen=True, slots=True)
class ToolTarget:
    """The uv-resolved store and executable directory for one installation."""

    store: Path
    binary: Path

    @property
    def prefix(self) -> Path:
        """The managed application environment."""
        return self.store / "heinzel"

    @property
    def environment(self) -> dict[str, str]:
        """Bind both uv target directories explicitly."""
        return {"UV_TOOL_DIR": str(self.store), "UV_TOOL_BIN_DIR": str(self.binary)}


def resolve_target(uv: str, *, create: bool = True) -> ToolTarget:
    """Resolve uv's configured destinations before selecting an existing tool.

    Raises:
        HeinzelError: If uv does not identify absolute, owned destinations.
    """
    paths: list[Path] = []
    for options in ([], ["--bin"]):
        result = subprocess.run(  # noqa: S603 - fixed uv query without a shell
            [uv, "tool", "dir", *options],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
            env=subprocess_environment(),
        )
        path = Path(result.stdout.strip())
        if not path.is_absolute() or path.is_symlink():
            msg = "Cannot verify uv's tool directories. Choose owned directories and retry."
            raise HeinzelError(msg)
        path = path.resolve()
        if create:
            path.mkdir(parents=True, exist_ok=True)
        paths.append(path)
    target = ToolTarget(*paths)
    if target.binary == target.prefix or target.prefix in target.binary.parents:
        msg = "The executable directory cannot be inside Heinzel's tool environment."
        raise HeinzelError(msg)
    _identities(target)
    return target


def _identities(target: ToolTarget) -> tuple[tuple[int, int], ...]:
    """Verify owned, stable directories and refuse unresolved executable links.

    Raises:
        HeinzelError: If a destination is replaced, foreign or unresolved.
        DeadCommandError: If a command of the installed tool leads nowhere.
    """
    identities: list[tuple[int, int]] = []
    for path in (target.store, target.binary):
        info = path.lstat()
        if path.is_symlink() or not path.is_dir() or info.st_uid != os.getuid() or path.resolve() != path:
            msg = "Cannot verify ownership of uv's tool directories."
            raise HeinzelError(msg)
        identities.append((info.st_dev, info.st_ino))
    for name in ENTRYPOINTS:
        path = target.binary / name
        if path.is_symlink() and not path.exists():
            command = target.prefix / "bin" / name
            if command.is_file():
                raise _tool_links.DeadCommandError(path, command)
            msg = (
                f"{path} points to {path.readlink()}, which does not exist. Remove the link with "
                f"`rm {shlex.quote(str(path))}`, then install hz again."
            )
            raise HeinzelError(msg)
    return tuple(identities)


def _check_entrypoints(target: ToolTarget, *, existing: bool) -> None:
    """Refuse names belonging to another tool before uv can change an environment.

    Raises:
        HeinzelError: If an existing command is not a link to this managed application.
    """
    for name in ENTRYPOINTS:
        path = target.binary / name
        if not os.path.lexists(path):
            continue
        if not existing or not path.is_symlink() or path.resolve(strict=True) != target.prefix / "bin" / name:
            msg = f"The command {path} belongs to another installation. Move it before installing Heinzel."
            raise HeinzelError(msg)


class _TargetInstallation(Installation):
    """A transient bootstrap SDK must probe the managed tool, including after rollback."""

    def __init__(self, prefix: Path, uv: str) -> None:
        """Bind the managed prefix; kernel transactions capture its current interpreter."""
        super().__init__(Progress(), prefix=prefix, uv=uv)

    def hz(self, *args: str) -> str:
        """Run the selected managed interpreter, never the transient bootstrap interpreter.

        Raises:
            HeinzelError: If the managed application cannot start.
        """
        try:
            result = subprocess.run(  # noqa: S603 - fixed selected interpreter and argument vector
                [str(self.prefix / "bin/python"), "-I", "-m", "heinzel", *args],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
                env=subprocess_environment() | {"HZ_UPDATE_CHECK": "false"},
            )
        except (OSError, subprocess.SubprocessError) as exc:
            msg = "The managed Heinzel application could not start."
            raise HeinzelError(msg) from exc
        return result.stdout


def target_installation(target: ToolTarget, uv: str) -> Installation:
    """Create the selected installation without resolving it from the bootstrap process."""
    return _TargetInstallation(target.prefix, uv)


def verify_fresh_python_policy(environment: Mapping[str, str]) -> None:
    """Refuse a system-only environment setting before a standard-install pending marker is written.

    Raises:
        HeinzelError: If the current Python policy forbids managed Python.
    """
    if (
        environment.get("UV_NO_MANAGED_PYTHON", "").casefold() in {"1", "true", "yes", "on", "t", "y"}
        or environment.get("UV_PYTHON_PREFERENCE", "").casefold() == "only-system"
    ):
        msg = "The standard app needs a uv-managed Python. Remove the system-only Python environment setting and retry."
        raise HeinzelError(msg)


def _offline_python_unavailable() -> NoReturn:
    msg = "Cannot verify installed uv-managed Python or selected wheel requirements; inspect them and retry."
    raise HeinzelError(msg) from None


def _wheel_python_requirement(path: Path, expected: str) -> SpecifierSet:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_WHEEL:
                _offline_python_unavailable()
            digest = hashlib.sha256()
            count = 0
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                count += len(chunk)
                if count > before.st_size or count > MAX_WHEEL:
                    _offline_python_unavailable()
                digest.update(chunk)
            if count != before.st_size or digest.hexdigest() != expected:
                _offline_python_unavailable()
            stream.seek(0)
            with zipfile.ZipFile(stream) as wheel:
                records = [
                    item
                    for item in wheel.infolist()
                    if item.filename.count("/") == 1 and item.filename.endswith(".dist-info/METADATA")
                ]
                if len(records) != 1 or records[0].file_size > MAX_METADATA:
                    _offline_python_unavailable()
                metadata = BytesParser().parsebytes(wheel.read(records[0]))
                values = metadata.get_all("Requires-Python", [])
                if len(values) > 1 or any(len(value) > MAX_HEADER_LENGTH for value in values):
                    _offline_python_unavailable()
                requirement = SpecifierSet(values[0] if values else "")
            after = os.fstat(stream.fileno())
            named = path.stat(follow_symlinks=False)
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ) or (named.st_dev, named.st_ino) != (before.st_dev, before.st_ino):
                _offline_python_unavailable()
            return requirement
    except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile, InvalidSpecifier):
        _offline_python_unavailable()


_MANAGED_KEY = re.compile(
    r"^(?:cpython|pypy|graalpy)-(\d+\.\d+\.\d+)-(macos|linux|windows)-(aarch64|x86_64|x86)-[a-z0-9_]+$"
)


def _managed_root(uv: str, environment: Mapping[str, str]) -> Path:
    selected = dict(environment)
    selected.pop("UV_PYTHON", None)
    selected.pop("VIRTUAL_ENV", None)
    try:
        outcome = run_bounded_process(
            [uv, "python", "dir", "--offline"], input=None, cwd=None, env=selected, timeout=15, limit=MAX_METADATA
        )
        if outcome.returncode != 0 or outcome.truncated:
            _offline_python_unavailable()
        directory = outcome.stdout.strip()
        if not directory or "\n" in directory or len(directory) > MAX_MANAGED_PATH or not Path(directory).is_absolute():
            _offline_python_unavailable()
        return Path(directory).resolve()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        _offline_python_unavailable()


def _managed_entry(entry: os.DirEntry[str], root: Path, system: str, architecture: str) -> tuple[Version | None, bool]:
    if entry.name in {".gitignore", ".lock", ".temp"}:
        return None, False
    if entry.is_symlink():
        try:
            target = Path(entry.path).resolve(strict=True)
        except (OSError, RuntimeError):
            return None, True
        return None, target.parent != root or not target.is_dir() or not _MANAGED_KEY.fullmatch(target.name)
    if not entry.is_dir(follow_symlinks=False):
        return None, False
    match = _MANAGED_KEY.fullmatch(entry.name)
    if match is None:
        return None, True
    version, found_system, found_arch = match.groups()
    # The uv executable may target a different architecture from this process (for example under Rosetta).
    return (
        Version(version) if (found_system, found_arch) == (system, architecture) else None,
        found_system == system and found_arch != architecture,
    )


def _managed_versions(root: Path, environment: Mapping[str, str]) -> tuple[list[Version], bool]:
    system = {"darwin": "macos", "linux": "linux", "win32": "windows"}.get(sys.platform)
    machine = platform.machine().lower()
    machine = {"arm64": "aarch64", "amd64": "x86_64"}.get(machine, machine)
    architecture = environment.get("UV_PYTHON_ARCH", machine)
    if system is None or architecture not in {"aarch64", "x86_64", "x86"}:
        return [], True
    versions: list[Version] = []
    uncertain = False
    try:
        if not root.exists():
            return versions, uncertain
        with os.scandir(root) as entries:
            for count, entry in enumerate(entries, start=1):
                if count > MAX_MANAGED_PYTHONS:
                    _offline_python_unavailable()
                version, unknown = _managed_entry(entry, root, system, architecture)
                uncertain |= unknown
                if version is not None:
                    versions.append(version)
    except (OSError, InvalidVersion):
        _offline_python_unavailable()
    return versions, uncertain


def verify_offline_managed_python(uv: str, wheels: Mapping[Path, str], environment: Mapping[str, str]) -> None:
    """Refuse a definitely unavailable managed Python before quiescence when downloads are disabled.

    No candidate interpreter is executed. Directory names and wheel Requires-Python bounds are necessary
    hints, not proof that uv can use a candidate or resolve transitive dependencies. Unknown layouts defer
    to the existing installer; a later uncertain mutation still follows normal recovery policy.

    Raises:
        HeinzelError: If the managed inventory or selected wheel metadata cannot be verified.
    """
    if environment.get("UV_PYTHON_DOWNLOADS", "").casefold() not in {"never", "manual"}:
        return
    constraints = [_wheel_python_requirement(path, expected) for path, expected in wheels.items()]
    versions, uncertain = _managed_versions(_managed_root(uv, environment), environment)
    if not uncertain and not any(
        all(spec.contains(version, prereleases=True) for spec in constraints) for version in versions
    ):
        msg = (
            "Python downloads are disabled and no compatible uv-managed Python is installed; "
            "install one or enable downloads and retry."
        )
        raise HeinzelError(msg)


def _fresh_selection(command: list[str], target: ToolTarget) -> tuple[list[str], dict[str, str]]:
    if any(item in {"--python", "--no-managed-python"} or item.startswith(("--python=", "-p")) for item in command[3:]):
        msg = "A fresh standard installation requires a uv-managed Python."
        raise HeinzelError(msg)
    environment = subprocess_environment() | target.environment
    verify_fresh_python_policy(environment)
    # uv treats an explicit UV_PYTHON path as authoritative even with --managed-python. The fresh
    # standard app must let uv select a managed interpreter compatible with the verified composition.
    environment.pop("UV_PYTHON", None)
    return [*command[:3], "--managed-python", *command[3:]], environment


def _fresh_failure(target: ToolTarget, uv: str, environment: Mapping[str, str]) -> str:
    problem = "The initial installation did not complete"
    if environment.get("UV_PYTHON_DOWNLOADS", "").casefold() in {"never", "manual"}:
        problem += "; Python downloads are disabled, so ensure a compatible uv-managed Python is installed"
    return inspection_guidance(target, uv, problem)


def _removal_route(target: ToolTarget, uv: str, installation: Installation, platform: str) -> str:
    """The way to drop constraints that works from this state; without one, no removal advice at all.

    `hz system uninstall` needs a verified tool. A killed change leaves it unverified: then only uv can remove the
    program, and only macOS lets the installer accept the daemon unit that stays behind.
    """
    reinstall = (
        f"`{repair_command(tool_version(installation))}`, `hz system plugin restore --confirm`, and "
        "`hz system daemon install` and `hz ui install` for the services you use"
    )
    if installation.startup_state_matches():
        return f"run `hz system uninstall` (removes the program, keeps your data), then {reinstall}."
    if platform != "darwin":
        return "hz has no safe way to drop them in this state yet; keep the installation as it is and report this."
    scope = " ".join(f"{key}={shlex.quote(value)}" for key, value in target.environment.items())
    return (
        f"run `hz ui uninstall`, then `{scope} {shlex.quote(uv)} tool uninstall heinzel` (removes the program, keeps "
        f"your data), then {reinstall}."
    )


def _validate_kept_constraints(  # noqa: PLR0913, PLR0917 - the refused install and the platform it runs on
    target: ToolTarget,
    uv: str,
    installation: Installation,
    requirements: list[str],
    constraints: tuple[str, ...],
    platform: str = sys.platform,
) -> None:
    """Refuse a refresh the receipt's constraints forbid, naming them and what to do (`_removal_route`).

    Raises:
        HeinzelError: If the requirements and constraints conflict.
    """
    try:
        installation.validate_install_constraints(requirements, constraints)
    except HeinzelError as exc:
        if not constraints:
            raise
        msg = (
            f"{exc}\nThe uv receipt keeps these constraints: {', '.join(constraints)}. hz releases only those it "
            f"recorded adding itself. If you did not set them: {_removal_route(target, uv, installation, platform)}"
        )
        raise HeinzelError(msg) from exc


def run_tool(  # noqa: PLR0913, PLR0917 - explicit selected installation and verified artifact inputs
    command: list[str],
    target: ToolTarget,
    expected: Mapping[str, tuple[str, str]],
    wheels: Mapping[str, Path],
    installation: Installation,
    preserved: Sequence[str],
) -> str:
    """Install with explicit authority; a refresh delegates rollback to the kernel.

    Raises:
        HeinzelError: If the destination is unsafe or installation fails.
    """
    if "--force" in command:
        msg = "The standard installer cannot overwrite foreign commands."
        raise HeinzelError(msg)
    identities = _identities(target)
    _verify_wheels(expected, wheels)
    existing = os.path.lexists(target.prefix)
    if target.prefix.is_symlink():
        msg = "The Heinzel tool environment is a symlink; repair it explicitly with uv."
        raise HeinzelError(msg)
    _check_entrypoints(target, existing=existing)
    if existing:
        before, newer = _verify_existing_versions(target, installation, expected)
        kept = keep(
            installation,
            newer,
            {name: version for name, (version, _digest) in expected.items()},
            lambda: _removal_route(target, command[0], installation, sys.platform),
        )
        expected = {name: item for name, item in expected.items() if name not in newer}
        wheels = {name: path for name, path in wheels.items() if name not in newer}
        constraints = tuple(installation.tool_constraints())
        selected_artifacts = [f"{name} @ {path.as_uri()}#sha256={expected[name][1]}" for name, path in wheels.items()]
        _validate_kept_constraints(
            target,
            command[0],
            installation,
            [*selected_artifacts, *kept.requirements.values(), *preserved],
            constraints,
        )
        # The kernel verifies the genuine receipt, target and owned links, and recovers a failed refresh.
        with installation.tool_transaction():
            if installation.startup_fingerprint() != before:
                msg = "The installation changed before refresh; inspect it and retry."
                raise HeinzelError(msg)
            recovery = installation.tool_install_command("heinzel", [])
            python = recovery[recovery.index("--python") + 1]
            with kept.command(command, wheels, {name: item[1] for name, item in expected.items()}) as selected:
                _refresh([*selected, "--python", python], target, installation, kept, command[0])
        try:
            generation = installation.startup_fingerprint()
            generation = _verify_and_normalize(
                target, expected, wheels, installation, preserved, constraints, generation, kept
            )
        except HeinzelError as exc:
            # A successful uv command followed by a provenance mismatch does not prove ownership of the
            # newly observed state. Retain it rather than rolling back a possible concurrent operation.
            raise HeinzelError(
                inspection_guidance(target, command[0], "The app refresh could not be verified")
            ) from exc
        return generation
    if "--reinstall" in command:
        msg = "A fresh installation cannot replace a concurrently installed tool."
        raise HeinzelError(msg)
    if _identities(target) != identities or os.path.lexists(target.prefix):
        msg = "The installation destination changed; retry after other installations finish."
        raise HeinzelError(msg)
    managed_command, environment = _fresh_selection(command, target)
    verify_offline_managed_python(command[0], {path: expected[name][1] for name, path in wheels.items()}, environment)
    try:
        subprocess.run(  # noqa: S603 - verified wheel command, scoped target and no shell
            managed_command, env=environment, stdout=sys.stderr, check=True, timeout=600
        )
        generation = installation.startup_fingerprint()
        generation = _verify_and_normalize(target, expected, wheels, installation, preserved, (), generation)
    except (OSError, subprocess.SubprocessError, HeinzelError) as exc:
        # A newly appearing prefix may belong to a concurrent installer. A valid-looking receipt does not
        # establish operation ownership, so never recursively delete it or remove its executable links.
        msg = _fresh_failure(target, command[0], environment)
        raise HeinzelError(msg) from exc
    return generation


def _refresh(command: list[str], target: ToolTarget, installation: Installation, kept: Kept, uv: str) -> None:
    """Run the refresh of an existing tool; a kept commit uv can't fetch any more names the way on.

    Only the removal route is named, which never needs that commit: `hz system update` can leave a core that follows a
    commit or a branch as it is, and asks uv for a plugin from git at the same lost commit.

    Raises:
        HeinzelError: If uv fails; the tool is as it was.
    """
    try:
        installation.run(command, "The app refresh failed.", "Installing Heinzelmännchen", target.environment)
    except HeinzelError as exc:
        missing = kept.missing_commit(str(exc))
        if missing is None:
            raise
        msg = (
            f"{exc}\n{missing}. If its repository no longer has that commit, install the profile's versions instead: "
            f"{_removal_route(target, uv, installation, sys.platform)}"
        )
        raise HeinzelError(msg) from exc


def _verify_existing_versions(
    target: ToolTarget, installation: Installation, expected: Mapping[str, tuple[str, str]]
) -> tuple[str, dict[str, str]]:
    """Bracket local version observations with the verified original installation generation.

    Returns:
        The generation, and each package whose installed version is newer than the selected one.

    Raises:
        HeinzelError: If the existing generation cannot be inspected.
    """
    installation.verify_tool_destination(target.store, target.binary)
    before = installation.startup_fingerprint()
    current = installation.installed_core_version()
    requirements = installation.requirements()
    if not requirements:
        msg = "The existing tool requirements cannot be verified; inspect the installation before refreshing."
        raise HeinzelError(msg)
    required = {str(canonicalize_name(Requirement(item).name)) for item in requirements} & set(expected)
    versions = _installed_versions(target.prefix, set(expected), required)
    if versions.get("heinzel") != Version(current) or installation.startup_fingerprint() != before:
        msg = "The installation changed during version inspection; inspect it before refreshing."
        raise HeinzelError(msg)
    return before, {name: str(item) for name, item in versions.items() if item > Version(expected[name][0])}


def _installed_versions(prefix: Path, selected: set[str], required: set[str]) -> dict[str, Version]:  # noqa: C901
    """Read bounded selected local versions without claiming source provenance or starting target code.

    Raises:
        HeinzelError: If metadata or startup paths cannot be observed safely.
    """
    result: dict[str, Version] = {}
    sites = list(islice(prefix.glob("lib/python*/site-packages"), MAX_SITE_DIRS + 1))
    if not sites or len(sites) > MAX_SITE_DIRS:
        raise HeinzelError(VERSION_ERROR)
    count = 0
    total = 0
    try:
        for site in sites:
            directory = os.open(site, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        count += 1
                        if count > MAX_SITE_ENTRIES or entry.name.endswith(".pth"):
                            raise HeinzelError(VERSION_ERROR)
                        if not entry.name.endswith(".dist-info"):
                            continue
                        if not entry.is_dir(follow_symlinks=False):
                            raise HeinzelError(VERSION_ERROR)
                        name, version, size = _metadata_version(directory, entry.name)
                        total += size
                        if total > MAX_METADATA_TOTAL:
                            raise HeinzelError(VERSION_ERROR)
                        if name in selected:
                            if name in result:
                                raise HeinzelError(VERSION_ERROR)
                            result[name] = version
            finally:
                os.close(directory)
    except (OSError, ValueError, TypeError) as exc:
        raise HeinzelError(VERSION_ERROR) from exc
    if not required.issubset(result):
        raise HeinzelError(VERSION_ERROR)
    return result


def _metadata_version(directory: int, name: str) -> tuple[str, Version, int]:
    """Read bounded, regular metadata through no-follow descriptors.

    Raises:
        HeinzelError: If metadata is unsafe or malformed.
        OSError: If metadata cannot be opened.
    """
    metadata_dir = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
    try:
        descriptor = os.open("METADATA", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=metadata_dir)
        with os.fdopen(descriptor, "rb") as stream:
            info = os.fstat(stream.fileno())
            content = stream.read(MAX_METADATA + 1)
            after = os.fstat(stream.fileno())
    finally:
        os.close(metadata_dir)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o022
        or len(content) > MAX_METADATA
        or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
    ):
        raise HeinzelError(VERSION_ERROR)
    headers = BytesParser().parsebytes(content, headersonly=True)
    names, versions = headers.get_all("Name", []), headers.get_all("Version", [])
    if (
        headers.defects
        or len(names) != 1
        or len(versions) != 1
        or len(str(names[0])) > MAX_HEADER_LENGTH
        or len(str(versions[0])) > MAX_HEADER_LENGTH
    ):
        raise HeinzelError(VERSION_ERROR)
    return canonicalize_name(str(names[0]), validate=True), Version(str(versions[0])), len(content)


def _verify_and_normalize(  # noqa: PLR0913, PLR0917 - bind all verification inputs to one candidate generation
    target: ToolTarget,
    expected: Mapping[str, tuple[str, str]],
    wheels: Mapping[str, Path],
    installation: Installation,
    preserved: Sequence[str],
    constraints: tuple[str, ...],
    generation: str,
    kept: Kept | None = None,
) -> str:
    """Verify exact selected artifacts and startup paths before any target interpreter call.

    Raises:
        HeinzelError: If the selected generation or runtime cannot be verified.
    """
    requirements = [f"{name} @ {path.as_uri()}#sha256={expected[name][1]}" for name, path in wheels.items()]
    kept = kept or Kept()
    core = kept.versions["heinzel"] if "heinzel" in kept.versions else expected["heinzel"][0]
    _verify_wheels(expected, wheels)
    installation.verify_installed_requirements(
        [*requirements, *kept.requirements.values(), *preserved], expected_version=core, constraints=constraints
    )
    if expected:
        verify_artifacts(target, expected)
    kept.verify(target.prefix)
    if installation.startup_fingerprint() != generation:
        msg = "The app changed during artifact verification; inspect the selected tool."
        raise HeinzelError(msg)
    if wheels:
        generation = installation.remove_tool_overrides(expected=generation, overrides=wheels)
    generation = kept.restore(installation, generation)
    version = installation.hz("--version")
    if not version.splitlines() or version.splitlines()[0].strip() != f"hz {core}":
        msg = "The selected app reported an unexpected version; inspect the selected tool."
        raise HeinzelError(msg)
    if installation.startup_fingerprint() != generation:
        msg = "The app changed during its runtime check; inspect the selected tool."
        raise HeinzelError(msg)
    return generation


def _verify_wheels(expected: Mapping[str, tuple[str, str]], wheels: Mapping[str, Path]) -> None:
    """Recheck the independently approved wheel bytes without following a replacement symlink.

    Raises:
        HeinzelError: If an artifact changed or is unsafe.
    """
    msg = "The approved app artifacts changed or are unsafe; inspect them before retrying."
    if set(expected) != set(wheels):
        raise HeinzelError(msg)
    for name, path in wheels.items():
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                before = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_size > MAX_WHEEL
                    or before.st_uid != os.getuid()
                    or before.st_mode & 0o022
                ):
                    raise HeinzelError(msg)
                hasher = hashlib.sha256()
                remaining = MAX_WHEEL + 1
                while remaining:
                    chunk = stream.read(min(remaining, 65536))
                    if not chunk:
                        break
                    hasher.update(chunk)
                    remaining -= len(chunk)
                if not remaining:
                    raise HeinzelError(msg)
                digest = hasher.hexdigest()
                after = os.fstat(stream.fileno())
            if digest != expected[name][1] or (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise HeinzelError(msg)
        except OSError as exc:
            raise HeinzelError(msg) from exc


def inspection_guidance(target: ToolTarget, uv: str, reason: str) -> str:
    """Make retained partial state explicit without pointing a recovery command at an ambient tool."""
    scope = " ".join(f"{key}={shlex.quote(value)}" for key, value in target.environment.items())
    program = shlex.quote(uv)
    return (
        f"{reason}; partial state was kept for inspection. "
        f"Inspect the selected store {target.store} and executable directory {target.binary}. "
        f"List that store with `{scope} {program} tool list`. "
        "Only after confirming it is your incomplete installation, "
        f"remove it with `{scope} {program} tool uninstall heinzel`, then retry."
    )


def verify_artifacts(target: ToolTarget, expected: Mapping[str, tuple[str, str]]) -> None:
    """Read installed metadata without executing the target; require the approved wheel versions and hashes.

    Raises:
        HeinzelError: If the installed distributions do not identify the verified composition.
    """
    locations = [str(path) for path in target.prefix.glob("lib/python*/site-packages")]
    if (
        not expected
        or not locations
        or any(not Path(path).resolve().is_relative_to(target.prefix) for path in locations)
    ):
        msg = "The selected app has no verifiable private package directory."
        raise HeinzelError(msg)
    actual: dict[str, list[tuple[str, str | None]]] = {}
    try:
        for distribution in distributions(path=locations):
            name = distribution.metadata["Name"].lower().replace("_", "-")
            if name not in expected:
                continue
            direct = cast("dict[str, Any]", json.loads(distribution.read_text("direct_url.json") or "{}"))
            archive = direct.get("archive_info", {})
            digest = archive.get("hashes", {}).get("sha256") or archive.get("hash", "").removeprefix("sha256=")
            source = urlsplit(str(direct.get("url", "")))
            hashes = parse_qs(source.fragment).get("sha256", [])
            # uv retains an explicitly verified local wheel hash in its source URL, with empty archive_info.
            if not digest and len(hashes) == 1:
                digest = hashes[0]
            if source.scheme not in {"file", "https"} or "vcs_info" in direct or "dir_info" in direct:
                digest = None
            actual.setdefault(name, []).append((distribution.version, digest))
        matches = all(
            len(actual.get(name, [])) == 1
            and Version(actual[name][0][0]) == Version(version)
            and actual[name][0][1] == digest
            for name, (version, digest) in expected.items()
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        msg = "The installed app's artifact identity could not be verified; no successful app receipt was written."
        raise HeinzelError(msg) from exc
    if not matches:
        msg = (
            "The installed app does not match the approved artifact versions and hashes; inspect the selected uv store."
        )
        raise HeinzelError(msg)
