"""Compatibility path for the installation release services."""

from heinzel.services.install._release import (
    CACHE_FILENAME,
    PluginNews,
    PluginRelease,
    PluginReleases,
    ReleaseCache,
    ReleaseFacts,
    ReleaseSource,
    WheelRelease,
)

__all__ = [
    "CACHE_FILENAME",
    "PluginNews",
    "PluginRelease",
    "PluginReleases",
    "ReleaseCache",
    "ReleaseFacts",
    "ReleaseSource",
    "WheelRelease",
]
