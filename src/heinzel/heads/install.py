"""Install a verified standard app composition while keeping the core wheel plugin-free (ADR 0094)."""

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from http import HTTPStatus
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, cast, override
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, url2pathname, urlopen

from packaging.requirements import Requirement
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from heinzel import HeinzelError, Progress, Settings
from heinzel.heads._install_channel import (
    accepted_candidates,
    installer_settings,
    refuse_older,
    release_source,
)
from heinzel.heads._prerequisites import prepare as prepare_tools
from heinzel.heads._tool_install import (
    resolve_target,
    run_tool,
    target_installation,
    verify_fresh_python_policy,
    verify_offline_managed_python,
)
from heinzel.kernel import DaemonInstallationLifecycle, Installation, boot, subprocess_environment
from heinzel.kernel.install._uv_locate import find_uv
from heinzel.services.install._reinstall_advice import PROFILE_ROOT, kept_version

PROFILE_LATEST = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/latest"
PROFILE_TAG = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/tag/app-v"
MAX_PROFILE = 1024 * 1024
MAX_WHEEL = 128 * 1024 * 1024
TIMEOUT = 60
PROFILE_FORMAT = 2
"""Standard apps with this lifecycle can maintain startup continuity across package changes."""


class ReleaseUnavailableError(HeinzelError):
    """The release server could not be reached to check for a newer standard app."""


class Artifact(BaseModel):
    """One immutable built distribution; composition never selects executable build instructions."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(pattern=r"^heinzel(?:-[a-z0-9]+(?:-[a-z0-9]+)*)?$")
    version: str = Field(max_length=80)
    filename: str = Field(pattern=r"^[A-Za-z0-9_.+-]+\.whl$", max_length=240)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    url: str = Field(max_length=4096)


class AppProfile(BaseModel):
    """An installer-approved composition, independent of plugin repository discovery."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    format: int = Field(strict=True, ge=1, le=PROFILE_FORMAT)
    core_version: str
    sdk: int = Field(ge=1, le=1)
    artifacts: list[Artifact] = Field(min_length=1, max_length=64)


def _app_release_version(source: str) -> Version:
    parsed = urlsplit(source)
    raw = source.removeprefix(PROFILE_TAG)
    if not source.startswith(PROFILE_TAG) or parsed.query or parsed.fragment:
        msg = "App profile discovery returned an unexpected release authority; retry after the publisher fixes it."
        raise HeinzelError(msg)
    try:
        version = Version(raw)
    except InvalidVersion:
        version = None
    if version is None or str(version) != raw or version.is_prerelease or version.is_devrelease:
        msg = "App profile discovery did not identify a canonical stable standard app release."
        raise HeinzelError(msg)
    return version


def _app_asset_authority(source: str) -> bool:
    parsed = urlsplit(source)
    return (
        parsed.scheme == "https"
        and parsed.netloc in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
        and parsed.path.startswith("/github-production-release-asset/")
        and not parsed.fragment
    )


class _AppRedirects(HTTPRedirectHandler):
    """Validate release and artifact redirects before sending another request; never forward headers."""

    @override
    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> Request:
        del fp, code, msg, headers  # Redirects carry no response-derived headers into another request.
        if req.get_method() == "HEAD":
            _app_release_version(newurl)
        elif not _app_asset_authority(newurl):
            reason = "App artifact verification refused an unexpected download authority."
            raise HeinzelError(reason)
        return Request(newurl, method=req.get_method())  # noqa: S310 - canonical HTTPS authority checked above


