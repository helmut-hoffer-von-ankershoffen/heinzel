"""Whether a person switched commands or their web access off, told apart from settings hz can't read (ADR 0224).

No command starts on settings that can't be read. But one that runs is ended only by a switch that says off: a slip in
the file must not cost hours of work.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pathlib import Path

from heinzel import HeinzelError
from heinzel.services.core._config import Config, field_name
from heinzel.services.core._settings import Settings
from heinzel.spec._config import KERNEL_SECTION
from heinzel.spec._feature_flags import feature_enabled


def switched_off(name: str) -> bool:
    """Whether the person's own files say that the switch `name` is off, read afresh; False when nobody can tell."""
    try:
        config = Config.load(Path.home())
    except (HeinzelError, OSError, ValueError):
        return False
    try:
        return not feature_enabled(config.settings(Settings, KERNEL_SECTION), name)
    except (HeinzelError, OSError, ValueError):  # another setting is wrong; this one may still say it plainly
        said = config.trusted_section(Settings, KERNEL_SECTION)
        return any(field_name(key) == name and value is False for key, value in said.items())


__all__ = ["switched_off"]
