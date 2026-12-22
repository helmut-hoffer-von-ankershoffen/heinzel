"""What a release source answers from the signed channel file (`_channel_file`, `docs/CHANNEL_FILE.md`)."""

from functools import partial
from typing import override

from heinzel.kernel import ReleaseSource, WheelRelease
from heinzel.modules.system._channel_file import ChannelFile


class SignedSource(ReleaseSource):
    """The part of `GitHubReleases` that reads the file; the rest finds releases without it."""

    channel: str
    _signed: ChannelFile

    def _newest_indexed(self, timeout: float, *, prereleases: bool) -> WheelRelease | None:
        """The newest release the package index confirms; supplied by `GitHubReleases`."""
        raise NotImplementedError

    def _named(self, channel: str, timeout: float) -> WheelRelease | None:
        """The release to follow on `channel`; None when this hz knows no key, so there is no file for it."""
        indexed = partial(self._newest_indexed, timeout, prereleases=False)
        return self._signed.newest(channel, timeout, indexed, partial(self.accepted_wheel, timeout=timeout))

    @override
    def named_plugins(self, timeout: float) -> dict[str, tuple[str, str]]:
        found = self._signed.plugins(self.channel, timeout)
        return {name: (plugin.version, plugin.sha256) for name, plugin in found.items()}

    @override
    def signed_app(self, version: str, flavor: str, timeout: float) -> tuple[str, str, int] | None:
        found = self._signed.app(version, flavor, timeout)
        return None if found is None else (found.name, found.sha256, found.size)
