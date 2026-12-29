"""The Mac a Heinzel runs on, as it is now: since when it runs and is awake, its power, room and network (ADR 0229).

An answer reads only what macOS says at once, all of it well under a millisecond. What needs a program of macOS (whether
the battery charges, Wi-Fi or cable, the language, the screens) is read in the background and kept for a short time; so
is how warm it is (`_mac_heat`), for which the first answer after a pause waits a moment. What isn't known is left out
and never guessed, and nothing here asks for a permission or names a network.

macOS writes down when it last woke and when it last fell asleep. A Mac also wakes for moments at night to look for
mail, and each of those counts: so the last sleep can be shorter than the night was, and the words say that it is the
last one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._job_times",
]

import contextlib
import ctypes
import json
import logging
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any, Final

from heinzel.modules.heinzel import _mac_heat
from heinzel.modules.heinzel._job_times import zone_name
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)

FRESH: Final = 30.0
"""Seconds after which the next turn has the slow facts read again, in the background."""
CHARGES: Final = 120.0
"""Seconds after which nobody says any more whether the battery charges, how the Mac is connected, or how warm it is."""
UNHURRIED: Final = 2.0
"""Seconds that a run of a job, for which nobody waits, can spare to know its Mac as it is now."""
_MOMENT: Final = 0.002
"""Seconds an answer asks to wait for how warm it is, only while nobody knows it; macOS adds a thousandth or two."""
STAYS: Final = 3600.0
"""Seconds after which the screens are counted anew: that takes a third of a second. The degrees are asked for again."""
_MINUTE, _HOUR, _DAY = 60, 3600, 86400
_GB: Final = 1_000_000_000
_GIB: Final = 1 << 30
_LOW: Final = 20
_FAHRENHEIT: Final = frozenset({"AS", "BS", "BZ", "FM", "GU", "KY", "MH", "MP", "PR", "PW", "UM", "US", "VI"})
"""The regions that measure the warmth of a day in Fahrenheit."""
_TIME: Final = 16
"""How long macOS's `timeval` is: eight bytes of seconds, and behind them the parts of one."""


@dataclass(frozen=True, slots=True)
class Slow:
    """What a program of macOS said, and when."""

    at: float
    charges: bool | None = None
    network: str = ""
    language: str = ""
    screens: int | None = None
    screens_at: float = 0.0


_slow: Slow | None = None
_heat: "_mac_heat.Heat | None" = None
_fahrenheit: bool | None = None
"""Whether its person reads degrees in Fahrenheit; None while nobody has looked."""
_reading = threading.Lock()


# At once ----------------------------------------------------------------------------------------------------------


def _kernel_says(name: str) -> bytes:
    """What the kernel of macOS says of one of its facts; empty where there is none."""
    if str(sys.platform) != "darwin":
        return b""
    room, size = ctypes.create_string_buffer(64), ctypes.c_size_t(64)
    asked = _libc().sysctlbyname(name.encode(), room, ctypes.byref(size), None, 0)
    return room.raw[: size.value] if asked == 0 else b""


@lru_cache(maxsize=1)
def _libc() -> ctypes.CDLL:
    return ctypes.CDLL(None)


def _moment(name: str) -> float | None:
    """A moment the kernel keeps, in seconds since 1970; None when it never came or can't be read."""
    said = _kernel_says(name)
    seconds = int.from_bytes(said[:8], "little", signed=True) if len(said) == _TIME else 0
    return float(seconds) if seconds > 0 else None


def started() -> float | None:
    """When the computer was started last."""
    import psutil  # noqa: PLC0415 - only when a Heinzel answers

    with contextlib.suppress(OSError, RuntimeError, AttributeError):
        return psutil.boot_time()
    return None


def slept(began: float | None, now: float) -> tuple[float, float | None] | None:
    """When it woke last, and how long that sleep was; None when it hasn't slept since it was started, or nobody knows.

    `began`: when it was started. A clock that was put right can leave times that fit nothing: then nothing is said.
    """
    woke, fell = _moment("kern.waketime"), _moment("kern.sleeptime")
    if woke is None or woke > now or (began is not None and woke < began):
        return None
    whole = woke - fell if fell is not None and fell < woke and (began is None or fell >= began) else None
    return woke, whole


def span(seconds: float) -> str:
    """How long that is, in the two largest parts of it: 2 days 3 h, 4 min."""
    left = int(max(0.0, seconds))
    if left < _MINUTE:
        return "less than a minute"
    days, hours, minutes = left // _DAY, left % _DAY // _HOUR, left % _HOUR // _MINUTE
    if days:
        return f"{days} day{'s' if days > 1 else ''}" + (f" {hours} h" if hours else "")
    if hours:
        return f"{hours} h" + (f" {minutes} min" if minutes else "")
    return f"{minutes} min"


