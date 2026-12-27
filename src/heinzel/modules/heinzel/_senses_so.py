"""Whether something is so right now, for a Heinzel that wants to be woken when it is (ADR 0229, 0206).

hz looks by itself and asks no AI. The words are a closed list, and the answer is yes, no or not known, so nothing from
outside comes along and an unknown never wakes anybody.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._senses"]

import logging
import os
from typing import TYPE_CHECKING, Final, Literal, get_args

from heinzel.modules.heinzel._senses import KINDS, net_is_there, outside_of
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel

logger = logging.getLogger(__name__)

Condition = Literal[
    "rain", "snow", "storm", "dry", "mac busy", "mac calm", "net away", "net back", "on battery", "plugged in"
]
"""What a Heinzel can be woken for."""
CONDITIONS: Final[tuple[Condition, ...]] = get_args(Condition)
IN_WORDS: Final[dict[Condition, str]] = {
    "rain": "it rains",
    "snow": "it snows",
    "storm": "there is a thunderstorm",
    "dry": "it is dry outside",
    "mac busy": "your Mac is busy",
    "mac calm": "your Mac is calm",
    "net away": "your Mac has no network",
    "net back": "your Mac has a network",
    "on battery": "your Mac is on battery",
    "plugged in": "your Mac is plugged in",
}
"""How the person and the Heinzel read it."""
_WEATHER: Final[dict[Condition, str]] = {"rain": "wet", "snow": "snow", "storm": "storm", "dry": "dry"}
_CALM: Final = 0.7
_BUSY: Final = 1.0
"""The load for each core; between the two nobody can say."""


def is_so(kernel: "Kernel", condition: Condition) -> bool | None:
    """Whether it is so; None when hz doesn't know. It never raises, and a small wobble is not known either."""
    try:
        return _ask(kernel, condition)
    except Exception as exc:  # noqa: BLE001 - what can't be asked is not known
        log_event(logger, "heinzel.condition.unknown", level=logging.WARNING, condition=condition, error=broke(exc))
        return None


def _ask(kernel: "Kernel", condition: Condition) -> bool | None:
    if condition in _WEATHER:
        weather = outside_of(kernel).get("weather")
        return None if weather is None else KINDS.get(str(weather), "dry") == _WEATHER[condition]
    if condition in {"mac busy", "mac calm"}:
        return _load_is(busy=condition == "mac busy")
    if condition in {"net away", "net back"}:
        return net_is_there() == (condition == "net back")
    plugged = _plugged()
    return None if plugged is None else plugged == (condition == "plugged in")


def cannot_tell(kernel: "Kernel", condition: Condition) -> str:
    """Why this hz can never know it; empty when it can."""
    if condition in _WEATHER and is_so(kernel, condition) is None:
        return "nothing in this app tells the weather right now; a plugin for it would"
    if condition in {"on battery", "plugged in"} and is_so(kernel, condition) is None:
        return "this Mac has no battery"
    return ""


def _load_is(*, busy: bool) -> bool | None:
    """By the last minute and the last five together, so a moment's work counts as neither."""
    last, five, _ = os.getloadavg()
    cores = os.cpu_count() or 1
    if min(last, five) >= _BUSY * cores:
        return busy
    return not busy if max(last, five) < _CALM * cores else None


def _plugged() -> bool | None:
    import psutil  # noqa: PLC0415 - only for one that asks for it

    battery = psutil.sensors_battery()
    plugged: bool | None = None if battery is None else battery.power_plugged  # psutil may not know it either
    return plugged
