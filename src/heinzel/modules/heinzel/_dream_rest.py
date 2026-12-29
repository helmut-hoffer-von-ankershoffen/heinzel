"""When a Heinzel may dream by itself: its person lets it, the Mac has power, and nobody works at it (ADR 0223).

A night costs the person something, so it never takes the battery and never comes into their work. What can't be asked,
such as who sits at a computer without a screen, holds no night up; the talk itself is looked at beside this.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._models",
]

import ctypes
import logging
import sys
from datetime import timedelta
from pathlib import Path
from typing import Final

from heinzel import Config, HeinzelError
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)

QUIET: Final = timedelta(minutes=30)
"""Nobody has written in the chat, or used the keyboard or the mouse, for so long before a night begins."""
_GRAPHICS: Final = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
_THIS_LOGIN: Final = 0
_ANY_INPUT: Final = 0xFFFFFFFF


def switched_on() -> bool:
    """Whether the person lets their Heinzels dream, by their own files and read afresh; no when they can't be read."""
    try:
        return Config.load(Path.home()).settings(HeinzelSettings, "heinzel").dreaming
    except (HeinzelError, OSError, ValueError) as exc:
        log_event(logger, "heinzel.dream.switch_unread", level=logging.WARNING, error=broke(exc))
        return False


def on_battery() -> bool:
    """Whether this computer has a battery and is not known to be plugged in."""
    import psutil  # noqa: PLC0415 - only for a night that is due

    battery = psutil.sensors_battery()
    return battery is not None and battery.power_plugged is not True


def untouched_for() -> timedelta | None:
    """How long nobody has used the keyboard, the mouse or the trackpad of this Mac; None where that can't be asked."""
    if str(sys.platform) != "darwin":
        return None
    try:
        ask = ctypes.CDLL(_GRAPHICS).CGEventSourceSecondsSinceLastEventType
        ask.argtypes, ask.restype = (ctypes.c_int32, ctypes.c_uint32), ctypes.c_double
        return timedelta(seconds=max(0.0, float(ask(_THIS_LOGIN, _ANY_INPUT))))
    except (AttributeError, OSError, OverflowError, ValueError) as exc:
        log_event(logger, "heinzel.dream.idle_unknown", level=logging.INFO, error=broke(exc))
        return None


def bad_moment() -> bool:
    """Whether a night has to wait for this computer: it runs on its battery, or somebody works at it."""
    if on_battery():
        return True
    idle = untouched_for()
    return idle is not None and idle < QUIET


__all__ = ["QUIET", "bad_moment", "on_battery", "switched_on", "untouched_for"]
