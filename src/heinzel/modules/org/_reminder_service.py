"""Opt-in user service definitions for calendar reminders (ADR 0126), and their migration away (ADR 0169).

With the resident background service the reminders are its task `org:calendar-reminders`; this unit then is only
classified, retired when unchanged, and reported when it was changed outside Heinzel.
"""

import hashlib
import json
import os
import plistlib
import shlex
import stat
import subprocess
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from xml.parsers.expat import ExpatError

from heinzel import Check, Config, HeinzelError, Settings, Status
from heinzel.kernel import (
    HostServiceManager,
    Installation,
    MaintenanceLocks,
    Progress,
    boot,
    host_maintenance_lock,
    installation_mutation_pending,
    user_config_dir,
)
from heinzel.services.core._own_keychain import KEYCHAIN_NAME, own_keychain

LABEL = "io.github.helmut-hoffer-von-ankershoffen.heinzel.calendar-reminders"
LAUNCHCTL_NO_SERVICE = 113
ARGS = ("org", "calendar-reminder-worker")


def profile_environment() -> dict[str, str]:
    """Bind only configuration and storage locations, never credentials or cached consent."""
    config = Config.load(Path.home())
    settings = config.settings(Settings, "hz")
    environment = {"HZ_CONFIG_HOME": str(user_config_dir().expanduser().resolve()), "HZ_CONFIG": ""}
    if explicit := os.environ.get("HZ_CONFIG"):
        environment["HZ_CONFIG"] = str(Path(explicit).expanduser().resolve())
    for field in ("state_dir", "data_dir", "cache_dir", "log_dir"):
        environment[f"HZ_{field.upper()}"] = str(getattr(settings, field).expanduser().resolve())
    return environment


@dataclass(frozen=True)
class Profile:
    """One immutable selection used for every step of a supervisor action."""

    environment: dict[str, str]

    @classmethod
    def selected(cls) -> "Profile":
        """Capture resolved user configuration and storage locations once."""
        return cls(profile_environment())

    @property
    def identity(self) -> str:
        """The stable identity of these locations, independent of editable policy."""
        return hashlib.sha256(json.dumps(self.environment, sort_keys=True).encode()).hexdigest()[:24]

    @property
    def label(self) -> str:
        """This profile's launchd label."""
        return f"{LABEL}.{self.identity}"

    @property
    def unit(self) -> str:
        """This profile's systemd unit."""
        return f"hz-calendar-reminders-{self.identity}.service"


def verify_binding() -> None:
    """Refuse a worker launched without the exact supervisor profile binding.

    Raises:
        HeinzelError: If the selected locations differ from the installed worker's binding.
    """
    if os.environ.get("HZ_REMINDER_PROFILE") != Profile.selected().identity:
        msg = "The calendar worker is not bound to this profile. Use Calendar reminder setup."
        raise HeinzelError(msg)


def definition(platform: str, executable: Path, profile: Profile | None = None) -> str:
    """Render a user-owned service that restarts the bounded worker at login and after exit.

    Raises:
        HeinzelError: If this platform has no supported supervisor.
    """
    profile = profile or Profile.selected()
    environment = profile.environment | {"HZ_REMINDER_PROFILE": profile.identity}
    if platform == "darwin":
        return plistlib.dumps(
            {
                "Label": profile.label,
                "ProgramArguments": [str(executable), *ARGS],
                "RunAtLoad": True,
                "KeepAlive": True,
                "ThrottleInterval": 5,
                "ProcessType": "Background",
                "Nice": 10,
                "StandardOutPath": "/dev/null",
                "StandardErrorPath": "/dev/null",
                "WorkingDirectory": str(Path.home()),
                "EnvironmentVariables": environment
                | {"PATH": f"{executable.parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"},
            },
            sort_keys=True,
        ).decode()
    if platform == "linux":
        environment_lines = "".join(
            f"Environment={json.dumps(key + '=' + value).replace('%', '%%')}\n"
            for key, value in sorted(environment.items())
        )
        command = shlex.join([str(executable), *ARGS]).replace("%", "%%").replace("$", "$$")
        return (
            "[Unit]\nDescription=Heinzel calendar reminders\n\n[Service]\nType=simple\n"
            f"WorkingDirectory={json.dumps(str(Path.home())).replace('%', '%%')}\n"
            f"{environment_lines}ExecStart={command}\nRestart=always\nRestartSec=1\nNice=10\n"
            "StandardOutput=null\nStandardError=journal\n\n[Install]\nWantedBy=default.target\n"
        )
    msg = f"Calendar reminders do not support {platform}."
    raise HeinzelError(msg)


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    kernel = boot(builtin_only=True, cwd=Path.home(), maintenance=True)
    return kernel.resolve_builtin_service(HostServiceManager, "system.daemon").command(command)


def _installation() -> Installation:
    return Installation(Progress())


def _shim() -> Path:
    installation = _installation()
    _, binary = installation.tool_destination()
    if not installation.startup_state_matches():
        msg = "Calendar reminders require the verified standard Heinzel installation."
        raise HeinzelError(msg)
    return binary / "hz"