def _read(source: str, limit: int) -> bytes:
    parsed = urlsplit(source)
    if parsed.scheme:
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.fragment:
            msg = "App artifacts require HTTPS without credentials or fragments"
            raise ValueError(msg)
        official = source.startswith(PROFILE_ROOT + "/")
        reader = build_opener(_AppRedirects()).open if official else urlopen  # noqa: S310 - checked HTTPS
        with reader(source, timeout=TIMEOUT) as response:
            if urlsplit(cast("str", response.url)).scheme != "https":
                msg = "App artifact redirected away from HTTPS"
                raise ValueError(msg)
            if official and response.url != source and not _app_asset_authority(cast("str", response.url)):
                msg = "App artifact verification refused an unexpected download authority."
                raise HeinzelError(msg)
            content = cast("bytes", response.read(limit + 1))
    else:
        with Path(source).open("rb") as handle:
            content = handle.read(limit + 1)
    if len(content) > limit:
        msg = "App artifact exceeds its size limit"
        raise ValueError(msg)
    return content


def read_profile(source: str) -> AppProfile:
    """Read a bounded composition and verify every wheel identity before installing anything.

    Raises:
        ValueError: If the profile has duplicate identities or mismatched wheel metadata.
        OSError: If the profile cannot be read.
    """
    profile = AppProfile.model_validate_json(_read(source, MAX_PROFILE))
    names: set[str] = set()
    for artifact in profile.artifacts:
        name, version, _, _ = parse_wheel_filename(artifact.filename)
        if name != canonicalize_name(artifact.name) or str(version) != artifact.version or name in names:
            msg = "App profile has a duplicate or mismatched wheel identity"
            raise ValueError(msg)
        if urlsplit(source).scheme and urlsplit(artifact.url).scheme != "https":
            msg = "A remote app profile cannot select a local file"
            raise ValueError(msg)
        names.add(name)
    core = [artifact for artifact in profile.artifacts if artifact.name == "heinzel"]
    if len(core) != 1 or core[0].version != profile.core_version:
        msg = "App profile must contain exactly its declared core version"
        raise ValueError(msg)
    return profile


def _http_problem(phase: str, error: HTTPError) -> str:
    status = error.code
    limited = error.headers.get("X-RateLimit-Remaining") == "0" if error.headers else False
    error.close()
    detail = " The public request limit was reached." if limited else ""
    return (
        f"{phase} failed (HTTP {status}).{detail} "
        "Check your connection and retry the same install command; no installation was started."
    )


@contextmanager
def _discovery() -> Generator[None]:
    """Say in plain words what stopped the discovery of a published app, without echoing any URL.

    Raises:
        HeinzelError: If the release server refuses or the profile is not valid.
        ReleaseUnavailableError: If the release server could not be reached.
    """
    try:
        yield
    except HTTPError as error:
        msg = _http_problem("App profile discovery", error)
        raise HeinzelError(msg) from None
    except OSError:
        msg = "App profile discovery could not reach the release server. Check your connection and retry."
        raise ReleaseUnavailableError(msg) from None
    except ValueError:
        msg = (
            "App profile verification failed: its schema or package identities are invalid; "
            "no installation was started."
        )
        raise HeinzelError(msg) from None


def _release_profile(version: str) -> AppProfile:
    """Read the profile of the standard app release `version` and bind it and every package to that release.

    Raises:
        HeinzelError: If it names another version, an old format or a package outside the release.
    """
    profile = read_profile(f"{PROFILE_ROOT}/app-v{version}/standard.json")
    if profile.core_version != version:
        msg = "App profile verification failed: its Core version does not match its immutable app release."
        raise HeinzelError(msg)
    if profile.format != PROFILE_FORMAT:
        msg = "No compatible standard app release is designated yet; retry after the publisher updates it."
        raise HeinzelError(msg)
    for artifact in profile.artifacts:
        if artifact.url != f"{PROFILE_ROOT}/app-v{version}/{artifact.filename}":
            msg = "App profile verification refused a package outside its immutable standard app release."
            raise HeinzelError(msg)
    return profile


