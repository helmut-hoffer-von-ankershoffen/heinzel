"""What a release source answers from the signed channel file (`_channel_file`, `docs/CHANNEL_FILE.md`)."""

from collections.abc import Callable
from datetime import datetime
from functools import partial
from typing import cast, override

from packaging.version import InvalidVersion, Version

from heinzel.kernel import ReleaseSource, WheelRelease
from heinzel.modules.system._channel_file import ChannelFile
from heinzel.services.install._channels import NothingOfferedError


class SignedSource(ReleaseSource):
    """The part of `GitHubReleases` that reads the file; the rest finds releases without it."""

    channel: str
    _signed: ChannelFile

    def _newest_indexed(self, timeout: float, *, prereleases: bool) -> WheelRelease | None:
        """The newest release the package index confirms; supplied by `GitHubReleases`."""
        raise NotImplementedError

    def _latest_listed(self, timeout: float) -> tuple[str, str | None]:
        """GitHub's Latest and its page; supplied by `GitHubReleases`."""
        raise NotImplementedError

    @override
    def stable_version(self, timeout: float) -> str:
        """What the signed file names for Stable, else GitHub's Latest, whatever channel this hz follows.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If the answer is no release, or a pre-release.
            KeyError: If the answer lacks a field.
            TypeError: If the answer is no JSON object.
        """
        return self._signed.stable(timeout, partial(self._latest_listed, timeout))[0]

    def _named(self, channel: str, timeout: float) -> WheelRelease | None:
        """The release to follow on `channel`; None when this hz knows no key, so there is no file for it."""
        indexed = partial(self._newest_indexed, timeout, prereleases=False)
        return self._signed.newest(channel, timeout, indexed, partial(self.accepted_wheel, timeout=timeout))

    def _listed(
        self, channel: str, timeout: float, keep: Callable[[object], bool] = lambda _item: True
    ) -> WheelRelease:
        """The newest release of `channel` in GitHub's list that `keep` keeps; supplied by `GitHubReleases`."""
        raise NotImplementedError

    @override
    def older_release(self, channel: str, below: str, until: datetime, timeout: float) -> WheelRelease | None:
        """From the signed file when this hz knows a key: only the releases it names now. Else from GitHub's list."""
        signed = self._signed.read(timeout)
        if signed is not None:
            return signed.older(channel, below, until)

        def fits(item: object) -> bool:
            release = cast("dict[str, object]", item) if isinstance(item, dict) else {}
            try:
                published = datetime.fromisoformat(str(release.get("published_at")))
                return Version(str(release.get("tag_name")).removeprefix("v")) < Version(below) and published <= until
            except (InvalidVersion, ValueError, TypeError):  # another tag, a draft, or a moment without a time zone
                return False

        try:
            return self._listed(channel, timeout, fits)
        except NothingOfferedError:
            return None

    @override
    def named_plugins(self, timeout: float) -> dict[str, tuple[str, str]]:
        found = self._signed.plugins(self.channel, timeout)
        return {name: (plugin.version, plugin.sha256) for name, plugin in found.items()}

    @override
    def signed_app(self, version: str, flavor: str, timeout: float) -> tuple[str, str, int] | None:
        found = self._signed.app(version, flavor, timeout)
        return None if found is None else (found.name, found.sha256, found.size)