@contextmanager
def lifecycle(profile: Profile) -> Generator[None]:
    """Fence setup and every worker cycle with SDK-wide and exact-profile maintenance authority.

    Raises:
        HeinzelError: If installation identity, a pending mutation or a concurrent writer prevents admission.
    """
    installation = _installation()
    paths = [
        host_maintenance_lock(installation.prefix),
        Path(profile.environment["HZ_STATE_DIR"]) / "calendar-reminders/lifecycle.lock",
    ]
    with MaintenanceLocks(paths):
        if not installation.startup_state_matches() or installation_mutation_pending(
            installation.prefix, Path(profile.environment["HZ_STATE_DIR"])
        ):
            msg = "Heinzel maintenance is pending or its installation is unverified; calendar work was not started."
            raise HeinzelError(msg)
        yield


def path_for(platform: str, home: Path, profile: Profile | None = None) -> Path:
    """The service file belonging to this user and this feature.

    Raises:
        HeinzelError: If this platform has no supported supervisor.
    """
    profile = profile or Profile.selected()
    if platform == "darwin":
        return home / "Library" / "LaunchAgents" / f"{profile.label}.plist"
    if platform == "linux":
        return home / ".config" / "systemd" / "user" / profile.unit
    msg = f"Calendar reminders do not support {platform}."
    raise HeinzelError(msg)


def install() -> str:
    """Install and load the service; refuse to overwrite an existing file.

    Raises:
        HeinzelError: If the platform, installation or service manager is unavailable, or this hz has a keychain name
            of its own, which the service would not have.
    """
    if own_keychain():
        msg = f"This hz runs with {KEYCHAIN_NAME}, for trying out; it installs no calendar reminder service."
        raise HeinzelError(msg)
    profile = Profile.selected()
    with lifecycle(profile):
        platform, home = sys.platform, Path.home()
        path = path_for(platform, home, profile)
        executable = _shim()
        content = definition(platform, executable, profile)
        if path.exists() or path.is_symlink():
            _owned(path, content)
            observed = status(profile)
            if observed == "running":
                return "Calendar reminder service is already running for this profile."
            if observed == "loaded":
                return "Calendar reminder service is loaded for this profile; running has not been observed."
        else:
            _write(path, content)
        _load(platform, path, profile)
        if status(profile) not in {"running", "loaded"}:
            msg = "The reminder service file is installed, but loading could not be verified. Retry setup to recover."
            raise HeinzelError(msg)
        return (
            "Calendar reminder service installed. Enable Calendar reminders in Notifications settings to allow reads."
        )


def _owned(path: Path, content: str) -> os.stat_result:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            matches = (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and not info.st_mode & 0o022
                and stream.read() == content
            )
    except OSError as exc:
        msg = "The reminder service file could not be verified safely; it was left alone."
        raise HeinzelError(msg) from exc
    if not matches:
        msg = "The reminder service file is not an unchanged file owned by this profile; it was left alone."
        raise HeinzelError(msg)
    return info


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.link(temporary, path)  # never replace an existing unit, even in a race
    except FileExistsError as exc:
        msg = "The calendar reminder service file appeared; it was not overwritten."
        raise HeinzelError(msg) from exc
    finally:
        temporary.unlink(missing_ok=True)


