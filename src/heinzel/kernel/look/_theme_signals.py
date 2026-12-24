"""Published theme-signal names and the kernel registration let (ADR 0060).

`SignalLet` lives in `heinzel.spec._look_lets` and the signal vocabulary in `heinzel.services.look._theme_signals`; both
keep this module as their `__module__`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Literal, get_args

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.kernel._lets import Let
from heinzel.services.look._theme_signals import (
    DAWN,
    DEFAULT_SUNRISE,
    DEFAULT_SUNSET,
    DUSK_AFTER,
    DUSK_BEFORE,
    EVENING,
    MORNING_UNTIL,
    NIGHT_FROM,
    SIGNALS,
    Daypart,
    ThemeSignals,
    Weather,
    at_local_time,
    daypart,
)
from heinzel.services.look._theme_signals import DAYPARTS as _SERVICE_DAYPARTS
from heinzel.services.look._theme_signals import WEATHERS as _SERVICE_WEATHERS
from heinzel.spec import _look_lets
from heinzel.spec._model import BaseModel
from heinzel.spec._published import keep_patch_points

# Keep the names previously exposed by this module, including explicit private attributes above.
__all__ = [
    "DAYPARTS",
    "DEFAULT_SUNRISE",
    "DEFAULT_SUNSET",
    "MAX_EVERY",
    "MIN_EVERY",
    "SIGNALS",
    "WEATHERS",
    "_DAWN",
    "_DUSK_AFTER",
    "_DUSK_BEFORE",
    "_EVENING",
    "_MORNING_UNTIL",
    "_NIGHT_FROM",
    "Any",
    "AwareDatetime",
    "BaseModel",
    "Callable",
    "ConfigDict",
    "Daypart",
    "Field",
    "Let",
    "Literal",
    "SignalLet",
    "ThemeSignals",
    "Weather",
    "dataclass",
    "datetime",
    "daypart",
    "get_args",
    "time",
    "timedelta",
]

DAYPARTS: tuple[Daypart, ...] = _SERVICE_DAYPARTS
WEATHERS: tuple[Weather, ...] = _SERVICE_WEATHERS
MIN_EVERY = _look_lets.MIN_EVERY
MAX_EVERY = _look_lets.MAX_EVERY
_DAWN = DAWN
_DUSK_AFTER = DUSK_AFTER
_DUSK_BEFORE = DUSK_BEFORE
_EVENING = EVENING
_MORNING_UNTIL = MORNING_UNTIL
_NIGHT_FROM = NIGHT_FROM
_at = at_local_time
SignalLet = _look_lets.SignalLet

# The interval bounds `SignalLet` reads when it runs, so a patch here reaches the leaf that reads them. Unannotated:
# the module's published annotations are only the signal vocabulary.
_PATCH_POINTS = {name: ((_look_lets, name),) for name in ("MAX_EVERY", "MIN_EVERY")}

keep_patch_points(__name__)