def latest_profile() -> AppProfile:
    """Resolve the governed latest stable app without GitHub's anonymous REST API quota.

    Raises:
        HeinzelError: If discovery, release authority or the immutable profile cannot be verified.
        ReleaseUnavailableError: If the release server could not be reached.
    """
    with _discovery():
        with build_opener(_AppRedirects()).open(Request(PROFILE_LATEST, method="HEAD"), timeout=TIMEOUT) as response:
            version = _app_release_version(response.url)
        return _release_profile(str(version))


def _candidate_profile(version: str) -> AppProfile | None:
    """The app profile of release candidate `version`, or None when none is published.

    Raises:
        HTTPError: If the release server answers with any error but not found.
    """
    try:
        return _release_profile(version)
    except HTTPError as error:
        if error.code != HTTPStatus.NOT_FOUND:
            raise
        error.close()
        return None


def channel_profile(settings: Settings) -> AppProfile:
    """The newest standard app on the kept update channel: the latest stable, or on Beta and Dev an accepted candidate.

    `main` has no published app, so it takes Dev's. Beta and Dev take the latest stable once that is newer than every
    accepted candidate.

    Raises:
        HeinzelError: If the channel's newest app cannot be found or verified; it never becomes stable then.
    """
    if settings.update_channel == "stable":
        return latest_profile()
    for candidate in accepted_candidates(release_source(settings), settings.update_channel):
        with _discovery():
            profile = _candidate_profile(candidate.version)
        if profile is None:
            continue  # accepted, but its app is not published: the next older candidate
        if next(item.sha256 for item in profile.artifacts if item.name == "heinzel") != candidate.sha256:
            msg = "App profile verification failed: its Core is not the wheel that passed the acceptance tests."
            raise HeinzelError(msg)
        return profile
    return latest_profile()


def _doubtful(
    standard: set[str], excluded: set[str], cut: list[str], installed: Callable[[], set[str]], *, unreadable: bool
) -> set[str]:
    """The standard plugins to leave out because a damaged line may have removed them.

    What is installed now decides: one that is not installed stays out, also when hz stands there alone because every
    plugin was removed. On a machine with no installation, `installed` names nothing, not even hz: then only a plugin
    named in a damaged line stays out (a history that can't be read at all names none).
    """
    here = installed()
    if here:
        return {name for name in standard - excluded - {"heinzel"} if name not in here}
    if unreadable:
        return set()
    return {name for name in standard - excluded - {"heinzel"} if any(name in line for line in cut)}


def _apply(event: dict[str, object], excluded: set[str]) -> None:
    """One event of the history: a removal excludes the plugin, an add clears it."""
    distribution = event.get("distribution")
    name = canonicalize_name(distribution) if isinstance(distribution, str) else ""
    if name and event.get("action") == "remove":
        excluded.add(name)
    elif name and event.get("action") in {"add", "develop"}:
        excluded.discard(name)


def excluded_plugins(
    history: Path, standard: set[str] | None = None, installed: Callable[[], set[str]] = set
) -> set[str]:
    """Explicit removals win over default inclusion; a subsequent explicit add clears that exclusion.

    Only a missing history means no removals. A line that does not parse, or a history that can't be read, never
    stops the installer: what is installed now decides, a standard plugin that is not installed stays out, and one
    line per plugin names `hz system plugin add NAME`.
    """
    excluded: set[str] = set()
    cut: list[str] = []
    unreadable = False
    try:
        text = history.read_text(encoding="utf-8", errors="replace")  # a line may be cut inside a letter
    except FileNotFoundError:
        return excluded
    except OSError:
        text, unreadable = "", True
    for line in text.split("\n"):  # a folder may hold other line breaks in its name
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            cut.append(line)
            continue
        if not isinstance(event, dict):
            continue  # valid JSON that is no event
        _apply(cast("dict[str, object]", event), excluded)
    if cut or unreadable:
        doubtful = _doubtful(standard or set(), excluded, cut, installed, unreadable=unreadable)
        excluded |= doubtful
        for name in sorted(doubtful):
            sys.stderr.write(
                f"{name} was left out: the plugin history is damaged. Add it: hz system plugin add {name}\n"
            )
    return excluded