def power() -> str:
    """What it runs on, with how full its battery is; empty where there is no battery."""
    import psutil  # noqa: PLC0415 - only when a Heinzel answers

    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, RuntimeError):
        return ""
    if battery is None:
        return ""
    full = f"{battery.percent:.0f}%"
    if not battery.power_plugged:
        return f"on battery, {full}{', nearly empty' if battery.percent < _LOW else ''}"
    slow = _known(CHARGES)
    charges = {True: ", charging", False: ", not charging", None: ""}[slow.charges if slow is not None else None]
    return f"plugged in, battery {full}{charges}"


def warmth() -> "_mac_heat.Heat | None":
    """How warm it is, unless that was read more than two minutes ago."""
    heat = _heat
    return heat if heat is not None and _mac_heat.clock() - heat.at < CHARGES else None


def in_a_line(now: float | None = None) -> str:
    """What of it changes, for the line every turn hears: since when it runs and is awake, its power and its heat."""
    now = time.time() if now is None else now
    said, began = list[str](), started()
    if began is not None and began <= now:
        said.append(f"on for {span(now - began)}")
    if (woke := slept(began, now)) is not None:
        # After a row of short wakes macOS knows only the last few seconds of a night; in a line nobody explains that.
        whole = f" after {span(woke[1])} of sleep" if woke[1] is not None and woke[1] >= _MINUTE else ""
        said.append(f"awake for {span(now - woke[0])}{whole}")
    heat = warmth()
    warm = _mac_heat.in_a_line(heat, fahrenheit=bool(_fahrenheit)) if heat is not None else ""
    return "; ".join([*said, *filter(None, [power(), warm])])


def system() -> str:
    """The name of the system, its version and its build: macOS 27.2.1 (26B131)."""
    if str(sys.platform) != "darwin":
        return " ".join(filter(None, (platform.system(), platform.release())))
    build = _kernel_says("kern.osversion").rstrip(b"\0").decode("ascii", "ignore")
    return f"macOS {platform.mac_ver()[0]}{f' ({build})' if build else ''}"


def all_of_it(now: datetime) -> dict[str, str]:
    """Everything hz knows of it now, each in a few words, for whoever looks it up; what isn't known is missing."""
    import psutil  # noqa: PLC0415 - as above

    at, began, slow = now.timestamp(), started(), _known(CHARGES)
    said = {"system": system()}
    if began is not None and began <= at:
        said["running"] = f"{span(at - began)}, started {_at(began)}"
        woke = slept(began, at)
        if woke is not None:
            asleep = f"; that sleep took {span(woke[1])}, and short wakes at night count" if woke[1] else ""
            said["awake"] = f"{span(at - woke[0])}, since {_at(woke[0])}{asleep}"
        elif sys.platform == "darwin" and _kernel_says("kern.waketime") == bytes(_TIME):
            said["awake"] = "has not slept since it was started"
    said["power"] = power()
    if (heat := warmth()) is not None:
        said |= _mac_heat.all_of_it(heat, fahrenheit=bool(_fahrenheit))
    with contextlib.suppress(OSError, RuntimeError, AttributeError):
        memory = psutil.virtual_memory()
        said["memory"] = f"{memory.available / _GIB:.0f} of {memory.total / _GIB:.0f} GB free"
    with contextlib.suppress(OSError):
        disk = shutil.disk_usage("/")
        said["disk"] = f"{disk.free / _GB:.0f} of {disk.total / _GB:.0f} GB free"
    if slow is not None:
        said["network"], said["language"] = slow.network, slow.language
        if slow.screens is not None:
            said["screens"] = str(slow.screens) if slow.screens else "none"
    said["time_zone"] = zone_name()
    return {what: text for what, text in said.items() if text}


def _at(moment: float) -> str:
    return f"{datetime.fromtimestamp(moment).astimezone():%a %Y-%m-%d %H:%M}"


# In the background ------------------------------------------------------------------------------------------------


def _known(most: float) -> Slow | None:
    slow = _slow
    return slow if slow is not None and time.monotonic() - slow.at < most else None


def look_ahead(wait: float = 0.0) -> None:
    """Have the slow facts read again when they aren't fresh, in the background; this never raises.

    `wait`: how many seconds this one can spare for them. An answer spares none, but for the moment it takes to read how
    warm it is when nobody knows that yet: otherwise the first answer after a pause would often go without it.
    """
    warm = _heat is not None and _mac_heat.clock() - _heat.at < FRESH  # counts sleep too, so a Mac that woke is asked
    if str(sys.platform) != "darwin" or (warm and _known(FRESH) is not None) or not _reading.acquire(blocking=False):
        return
    look = threading.Thread(target=_look, name="heinzel-this-mac", daemon=True)
    try:
        look.start()
    except RuntimeError:  # the process ends, and starts no thread any more
        _reading.release()
        return
    if wait := wait or (_MOMENT if warmth() is None else 0.0):
        look.join(wait)


