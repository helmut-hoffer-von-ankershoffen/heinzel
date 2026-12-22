"""Which standard app fits this computer: the kept update channel, and the version that wrote the kept data (ADR 0114).

An uninstall keeps settings and data. The next install follows the channel in them, and never puts an app older than
the one that wrote them on top: an older app can refuse records it does not know.
"""

import sys
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path
from urllib.error import HTTPError

from packaging.version import Version
from pydantic import ValidationError

from heinzel import Config, HeinzelError, Settings
from heinzel.kernel import EdgeRelease, ReleaseSource, boot
from heinzel.services.core._settings import unknown_update_channel
from heinzel.services.install._channels import ChannelFileError, channel_release, label
from heinzel.services.install._reinstall_advice import after_command, exact_command, is_build, published_form

RELEASE_TIMEOUT = 15
"""Seconds to wait for each answer about a release candidate."""
EARLIER_BUILDS = 5
"""Builds looked at, the newest included, before the installer takes stable: each costs a question to GitHub."""


def installer_settings() -> Settings:
    """The kept settings: the folders as in the working directory, the update channel from the user's scope alone.

    The updater loads its settings from the home folder, so a project's `hz.toml` never moves a computer to edge.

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


def accepted_candidates(source: ReleaseSource, channel: str = "edge") -> Iterator[EdgeRelease]:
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
        newest = channel_release(source, "beta" if channel == "beta" else "edge", RELEASE_TIMEOUT)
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


def refuse_older(selected: Version, kept: Version | None) -> None:
    """Refuse to put an app on data a newer one wrote.

    Raises:
        HeinzelError: If `kept` is newer than `selected`; it names the command that installs the fitting app.
    """
    if kept is None or kept <= selected:
        return
    way = (
        f"to install the app that fits it, run `{exact_command(kept)}`, or name another app with --profile."
        if published_form(kept) or is_build(kept)
        else "no published app fits it, so name the one you want with --profile."
    )
    msg = (
        f"The Heinzel data on this computer was written by {kept}, which is newer than {selected}, the app this "
        f"command would install, so nothing was changed; {way}"
    )
    if more := after_command(kept):
        msg = f"{msg}\n{more}"
    raise HeinzelError(msg)
