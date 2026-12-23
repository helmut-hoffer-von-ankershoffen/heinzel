"""Which standard app fits this computer: the kept update channel, and the version that wrote the kept data (ADR 0114).

An uninstall keeps settings and data. The next install follows the channel in them, and never puts an app older than
the one that wrote them on top: an older app can refuse records it does not know.
"""

import sys
from collections.abc import Callable, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.error import HTTPError

from packaging.version import Version
from pydantic import ValidationError

from heinzel import Config, HeinzelError, Settings
from heinzel.kernel import ReleaseSource, boot
from heinzel.services.core._settings import unknown_update_channel
from heinzel.services.install._channels import ChannelFileError, channel_release, label, shown_version
from heinzel.services.install._reinstall_advice import (
    after_command,
    build_command,
    exact_command,
    is_build,
    published_form,
)

if TYPE_CHECKING:  # an earlier hz loads this file beside its own kernel, which has no such name
    from heinzel.kernel import WheelRelease

RELEASE_TIMEOUT = 15
"""Seconds to wait for each answer about a release candidate."""
EARLIER_BUILDS = 5
"""Builds looked at, the newest included, before the installer takes stable: each costs a question to GitHub."""


def installer_settings() -> Settings:
    """The kept settings: the folders as in the working directory, the update channel from the user's scope alone.

    The updater loads its settings from the home folder, so a project's `hz.toml` never moves a computer to Dev.

    A channel this version doesn't know counts as stable, as it does for the updater, and stderr says so.

    Raises:
        HeinzelError: If they cannot be read or a value is not valid.
    """
    advice = "Correct them and run the same command again; nothing was changed."
    try:
        user = Config.load(Path.home())
        channel = user.settings(Settings, "hz").update_channel
        settings = Config.load().settings(Settings, "hz").model_copy(update={"update_channel": channel})
        origin = unknown_update_channel(user)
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
    if origin is not None:
        line = f"{origin} names an update channel this version does not know, so the installer follows Stable."
        print(line, file=sys.stderr)  # noqa: T201 - the installer runs before any head exists
    return settings


def release_source(settings: Settings) -> ReleaseSource:
    """The release source automatic updates ask, without starting any plugin."""
    return boot(settings.model_copy(update={"plugins_enabled": False})).resolve(ReleaseSource)


def accepted_candidates(source: ReleaseSource, channel: str = "dev") -> "Iterator[WheelRelease]":
    """What `channel` offers before it is stable and passed acceptance, newest first; none once stable is newer.

    What a channel offers is the updater's own rule (`channel_release`): Dev takes builds and candidates, Beta takes
    candidates with a plain number. `main` has no published app and follows Dev.

    Each is published, and its acceptance marker names exactly the digest of its published wheel. Two more checks of
    automatic updates do not apply to an installation a person starts: the digest this computer saw first, and a
    minimum age set by hand.

    Yields:
        One release candidate, bound to its wheel's digest.

    Raises:
        HeinzelError: If the candidates cannot be read; that is never taken for "there is none".
    """
    try:
        newest = channel_release(source, "beta" if channel == "beta" else "dev", RELEASE_TIMEOUT)
        for name in _with_earlier(Version(newest.version)):
            release = newest if name == newest.version else _candidate(source, name)
            if release is None:
                continue
            accepted = source.accepted_wheel(release.version, RELEASE_TIMEOUT)
            if accepted and accepted == release.sha256:
                yield release
    except (OSError, ValueError, TypeError) as error:
        why = f": {error}" if isinstance(error, ChannelFileError) else ""
        msg = (
            f"Your update channel is {label(channel)}, but the release candidates could not be read; nothing was "
            f"changed{why}. "
            "Check your connection and run the same command again, or name an app with --profile."
        )
        raise HeinzelError(msg) from None


def _with_earlier(version: Version) -> list[str]:
    """`version` and the earlier ones of its own series, newest first: when one has no app, the one before it counts."""
    if version.dev is not None:
        stem = str(version).removesuffix(f"dev{version.dev}")
        return [f"{stem}dev{number}" for number in range(version.dev, max(version.dev - EARLIER_BUILDS, -1), -1)]
    if version.pre is not None and version.pre[0] == "rc":
        return [f"{version.base_version}rc{number}" for number in range(version.pre[1], 0, -1)]
    return [str(version)]


def _candidate(source: ReleaseSource, version: str) -> "WheelRelease | None":
    """Release candidate `version`, or None when it was withdrawn or never published.

    Raises:
        HTTPError: If the release source answers with any error but not found.
        OSError: If the release source cannot be asked.
    """
    try:
        return source.release_wheel(version, RELEASE_TIMEOUT)
    except HTTPError as error:
        error.close()
        if error.code == HTTPStatus.NOT_FOUND:
            return None
        raise
    except ValueError:
        return None


def refuse_older(selected: Version, kept: Version | None, source: Callable[[], ReleaseSource]) -> None:
    """Refuse to put an app on data a newer one wrote.

    `source` is asked only when a build of Dev wrote it: that build may be deleted, so the newest one is named.

    Raises:
        HeinzelError: If `kept` is newer than `selected`; it names the command that installs the fitting app.
    """
    if kept is None or kept <= selected:
        return
    if is_build(kept):
        way = _newest_build(kept, source())
    elif published_form(kept):
        way = f"to install the app that fits it, run `{exact_command(kept)}`, or name another app with --profile."
    else:
        way = "no published app fits it, so name the one you want with --profile."
    msg = (
        f"The Heinzel data on this computer was written by {shown_version(str(kept))}, which is newer than {selected}, "
        f"the app this command would install, so nothing was changed; {way}"
    )
    raise HeinzelError(msg)


def _newest_build(kept: Version, source: ReleaseSource) -> str:
    """How to install the newest accepted release on Dev that fits data the build `kept` wrote.

    Raises:
        HeinzelError: If the releases can't be read.
    """
    newest = next((Version(item.version) for item in accepted_candidates(source)), None)
    if newest is None or newest < kept:
        return "no newer release is published yet, so wait for the next one and run this command again."
    if not is_build(newest):
        return f"to install {newest}, the newest that fits it, run `{exact_command(newest)}`."
    return (
        f"to install {shown_version(str(newest))}, the newest build on Dev, run `{build_command(newest)}`.\n"
        f"{after_command(newest)}"
    )
