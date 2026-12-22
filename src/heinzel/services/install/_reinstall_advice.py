"""The command that puts back a standard app fitting this computer: its update channel and its kept data (ADR 0114).

Every message that asks a person to install again takes its command from here, heads and modules alike. The latest
stable installer is wrong advice where a release candidate wrote the data: an older app can refuse records it does not
know, and a published older installer does not look.
"""

import json
import os
import stat
from pathlib import Path
from typing import TYPE_CHECKING, cast

from packaging.version import InvalidVersion, Version

from heinzel.services.core._config import Config
from heinzel.services.core._desktop_isolation import desktop_isolated
from heinzel.services.core._settings import Settings
from heinzel.spec._config import KERNEL_SECTION
from heinzel.spec._errors import HeinzelError

if TYPE_CHECKING:
    from heinzel.services.install._installation import Installation

PROFILE_ROOT = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
RELEASE_WHEELS = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v"
"""Where each release's wheel lives. Its own copy: an older hz that finishes its update imports this file only."""
BUNDLED_PLUGINS = ("clock", "resource", "tailscale", "theme")
"""The plugins of the standard app, which no record of added plugins names."""
LATEST_COMMAND = "uvx heinzel@latest"
LATEST_INSTALLER = "uvx --from heinzel@latest hz-install"
MAX_RECORD = 1024 * 1024
"""Bytes of one kept record, or of the end of a stream, that are read for its version."""


def kept_version(settings: Settings) -> Version | None:
    """The newest Heinzel that left a record in the kept data, or None when no record names one."""
    state = settings.state_dir
    found = [
        _recorded(settings.data_dir / "standard-app.json", "core_version"),
        _recorded(state / "daemon/heartbeat.json", "version"),
        *(_last_line(state / "state" / stream) for stream in ("adoption", "presence")),
    ]
    if not desktop_isolated():
        found.append(_recorded(Path.home() / ".config/heinzel/desktop-installation.json", "release"))
    return max((version for version in found if version is not None), default=None)


def _tail(path: Path) -> bytes:
    """The last `MAX_RECORD` bytes of a regular file of this user; empty when there is none to trust."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return b""
        stream.seek(max(0, info.st_size - MAX_RECORD))
        return stream.read(MAX_RECORD)


def _version(data: bytes, key: str) -> Version | None:
    try:
        record: object = json.loads(data)
        value = cast("dict[str, object]", record).get(key) if isinstance(record, dict) else None
        return Version(value) if isinstance(value, str) else None
    except (ValueError, InvalidVersion):
        return None


def _recorded(path: Path, key: str) -> Version | None:
    return _version(_tail(path), key)


def _last_line(directory: Path) -> Version | None:
    """The version on the last readable line of a stream's newest month."""
    try:
        months = sorted(directory.glob("[0-9]*.jsonl"), reverse=True)
    except OSError:
        return None
    lines = (line for month in months for line in reversed(_tail(month).splitlines()))
    return next((version for line in lines if (version := _version(line, "hz")) is not None), None)


def published_form(version: Version) -> bool:
    """Whether `version` is a release candidate or final version, the only ones with a published app."""
    return not (version.is_devrelease or version.local or version.is_postrelease)


def is_build(version: Version) -> bool:
    """Whether `version` is a build of Dev `X.Y.Z.devN`: published on GitHub, but with no app of its own."""
    return version.is_devrelease and version.pre is None and version.local is None and not version.is_postrelease


def exact_command(version: Version) -> str:
    """The command that installs exactly the standard app `version`, whatever the channel says."""
    wheel = f"{RELEASE_WHEELS}{version}/heinzel-{version}-py3-none-any.whl"
    # Only release candidates and stable are on PyPI. A candidate for Beta has a stable number, so its number can't
    # tell; its wheel is on GitHub either way.
    core = f"heinzel=={version}" if version.pre else wheel
    return f"uvx --from {core} hz-install --profile {PROFILE_ROOT}/app-v{version}/standard.json"


def build_command(version: Version) -> str:
    """The command that installs the build `version` of Dev alone, from its own wheel: a build has no app profile.

    A build is deleted after a few days, so only one that was just asked for may be named here.
    """
    return f'uv tool install --managed-python "heinzel @ {RELEASE_WHEELS}{version}/heinzel-{version}-py3-none-any.whl"'


def after_command(version: Version | None) -> str:
    """What to do after `build_command` for `version`: a build comes back without plugins; empty for any other."""
    if version is None or not is_build(version):
        return ""
    bundled = ", ".join(f"`hz system plugin add {name} --confirm`" for name in BUNDLED_PLUGINS)
    return (
        "This brings back hz without its plugins. Then run `hz system plugin restore --confirm` for the plugins you "
        f"added, and for the bundled ones {bundled}."
    )


def _parsed(version: str | None) -> Version | None:
    try:
        return None if version is None else Version(version)
    except InvalidVersion:
        return None


def _fitting(channel: str | None, version: Version | None, *, launcher: bool) -> str:
    """The command for an app no older than `version` on `channel` (None: unknown)."""
    # A build is not named: it may be deleted by now. The installer asks for the newest one and names its command.
    if version is None or not version.is_prerelease or not published_form(version):
        return LATEST_COMMAND if launcher else LATEST_INSTALLER
    # Name the exact app: on stable the installer would choose an older one, and the installers of 0.9.99rc1 to rc22
    # do so on every channel. Only the launcher of the running code or a newer one follows the channel.
    return f"uvx heinzel@{version}" if launcher and channel != "stable" else exact_command(version)


def reinstall_advice(running: str) -> str:
    """What to expect of `reinstall_command` for the hz `running`; empty when it brings everything back."""
    version = _parsed(running)
    if version is None or not is_build(version):
        return ""
    return f"It names the command for the newest build on Dev. {after_command(version)}"


def reinstall_command(channel: str | None, running: str) -> str:
    """The command that brings back an app that fits what an uninstall of `running` keeps; `channel` None: unknown."""
    return _fitting(channel, _parsed(running), launcher=True)


def repair_command(installed: str | None, *, launcher: bool = False) -> str:
    """The command that installs the standard app again here, for the newer of `installed` and what wrote the data.

    `installed` is the version of the installed tool, None when it can't be read. With `launcher` it also opens the
    app. It only words a message, so settings that can't be read leave the channel unknown instead of raising.
    """
    channel, found = None, [_parsed(installed)]
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        pass
    else:
        channel = settings.update_channel
        found.append(kept_version(settings))
    newest = max((version for version in found if version is not None), default=None)
    return _fitting(channel, newest, launcher=launcher)


def tool_version(installation: "Installation") -> str | None:
    """The installed tool's Core version for a message, or None when it can't be read."""
    try:
        return installation.installed_core_version()
    except (HeinzelError, OSError, ValueError):
        return None