def prepare(profile: AppProfile, directory: Path, exclusions: set[str]) -> list[Path]:
    """Fetch and verify every selected wheel before starting the single installation command.

    Raises:
        HeinzelError: If a package cannot be downloaded or fails its digest.
        OSError: If an artifact cannot be read or saved.
    """
    paths: list[Path] = []
    for artifact in sorted(profile.artifacts, key=lambda item: item.name != "heinzel"):
        if artifact.name in exclusions and artifact.name != "heinzel":
            continue
        try:
            content = _read(artifact.url, MAX_WHEEL)
        except HTTPError as error:
            msg = _http_problem("App package download", error)
            raise HeinzelError(msg) from None
        except OSError:
            msg = "App package download failed. Check your connection and access to the selected release, then retry."
            raise HeinzelError(msg) from None
        if hashlib.sha256(content).hexdigest() != artifact.sha256:
            msg = (
                f"App package verification failed for {artifact.name}: its hash does not match; nothing was installed."
            )
            raise HeinzelError(msg)
        target = _publish_artifact(directory, artifact, content)
        paths.append(target)
    return paths


def _artifact_directory(path: Path) -> int:
    """Open or create a private directory without following an untrusted path component.

    Raises:
        OSError: If an ancestor is unsafe or cannot be opened.
    """
    absolute = path.absolute()
    fd = os.open(absolute.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in absolute.parts[1:]:
            try:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(part, 0o700, dir_fd=fd)
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            _check_artifact_directory(child)
            os.close(fd)
            fd = child
    except BaseException:
        os.close(fd)
        raise
    else:
        return fd


def _check_artifact_directory(fd: int) -> None:
    """Reject a directory writable by another user, and close the descriptor on rejection.

    Raises:
        OSError: If the directory is unsafe.
    """
    info = os.fstat(fd)
    sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
    if info.st_uid not in {0, os.getuid()} or (info.st_mode & 0o022 and not sticky_root):
        os.close(fd)
        msg = "The application artifact directory has unsafe ownership or permissions."
        raise OSError(msg)


def _publish_artifact(directory: Path, artifact: Artifact, content: bytes) -> Path:
    """Publish one verified wheel exclusively; never replace an existing filesystem entry.

    Raises:
        OSError: If the destination is unsafe or the wheel cannot be saved.
    """
    folder = directory / artifact.sha256
    parent = _artifact_directory(folder)
    try:
        try:
            fd = os.open(artifact.filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        except FileExistsError:
            fd = os.open(artifact.filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                existing = stream.read(MAX_WHEEL + 1)
                after = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o022
                or len(existing) > MAX_WHEEL
                or hashlib.sha256(existing).hexdigest() != artifact.sha256
                or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            ):
                msg = "The existing app artifact is unsafe or does not match; inspect it before retrying."
                raise OSError(msg) from None
        else:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(parent)
    finally:
        os.close(parent)
    return folder / artifact.filename


def uv_executable() -> str:
    """Find the uv executable used by both the installer and launcher.

    Raises:
        ValueError: If uv is not on PATH or in uv's standard install directories.
    """
    executable = find_uv()
    if executable is None:
        msg = "Install uv before installing the standard app"
        raise ValueError(msg)
    return executable


def existing_requirements(prefix: Path | None = None) -> list[str]:
    """Preserve independently added plugins when refreshing the standard app composition."""
    return _tool_requirements(prefix)[1:]


def installed_names() -> set[str]:
    """What the standard tool holds now, hz itself included; nothing only where hz is not installed."""
    return {canonicalize_name(Requirement(requirement).name) for requirement in _tool_requirements(None)}


def _tool_requirements(prefix: Path | None) -> list[str]:
    """The requirements of the uv tool, hz itself first; none where it is not installed."""
    if prefix is None:
        result = subprocess.run(  # noqa: S603 - fixed uv tool query, no shell
            [uv_executable(), "tool", "dir"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
            env=subprocess_environment(),
        )
        if result.returncode:
            return []
        prefix = Path(result.stdout.strip()) / "heinzel"
    return Installation(Progress(), prefix=prefix).requirements() or []


ARTIFACTS = "app-artifacts"
"""The folder of the data directory that keeps the verified wheels of the standard app."""


def installer_wheel(requirement: Requirement) -> bool:
    """Whether `requirement` is only a verified wheel an earlier standard installer laid down, not a person's choice.

    Earlier installers left a bundled plugin pinned to its wheel in `app-artifacts`; such a pin records what was
    installed, so a newer standard app replaces it with an ordinary index requirement (never with a lower version).
    """
    if requirement.specifier or requirement.extras or requirement.marker or not requirement.url:
        return False
    parts = urlsplit(requirement.url)
    path = Path(url2pathname(parts.path))
    if parts.scheme != "file" or parts.netloc not in {"", "localhost"} or path.parent.name != ARTIFACTS:
        return False
    try:
        name = parse_wheel_filename(path.name)[0]
    except InvalidWheelFilename:
        return False
    return name == canonicalize_name(requirement.name)


def retained_plugin_conflicts(profile: AppProfile, installation: Installation, requirements: list[str]) -> list[str]:
    """Identify selected plugins whose explicit requirement or newer installed version would be replaced."""
    versions = {
        artifact.name: Version(artifact.version) for artifact in profile.artifacts if artifact.name != "heinzel"
    }
    pinned = {
        name
        for requirement in map(Requirement, requirements)
        if (name := canonicalize_name(requirement.name)) in versions
        and (requirement.url or requirement.specifier or requirement.extras or requirement.marker)
        and not installer_wheel(requirement)
    }
    if not versions:
        return []
    newer = {
        name
        for name, installed in installation.installed_versions(list(versions)).items()
        if Version(installed) > versions[name]
    }
    return sorted(pinned | newer)


def report_retained_plugins(version: str, names: list[str]) -> None:
    """Explain why a floating upgrade leaves a retained plugin selection in place."""
    sys.stderr.write(
        f"Heinzel {version} is available. The update was deferred to keep newer or explicitly selected plugins "
        f"({', '.join(names)}). Opening the verified installed app.\n"
    )


def _managed_install(  # noqa: PLR0913 - the downgrade guard is explicit for retained-app upgrades
    profile: AppProfile,
    selected: list[Artifact],
    paths: list[Path],
    settings: Settings,
    exclusions: set[str],
    *,
    only_if_newer: bool = False,
) -> int:
    """Keep the selected installation and quiescence fence through its verified checkpoint.

    Raises:
        HeinzelError: If the manager, selected artifacts or installation cannot be verified.
    """
    uv = uv_executable()
    target = resolve_target(uv)
    if not os.path.lexists(target.prefix):
        environment = subprocess_environment()
        verify_fresh_python_policy(environment)
        expected_hashes = {artifact.filename: artifact.sha256 for artifact in selected}
        verify_offline_managed_python(uv, {path: expected_hashes[path.name] for path in paths}, environment)
    installation = target_installation(target, uv)
    kernel = boot(settings.model_copy(update={"plugins_enabled": False}))
    kernel.bind(Installation, installation)
    if not kernel.provides(DaemonInstallationLifecycle):
        msg = "The daemon lifecycle boundary is unavailable; the application was not installed."
        raise HeinzelError(msg)
    lifecycle = kernel.resolve(DaemonInstallationLifecycle)
    artifacts = settings.data_dir / ARTIFACTS
    leftover = {"overrides": str(artifacts)}  # a stopped standard install's own; uv replaces them with this one's
    with lifecycle.quiescent(target.binary) as abandoned, installation.releasing(leftover | dict(abandoned or {})):
        if only_if_newer:
            if not installation.startup_state_matches():
                msg = "The retained app changed before updating. Inspect the installation and retry."
                raise HeinzelError(msg)
            if Version(installation.installed_core_version()) >= Version(profile.core_version):
                return 0
        requirements = existing_requirements(target.prefix)
        if only_if_newer and (conflicts := retained_plugin_conflicts(profile, installation, requirements)):
            report_retained_plugins(profile.core_version, conflicts)
            return 0
        by_name = {artifact.filename: artifact for artifact in selected}
        wheels = {by_name[path.name].name: path for path in paths}
        selected_names = {item.name for item in profile.artifacts}
        preserved = [
            requirement
            for requirement in requirements
            if canonicalize_name(Requirement(requirement).name) not in selected_names | exclusions
        ]
        expected = {item.name: (item.version, item.sha256) for item in selected}
        with _verified_overrides(artifacts, wheels, expected) as overrides:
            command = [uv, "tool", "install", "heinzel", "--override", str(overrides)]
            for requirement in preserved:
                command += ["--with", requirement]
            for name in wheels:
                if name != "heinzel":
                    command += ["--with", name]
            generation = run_tool(command, target, expected, wheels, installation, preserved)
        _write_standard_receipt(settings.data_dir, profile.model_copy(update={"artifacts": selected}))
        installation.record_startup_state(expected=generation)
    return 0


@contextmanager
def _verified_overrides(
    directory: Path, wheels: Mapping[str, Path], expected: Mapping[str, tuple[str, str]]
) -> Generator[Path]:
    """Create and remove only this operation's private uv override file.

    Yields:
        The exclusive file containing independently selected wheel identities.

    Raises:
        HeinzelError: If the file was replaced before cleanup.
        OSError: If the private file cannot be written or removed.
    """
    fd, name = tempfile.mkstemp(prefix=".verified-overrides-", dir=directory)
    path = Path(name)
    info = os.fstat(fd)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(
                "".join(f"{name} @ {wheel.as_uri()}#sha256={expected[name][1]}\n" for name, wheel in wheels.items())
            )
            stream.flush()
            os.fsync(stream.fileno())
        yield path
    finally:
        current = path.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            msg = "The temporary verified override file changed; inspect the installation."
            raise HeinzelError(msg)
        path.unlink()


def _write_standard_receipt(directory: Path, profile: AppProfile) -> None:
    """Durably publish the selected profile without following an existing receipt symlink.

    Raises:
        OSError: If the receipt cannot be published and synchronized.
    """
    fd, name = tempfile.mkstemp(prefix=".standard-app-", dir=directory)
    partial = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(profile.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        Path(partial).replace(directory / "standard-app.json")
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        partial.unlink(missing_ok=True)


def _refuse_older_than_kept(profile: AppProfile, settings: Settings, *, tool: bool) -> None:
    """Refuse an app older than the kept data, before anything changes; a newer installed app stays and counts.

    Without `tool` the app goes into a chosen Python, where the uv tool does not run.

    Raises:
        HeinzelError: If a newer Heinzel wrote the kept data than the one that would run after this install.
    """
    selected = Version(profile.core_version)
    kept = kept_version(settings)
    if kept is None or kept <= selected:
        return
    uv = find_uv() if tool else None
    try:
        prefix = None if uv is None else resolve_target(uv, create=False).prefix
    except (HeinzelError, OSError, subprocess.SubprocessError):
        prefix = None  # uv's folders are gone or unusable, so no installed app can stay in place
    if prefix is not None and os.path.lexists(prefix):
        try:
            installed = Installation(Progress(), prefix=prefix, uv=uv).installed_core_version()
            selected = max(selected, Version(installed))
        except (HeinzelError, OSError, ValueError):
            return  # a tool that cannot be inspected: the installation refuses or repairs it, with its own way out
    refuse_older(selected, kept, lambda: release_source(settings))


def _selected_profile(source: str | None, settings: Settings) -> AppProfile:
    """Resolve an explicit composition, or the channel's newest, that supports this installer's managed lifecycle.

    Raises:
        HeinzelError: If an explicit profile uses the legacy lifecycle.
        ValueError: If the profile is invalid or no compatible release exists.
        OSError: If release metadata cannot be read.
    """
    profile = read_profile(source) if source else channel_profile(settings)
    if profile.format != PROFILE_FORMAT:
        msg = "This app profile uses the legacy installation lifecycle. Choose a current compatible standard app."
        raise HeinzelError(msg)
    return profile


def main(argv: list[str] | None = None, *, newer_profile: AppProfile | None = None) -> int:
    """One standard installation command; a minimal core install remains an ordinary uv/pip install."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=os.environ.get("HZ_APP_PROFILE"), help="Use an explicit app profile")
    parser.add_argument("--python", help="Install into this existing Python environment instead of a uv tool")
    parser.add_argument("--dry-run", action="store_true", help="Show the selected immutable composition")
    parser.add_argument(
        "--no-tools",
        action="store_true",
        help="Only check Git and the GitHub CLI; never install them with Homebrew",
    )
    parser.add_argument("--history", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        settings = installer_settings()
        profile = newer_profile if newer_profile is not None else _selected_profile(args.profile, settings)
        if newer_profile is None and not args.profile:  # a named profile is the person's own choice
            _refuse_older_than_kept(profile, settings, tool=not args.python)
        # History is data only. Disabled modules remain disabled in the untouched configuration file.
        history = args.history or settings.data_dir / "plugins.jsonl"
        exclusions = excluded_plugins(
            history,
            {item.name for item in profile.artifacts},
            installed_names,
        )
        selected = [item for item in profile.artifacts if item.name == "heinzel" or item.name not in exclusions]
        (sys.stdout if args.dry_run else sys.stderr).write(
            f"Heinzelmännchen {profile.core_version}: "
            + ", ".join(f"{item.name} {item.version}" for item in selected)
            + "\n"
        )
        # Installing into an explicitly chosen Python is tooling, not a person's machine: look, never install.
        pending = prepare_tools(
            settings, install=not (args.dry_run or args.no_tools or args.python), write=sys.stderr.write
        )
        if args.dry_run:
            return 0
        # Keep verified wheels as durable data; uv receipts retain index pins for ordinary updates.
        core, *plugins = prepare(profile, settings.data_dir / ARTIFACTS, exclusions)
        if args.python:
            command = [
                uv_executable(),
                "pip",
                "install",
                f"--python={args.python}",  # a single token: the value can't become an option of its own
                "--",
                str(core),
                *(str(path) for path in plugins),
            ]
            status = subprocess.run(  # noqa: S603 - verified wheel paths and an explicitly selected Python
                command, check=False, timeout=600, stdout=sys.stderr, env=subprocess_environment()
            ).returncode
        elif newer_profile is not None:
            status = _managed_install(profile, selected, [core, *plugins], settings, exclusions, only_if_newer=True)
        else:
            status = _managed_install(profile, selected, [core, *plugins], settings, exclusions)
    except HeinzelError as error:
        sys.stderr.write(f"Installation did not complete: {error}\n")
        return 1
    except (OSError, ValueError, TypeError, ValidationError, subprocess.SubprocessError):
        sys.stderr.write(
            "The app profile or one of its artifacts could not be verified; installation did not complete.\n"
        )
        return 1
    else:
        if pending and not status:
            sys.stderr.write(
                "Heinzelmännchen is installed. Still missing:\n"
                + "".join(line + "\n" for line in pending)
                + "`hz system prerequisite check` confirms them once they are installed.\n"
            )
        return status


if __name__ == "__main__":
    sys.exit(main())