def _load(platform: str, path: Path, profile: Profile) -> None:
    commands = (
        [["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)]]
        if platform == "darwin"
        else [
            ["/usr/bin/systemctl", "--user", "daemon-reload"],
            ["/usr/bin/systemctl", "--user", "enable", "--now", profile.unit],
        ]
    )
    for command in commands:
        if _run(command).returncode != 0:
            msg = "The calendar reminder service could not be loaded; retry setup to recover this profile safely."
            raise HeinzelError(msg)


def uninstall() -> str:
    """Stop and remove only a byte-matching unit owned by this feature.

    Raises:
        HeinzelError: If the unit was modified or the service manager cannot stop it.
    """
    profile = Profile.selected()
    with lifecycle(profile):
        platform = sys.platform
        path = path_for(platform, Path.home(), profile)
        if not path.exists() and not path.is_symlink():
            return "Calendar reminder service is not installed for this profile."
        owned = _owned(path, definition(platform, _shim(), profile))
        command = (
            ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{profile.label}"]
            if platform == "darwin"
            else ["/usr/bin/systemctl", "--user", "disable", "--now", profile.unit]
        )
        stopped = _run(command)
        if stopped.returncode != 0 and not _absent(platform, profile):
            msg = "The calendar reminder service could not be stopped; its file was left in place."
            raise HeinzelError(msg)
        if _owned(path, definition(platform, _shim(), profile))[:7] != owned[:7]:
            msg = "The reminder service file changed during removal; it was left alone."
            raise HeinzelError(msg)
        path.unlink()
        if platform == "linux" and _run(["/usr/bin/systemctl", "--user", "daemon-reload"]).returncode != 0:
            msg = "The reminder service stopped and its file was removed, but systemd reload failed."
            raise HeinzelError(msg)
        return "Calendar reminder service stopped and removed."


def unit_state(profile: Profile | None = None, platform: str | None = None) -> str:
    """Classify the profile's ADR 0126 unit without changing it (isjn).

    `not installed`; `changed` when its bytes differ from anything Heinzel writes, or it is a symlink; `unverified`
    when Heinzel wrote it for another `hz` (the shim moved, or the installation can't be verified); `installed`.
    """
    platform = platform or sys.platform
    profile = profile or Profile.selected()
    try:
        path = path_for(platform, Path.home(), profile)
    except HeinzelError:
        return "not installed"
    if not path.is_symlink() and not path.exists():
        return "not installed"
    recorded = None if path.is_symlink() else _written_for(platform, path, profile)
    if recorded is None:
        return "changed"
    try:
        current = _shim()
    except HeinzelError:
        return "unverified"
    return "installed" if current == recorded else "unverified"


def _written_for(platform: str, path: Path, profile: Profile) -> Path | None:
    """The `hz` the unit at `path` runs, if its bytes are exactly what Heinzel writes for it; else None."""
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    recorded = _recorded_executable(platform, content)
    return recorded if recorded is not None and definition(platform, recorded, profile) == content else None


def _recorded_executable(platform: str, content: str) -> Path | None:
    """The `hz` a unit Heinzel wrote runs, read back so its bytes can be compared; None if it can't be read."""
    try:
        if platform == "darwin":
            arguments = cast("dict[str, object]", plistlib.loads(content.encode())).get("ProgramArguments")
            return Path(str(cast("list[object]", arguments)[0])) if isinstance(arguments, list) and arguments else None
        line = next(line for line in content.splitlines() if line.startswith("ExecStart="))
        return Path(shlex.split(line.removeprefix("ExecStart=").replace("$$", "$").replace("%%", "%"))[0])
    except (ValueError, StopIteration, IndexError, plistlib.InvalidFileException, ExpatError):
        return None


def home_relative(path: Path) -> str:
    """`path` with the home directory shown as `~`, for the local owner only."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def unit_path(profile: Profile | None = None) -> Path | None:
    """Where this profile's ADR 0126 unit lives on this platform; None where there is none."""
    try:
        return path_for(sys.platform, Path.home(), profile or Profile.selected())
    except HeinzelError:
        return None


def retire(profile: Profile | None = None) -> str:
    """Remove the profile's ADR 0126 unit once the resident background service runs its reminders (ADR 0169).

    Only an unchanged unit Heinzel wrote is removed (`removed`); a changed or unverified one is kept and its state
    returned, and `absent` means there was none. Call it only from the resident task, which proves the background
    service owns this profile.
    """
    profile = profile or Profile.selected()
    state = unit_state(profile)
    if state == "not installed":
        return "absent"
    if state != "installed":
        return state
    try:
        uninstall()
    except HeinzelError:
        return "kept"
    return "removed"


def status(profile: Profile | None = None) -> str:
    """Report the service manager's observation without installing or changing anything."""
    try:
        platform = sys.platform
        profile = profile or Profile.selected()
        state = unit_state(profile, platform)
        if state != "installed":
            return state
        path = path_for(platform, Path.home(), profile)
        _owned(path, definition(platform, _shim(), profile))
        command = (
            ["/bin/launchctl", "print", f"gui/{os.getuid()}/{profile.label}"]
            if platform == "darwin"
            else ["/usr/bin/systemctl", "--user", "is-active", "--quiet", profile.unit]
        )
        result = _run(command)
        if result.returncode != 0:
            return "unknown"
        observed = "loaded" if platform == "darwin" and "state = running" not in result.stdout else "running"
    except (OSError, HeinzelError):
        return "unknown"
    return observed


def _absent(platform: str, profile: Profile) -> bool:
    """Accept only the supervisor's explicit missing-unit result, never a generic failure."""
    command = (
        ["/bin/launchctl", "print", f"gui/{os.getuid()}/{profile.label}"]
        if platform == "darwin"
        else ["/usr/bin/systemctl", "--user", "show", "--property=LoadState", "--value", profile.unit]
    )
    result = _run(command)
    if platform == "darwin":
        return result.returncode == LAUNCHCTL_NO_SERVICE and "Could not find service" in result.stderr
    return result.returncode == 0 and result.stdout.strip() == "not-found"


def unit_checks() -> list[Check]:
    """A separate reminder service changed outside Heinzel: name it and how to remove it (isjn, ADR 0133)."""
    state, path = unit_state(), unit_path()
    if state not in {"changed", "unverified"} or path is None:
        return []
    shown = home_relative(path)
    stop = (
        f"launchctl bootout gui/$(id -u) {shown}"
        if path.suffix == ".plist"
        else f"systemctl --user disable --now {path.name}"
    )
    reason = "was changed outside Heinzel" if state == "changed" else "runs another hz than this one"
    return [
        Check(
            name="calendar reminder service",
            status=Status.DEGRADED,
            detail=f"{shown} {reason}, so Heinzel leaves it alone",
            fix=f"Stop it with `{stop}` and delete {shown}; the background service then delivers reminders",
            cause="There is a second service for meeting reminders",
        )
    ]