def _look() -> None:
    global _slow, _heat, _fahrenheit  # noqa: PLW0603 - one Mac, so one of it
    try:
        _heat = _sensors().read()  # first, for an answer may wait for it, and the programs below take their time
        import psutil  # noqa: F401, PLC0415 - loaded here, so that no answer waits for it # pyright: ignore[reportUnusedImport]

        if _fahrenheit is None:  # until this is known, degrees are told in °C, and the line says so
            _fahrenheit = _reads_fahrenheit()
        before = _slow
        _slow = read_slow(before)  # these take a few hundredths of a second, so the turn that begins now has them
        if before is None or time.monotonic() - before.screens_at > STAYS:
            _slow = Slow(_slow.at, _slow.charges, _slow.network, _slow.language, _screens(), time.monotonic())
            _fahrenheit = _reads_fahrenheit()
    except Exception as exc:  # noqa: BLE001 - it then knows less of its Mac; the talk goes on
        log_event(logger, "heinzel.this_mac.unread", level=logging.WARNING, error=broke(exc))
    finally:
        _reading.release()


def read_slow(before: Slow | None = None) -> Slow:
    """What the programs of macOS say; the screens stay as they were counted `before`."""
    return Slow(
        time.monotonic(),
        _part(_charges),
        _part(_network) or "",
        _part(_language) or "",
        before.screens if before is not None else None,
        before.screens_at if before is not None else 0.0,
    )


def _part[T](read: Callable[[], T]) -> T | None:
    try:
        return read()
    except (OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError):
        return None


def _says(*command: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed commands of macOS
        command, check=True, capture_output=True, text=True, timeout=10
    ).stdout


def _charges() -> bool | None:
    said = _says("/usr/bin/pmset", "-g", "batt")
    if re.search(r";\s*(discharging|AC attached; not charging|not charging|charged|finishing charge)", said):
        return "finishing charge" in said
    return True if re.search(r";\s*charging", said) else None


def _network() -> str:
    """How it reaches the net, by the first way macOS takes itself; a tunnel goes over one of them and is none."""
    ways = re.search(r"^Network interfaces:(.*)$", _says("/usr/sbin/scutil", "--nwi"), re.MULTILINE)
    used = [each for each in (ways[1].split() if ways else []) if each.startswith("en")]
    if not used:
        return "" if ways and ways[1].strip() else "none"
    ports = re.findall(r"Hardware Port: (.+)\nDevice: (\S+)", _says("/usr/sbin/networksetup", "-listallhardwareports"))
    port = next((name for name, device in ports if device == used[0]), "")
    if port == "Wi-Fi":
        return "Wi-Fi"
    return "cable" if "Ethernet" in port or "LAN" in port else ""


def _language() -> str:
    return _says("/usr/bin/defaults", "read", "-g", "AppleLocale").strip()


@lru_cache(maxsize=1)
def _sensors() -> "_mac_heat.Sensors":
    """The one that reads how warm it is: it remembers which sensors this Mac has."""
    return _mac_heat.Sensors()


def _reads_fahrenheit() -> bool:
    """Whether its person reads degrees in Fahrenheit: as they chose it in System Settings, or as their region does."""
    if chosen := _part(lambda: _says("/usr/bin/defaults", "read", "-g", "AppleTemperatureUnit").strip()):
        return chosen == "Fahrenheit"
    return _region(_part(_language) or "") in _FAHRENHEIT


def _region(locale: str) -> str:
    """The region of a language as macOS writes it: `en_US`, and `en_US@rg=dezzzz` for English in Germany."""
    told = re.search(r"[@;]rg=([a-z]{2})", locale, re.IGNORECASE) or re.search(r"[_-]([A-Z]{2})(?![A-Za-z])", locale)
    return told[1].upper() if told else ""


def _screens() -> int | None:
    """How many screens are on; None when macOS doesn't say."""

    def count() -> int:
        cards: list[dict[str, Any]] = json.loads(_says("/usr/sbin/system_profiler", "-json", "SPDisplaysDataType"))[
            "SPDisplaysDataType"
        ]
        found = [screen for card in cards for screen in card.get("spdisplays_ndrvs", ())]
        return sum(screen.get("spdisplays_online") == "spdisplays_yes" for screen in found)

    return _part(count)


__all__ = [
    "UNHURRIED",
    "Slow",
    "all_of_it",
    "in_a_line",
    "look_ahead",
    "power",
    "read_slow",
    "slept",
    "span",
    "started",
    "system",
    "warmth",
]
