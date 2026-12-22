"""Which standard app fits this computer: the kept update channel, and the version that wrote the kept data (ADR 0114).

An uninstall keeps settings and data. The next install follows the channel in them, and never puts an app older than
the one that wrote them on top: an older app can refuse records it does not know.
"""

import json
import os
import stat
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path
from typing import cast
from urllib.error import HTTPError

from packaging.version import InvalidVersion, Version
from pydantic import ValidationError

from heinzel import Config, HeinzelError, Settings
from heinzel.kernel import EdgeRelease, ReleaseSource, boot
from heinzel.kernel._desktop_isolation import desktop_isolated

PROFILE_ROOT = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
LATEST_COMMAND = "uvx heinzel@latest"
RELEASE_TIMEOUT = 15
"""Seconds to wait for each answer about a release candidate."""
MAX_RECORD = 1024 * 1024
"""Bytes of one kept record, or of the end of a stream, that are read for its version."""


def installer_settings() -> Settings:
    """The kept settings: the folders as in the working directory, the update channel from the user's scope alone.

    The updater loads its settings from the home folder, so a project's `hz.toml` never moves a computer to edge.

    Raises:
        HeinzelError: If they cannot be read or a value is not valid; an unknown channel is never taken for stable.
    """
    advice = "Correct them and run the same command again; nothing was changed."
    try:
        channel = Config.load(Path.home()).settings(Settings, "hz").update_channel
        return Config.load().settings(Settings, "hz").model_copy(update={"update_channel": channel})
    except HeinzelError as error:
        msg = f"Your Heinzel settings could not be read: {error} {advice}"
        raise HeinzelError(msg) from None
    except ValidationError as error:  # names only: a value can be private
        names = ", ".join(sorted({f"hz.{item['loc'][0]}" for item in error.errors() if item["loc"]})) or "hz"
        msg = f"Your Heinzel settings have a value that is not valid ({names}). {advice}"
        raise HeinzelError(msg) from None
    except (OSError, ValueError):
        msg = f"Your Heinzel settings could not be read. {advice}"
        raise HeinzelError(msg) from None


def release_source(settings: Settings) -> ReleaseSource:
    """The release source automatic updates ask, without starting any plugin."""
    return boot(settings.model_copy(update={"plugins_enabled": False})).resolve(ReleaseSource)


def accepted_candidates(source: ReleaseSource) -> Iterator[EdgeRelease]:
    """The current release candidates that passed acceptance, newest first; none once a stable release is newer.

    Each is published, and its acceptance marker names exactly the digest of its published wheel. Two more checks of
    automatic updates do not apply to an installation a person starts: the digest this computer saw first, and a
    minimum age set by hand.

    Yields:
        One release candidate, bound to its wheel's digest.

    Raises:
        HeinzelError: If the candidates cannot be read; that is never taken for "there is none".
    """
    try:
        newest = source.edge_release(RELEASE_TIMEOUT)
        version = Version(newest.version)
        if version.pre is None or version.pre[0] != "rc" or version.is_devrelease:
            return
        for number in range(version.pre[1], 0, -1):
            release = newest if number == version.pre[1] else _candidate(source, f"{version.base_version}rc{number}")
            if release is None:
                continue
            accepted = source.accepted_wheel(release.version, RELEASE_TIMEOUT)
            if accepted and accepted == release.sha256:
                yield release
    except (OSError, ValueError, TypeError):
        msg = (
            "Your update channel is edge, but the release candidates could not be read; nothing was changed. "
            "Check your connection and run the same command again, or name an app with --profile."
        )
        raise HeinzelError(msg) from None


def _candidate(source: ReleaseSource, version: str) -> EdgeRelease | None:
    """Release candidate `version`, or None when it was withdrawn or never published.

    Raises:
        HTTPError: If the release source answers with any error but not found.
        OSError: If the release source cannot be asked.
    """
    try:
        return source.edge_wheel(version, RELEASE_TIMEOUT)
    except HTTPError as error:
        error.close()
        if error.code == HTTPStatus.NOT_FOUND:
            return None
        raise
    except ValueError:
        return None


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


def _published_form(version: Version) -> bool:
    return not (version.is_devrelease or version.local or version.is_postrelease)


def exact_command(version: Version) -> str:
    """The command that installs exactly the standard app `version`, whatever the channel says."""
    return f"uvx --from heinzel=={version} hz-install --profile {PROFILE_ROOT}/app-v{version}/standard.json"


def refuse_older(selected: Version, kept: Version | None) -> None:
    """Refuse to put an app on data a newer one wrote.

    Raises:
        HeinzelError: If `kept` is newer than `selected`; it names the command that installs the fitting app.
    """
    if kept is None or kept <= selected:
        return
    way = (
        f"to install the app that fits it, run `{exact_command(kept)}`."
        if _published_form(kept)
        else "no published app fits it, so name the one you want with --profile."
    )
    msg = (
        f"The Heinzel data on this computer was written by {kept}, which is newer than {selected}, the app this "
        f"command would install, so nothing was changed; {way}"
    )
    raise HeinzelError(msg)


def reinstall_command(channel: str | None, running: str) -> str:
    """The command that brings back an app that fits what an uninstall of `running` keeps; `channel` None: unknown."""
    try:
        version = Version(running)
    except InvalidVersion:
        return LATEST_COMMAND
    if not version.is_prerelease or not _published_form(version):
        return LATEST_COMMAND
    # On stable the installer would choose an app older than the data, so name the exact one.
    return exact_command(version) if channel == "stable" else f"uvx heinzel@{version}"
