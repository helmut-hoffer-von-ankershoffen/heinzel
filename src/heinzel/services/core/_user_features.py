"""A preview flag as the person's own files set it, for what a project's hz.toml must not switch."""

from pathlib import Path

from heinzel.services.core._config import Config
from heinzel.services.core._settings import Settings
from heinzel.spec._config import KERNEL_SECTION
from heinzel.spec._errors import HeinzelError
from heinzel.spec._feature_flags import feature_enabled


def users_feature_enabled(name: str) -> bool:
    """Whether the person's own files switch the flag `name` on, read afresh; off when they can't be read."""
    try:
        return feature_enabled(Config.load(Path.home()).settings(Settings, KERNEL_SECTION), name)
    except (HeinzelError, OSError, ValueError):
        return False
