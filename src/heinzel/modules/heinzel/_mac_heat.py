"""How warm the Mac is that a Heinzel runs on: its processor, its graphics, its fans, and whether macOS slows it.

Apple writes down no way to ask this without being an administrator. The chip that watches over a Mac (the SMC) answers
any program, and Stats and macmon, both open source, read it the same way. Here it is only ever asked to read.

**The temperature of the processor is the mean of the sensors at its cores**, on every chip, with the hottest of them
beside it; that of the graphics is the mean of theirs. Which sensors these are differs by chip, and only the chips below
are known: on any other, on an Intel Mac, in a virtual machine and on Linux there is no temperature, and no guess.

A number alone doesn't say whether a Mac is too warm: Apple's chips are at 80 to 100 °C at work, and that is fine. So
macOS is asked as well whether it holds the Mac back for heat. Three ways were compared on a hot MacBook Air: `pmset -g
therm` said "no warning", `ProcessInfo.thermalState` said "fair", the second of its four words, and the level that macOS
publishes for all programs said 2 of 4. That one counts, for the clock of the fast cores went with it: about 4.1 GHz at
level 0, 3.7 to 4.1 at level 1, and 2.5 to 3.7 at level 2.

Nothing here is imported but Python's own library, and nothing here raises: whatever fails is not known.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import ctypes
import math
import platform
import re
import struct
import sys
import time
from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final

_CORES: Final[Mapping[str, str]] = {
    "M1": "Tp09 Tp0T Tp01 Tp05 Tp0D Tp0H Tp0L Tp0P Tp0X Tp0b",
    "M2": "Tp1h Tp1t Tp1p Tp1l Tp01 Tp05 Tp09 Tp0D Tp0X Tp0b Tp0f Tp0j",
    "M3": "Te05 Te0L Te0P Te0S Tf04 Tf09 Tf0A Tf0B Tf0D Tf0E Tf44 Tf49 Tf4A Tf4B Tf4D Tf4E",
    "M4": "Te05 Te0S Te09 Te0H Tp01 Tp05 Tp09 Tp0D Tp0V Tp0Y Tp0b Tp0e",
    "M5": "Tp00 Tp04 Tp08 Tp0C Tp0G Tp0K Tp0O Tp0R Tp0U Tp0X Tp0a Tp0d Tp0g Tp0j Tp0m Tp0p Tp0u Tp0y "
    "Te04 Te08 Te0C Te0R",
    "M6": "Tp0j Tp0g Tp09 Tp07 Tp0m Tp0L Tp0I Tp0d Tp0E Tp0G Tp0b Tp05 Te07 Te08 Te09 Te0c Te0h Te0i",
    "A18 Pro": "Te05 Te0S Tp05 Tp0D",
}
"""The sensors at the cores of the processor, by chip; a smaller one of the same kind lacks some of them.

The names are those in the public table of Stats (Modules/Sensors/values.swift, https://github.com/exelban/stats, MIT
License, Copyright (c) 2019 Serhiy Mytrovtsiy); no code of it is here. The four `Te` of the M5 are not in it: macmon
takes every `Te` for the processor, and on an M5 they rise with its work. M4, M5 and M5 Pro were looked at on real Macs.
"""
_GRAPHICS: Final[Mapping[str, str]] = {
    "M1": "Tg05 Tg0D Tg0L Tg0T",
    "M2": "Tg0f Tg0j",
    "M3": "Tf14 Tf18 Tf19 Tf1A Tf24 Tf28 Tf29 Tf2A",
    "M4": "Tg0G Tg0H Tg0K Tg0L Tg0d Tg0e Tg0j Tg0k",
    "M4 Pro": "Tg1U Tg1k Tg0K Tg0L Tg0d Tg0e Tg0j Tg0k",
    "M4 Max": "Tg1U Tg1k Tg0K Tg0L Tg0d Tg0e Tg0j Tg0k",
    "M5": "Tg0U Tg0X Tg0d Tg0g Tg0j Tg1Y Tg1c Tg1g",
    "M6": "Tg1e Tg0d Tg0c Tg0b Tg1c Tg1d Tg07 Tg1f Tg09 Tg0a Tg1g Tg1h",
    "A18 Pro": "Tg05 Tg0D Tg0L Tg0e",
}
"""The same for the graphics."""
_CHIP: Final = re.compile(r"Apple ((M\d+)(?: (?:Pro|Max|Ultra))?|A18 Pro)")
_LEAST, _MOST = 10.0, 130.0
"""Between these a sensor is believed. One whose part sleeps says nothing, or a few degrees."""
_STUCK: Final = 3
"""At so many readings in a row with the very same number a sensor no longer counts: a real one never stands still."""
_APART: Final = 20.0
"""Seconds between two readings that count for this: within a moment a real one may well say the same."""
_FASTEST: Final = 20_000
_MANY_FANS: Final = 8
_WARM: Final = 80
"""From here a person might worry, so the line says that it is fine when it is."""
_FINE: Final = 100

_READ, _KIND = 5, 9
"""The only two things the chip is ever asked: what a key holds, and of which kind it is."""
_ANSWERS: Final = 2
"""The one entry of its driver for all of it."""
_NO_SUCH_KEY: Final = 132
_LEVELS: Final = b"com.apple.system.thermalpressurelevel"
"""What macOS tells every program of its heat: OSThermalNotification.h, from 0 (all is well) to 4."""
_HELD_BACK: Final = {
    0: "macOS doesn't slow it for heat",
    1: "macOS calls it warm and may slow it a bit",
    2: "macOS slows it for heat",
    3: "macOS slows it a lot for heat",
    4: "macOS slows it a lot for heat",
}


@dataclass(frozen=True, slots=True)
class Fan:
    """How fast a fan turns, in turns per minute, and the most it can."""

    rpm: float
    most: float | None = None


@dataclass(frozen=True, slots=True)
class Heat:
    """What was read, and when. None is what isn't known."""

    at: float
    processor: float | None = None
    """In °C, the mean of the sensors at its cores."""
    hottest: float | None = None
    graphics: float | None = None
    fans: tuple[Fan, ...] | None = None
    """Empty for a Mac that is known to have none."""
    level: int | None = None
    """How much macOS holds it back for heat, from 0 to 4."""


def clock() -> float:
    """Seconds that also pass while the Mac sleeps, which Python's own `monotonic` doesn't count on macOS.

    `CLOCK_MONOTONIC` counts them too, but macOS sets it right as it goes: after two days it was five seconds behind.
    """
    return time.clock_gettime(time.CLOCK_MONOTONIC_RAW)


type _Library = Any
"""A library of macOS: it has no types of its own."""


# The chip that knows ----------------------------------------------------------------------------------------------


class _Version(ctypes.Structure):
    _fields_ = (("numbers", ctypes.c_uint8 * 4), ("release", ctypes.c_uint16))


class _Limits(ctypes.Structure):
    _fields_ = (
        ("version", ctypes.c_uint16),
        ("length", ctypes.c_uint16),
        ("processor", ctypes.c_uint32),
        ("graphics", ctypes.c_uint32),
        ("memory", ctypes.c_uint32),
    )


class _Kind(ctypes.Structure):
    _fields_ = (("size", ctypes.c_uint32), ("name", ctypes.c_uint32), ("more", ctypes.c_uint8))


class Message(ctypes.Structure):
    """What goes to its driver and what comes back, 80 bytes both ways; the driver refuses any other length."""

    _fields_ = (
        ("key", ctypes.c_uint32),
        ("version", _Version),
        ("limits", _Limits),
        ("kind", _Kind),
        ("result", ctypes.c_uint8),
        ("status", ctypes.c_uint8),
        ("wanted", ctypes.c_uint8),
        ("number", ctypes.c_uint32),
        ("holds", ctypes.c_uint8 * 32),
    )


@lru_cache(maxsize=1)
def _iokit() -> _Library:
    """The library that reaches the driver, loaded once."""
    io = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    port, a_message = ctypes.c_uint32, ctypes.POINTER(Message)
    io.IOServiceMatching.argtypes, io.IOServiceMatching.restype = [ctypes.c_char_p], ctypes.c_void_p
    io.IOServiceGetMatchingService.argtypes, io.IOServiceGetMatchingService.restype = [port, ctypes.c_void_p], port
    io.IOServiceOpen.argtypes = [port, port, ctypes.c_uint32, ctypes.POINTER(port)]
    io.IOServiceClose.argtypes = io.IOObjectRelease.argtypes = [port]
    io.IOConnectCallStructMethod.argtypes = [
        port,
        ctypes.c_uint32,
        a_message,
        ctypes.c_size_t,
        a_message,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    return io


@lru_cache(maxsize=1)
def _system() -> _Library:
    """The library every program of macOS has."""
    return ctypes.CDLL(None)


@contextmanager
def _open(io: _Library, system: _Library) -> Generator[int | None]:
    """Hold a connection to the driver, and close it again whatever happens.

    Yields:
        The connection; None where there is no such driver, or it refuses.
    """
    wanted = io.IOServiceMatching(b"AppleSMC")  # the next call takes it over and frees it
    driver = io.IOServiceGetMatchingService(0, wanted) if wanted else 0
    if not driver:
        yield None
        return
    way = ctypes.c_uint32()
    try:
        opened = io.IOServiceOpen(driver, system.mach_task_self(), 0, ctypes.byref(way)) == 0
    finally:
        io.IOObjectRelease(driver)
    if not opened:
        yield None
        return
    try:
        yield way.value
    finally:
        io.IOServiceClose(way)


def _ask(io: _Library, way: int, wanted: int, key: str, size: int = 0) -> Message | None:
    """The chip's answer; None when its driver refuses.

    Raises:
        ValueError: If it is asked for anything else than to read, so nothing that would change something is ever sent.
    """
    if wanted not in {_READ, _KIND}:
        msg = "The chip that watches over a Mac is only ever read"
        raise ValueError(msg)
    asked, said, length = Message(), Message(), ctypes.c_size_t(ctypes.sizeof(Message))
    asked.key, asked.wanted, asked.kind.size = int.from_bytes(key.encode("ascii"), "big"), wanted, size
    done = io.IOConnectCallStructMethod(
        way, _ANSWERS, ctypes.byref(asked), ctypes.sizeof(Message), ctypes.byref(said), ctypes.byref(length)
    )
    return said if done == 0 and length.value == ctypes.sizeof(Message) else None


class Sensors:
    """What is read again and again: it keeps which keys this Mac has, and which of them stand still."""

    def __init__(self) -> None:
        """Nothing is asked yet."""
        self._kinds: dict[str, tuple[bytes, int] | None] = {}
        self._before: dict[str, tuple[float, int, float]] = {}
        """What each sensor said last, how many times in a row, and when that was counted."""

    def read(self) -> Heat:
        """How warm it is now. It takes a few thousandths of a second, and what can't be read is not known."""
        now = clock()
        if str(sys.platform) != "darwin" or platform.machine() != "arm64":
            return Heat(now)
        try:
            return self._read(_iokit(), _system(), now)
        except (OSError, ValueError, AttributeError, TypeError, ArithmeticError, struct.error, ctypes.ArgumentError):
            return Heat(now)

    def _read(self, io: _Library, system: _Library, now: float) -> Heat:
        whole, kind = _chip(system)
        with _open(io, system) as way:
            if way is None:  # a virtual machine: what macOS says of heat there is nobody's
                return Heat(now)
            cores = self._degrees(io, way, _CORES.get(whole) or _CORES.get(kind, ""), now)
            graphics = self._degrees(io, way, _GRAPHICS.get(whole) or _GRAPHICS.get(kind, ""), now)
            fans = self._fans(io, way)
        return Heat(now, _mean(cores), max(cores, default=None), _mean(graphics), fans, _level(system))

    def _number(self, io: _Library, way: int, key: str) -> float | None:
        """What a key holds; None where there is no such key, or it holds something else than a number."""
        if key not in self._kinds:
            said = _ask(io, way, _KIND, key)
            if said is None or said.result not in {0, _NO_SUCH_KEY}:
                return None  # it may know it the next time
            name = int(said.kind.name).to_bytes(4, "big")
            self._kinds[key] = (name, int(said.kind.size)) if said.result == 0 else None
        kind = self._kinds[key]
        if kind is None or kind not in {(b"flt ", 4), (b"ui8 ", 1)}:
            return None
        said = _ask(io, way, _READ, key, kind[1])
        if said is None or said.result != 0:
            return None
        held = bytes(said.holds[: kind[1]])
        number = float(held[0]) if len(held) == 1 else float(struct.unpack("<f", held)[0])
        return number if math.isfinite(number) else None

    def _degrees(self, io: _Library, way: int, keys: str, now: float) -> list[float]:
        """What the sensors say that can be believed."""
        found = list[float]()
        for key in keys.split():
            if (said := self._number(io, way, key)) is None:
                continue
            before, times, at = self._before.get(key, (None, 0, now))
            if said != before:
                self._before[key] = said, (times := 1), now
            elif now - at >= _APART:
                self._before[key] = said, (times := times + 1), now
            if _LEAST < said < _MOST and times < _STUCK:
                found.append(said)
        return found

    def _fans(self, io: _Library, way: int) -> tuple[Fan, ...] | None:
        """Its fans; none when the chip says so, or knows neither how many there are nor the first of them."""
        many = self._number(io, way, "FNum")
        if many is None:
            first = self._number(io, way, "F0Ac")
            return () if first is None and all(self._kinds.get(key, "") is None for key in ("FNum", "F0Ac")) else None
        fans = list[Fan]()
        for each in range(min(int(many), _MANY_FANS)):
            rpm, most = self._number(io, way, f"F{each}Ac"), self._number(io, way, f"F{each}Mx")
            if rpm is None or not 0 <= rpm <= _FASTEST:
                return None
            fans.append(Fan(rpm, most if most is not None and 0 < most <= _FASTEST else None))
        return tuple(fans)


def _mean(said: Iterable[float]) -> float | None:
    each = list(said)
    return sum(each) / len(each) if each else None


def _chip(system: _Library) -> tuple[str, str]:
    """The chip and its family, `M5 Pro` and `M5`; both empty for one that isn't known, or isn't real."""
    room, size = ctypes.create_string_buffer(64), ctypes.c_size_t(64)
    if system.sysctlbyname(b"machdep.cpu.brand_string", room, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
        return "", ""
    found = _CHIP.fullmatch(room.value.decode("ascii", "ignore").strip())
    return (found[1], found[2] or found[1]) if found else ("", "")


def _level(system: _Library) -> int | None:
    """How much macOS holds the Mac back for heat; None when it doesn't say, or says what nobody knows."""
    mine, level = ctypes.c_int(), ctypes.c_uint64()
    if system.notify_register_check(_LEVELS, ctypes.byref(mine)) != 0:
        return None
    try:
        said = system.notify_get_state(mine, ctypes.byref(level)) == 0
    finally:
        system.notify_cancel(mine)
    return level.value if said and level.value in _HELD_BACK else None


# In words -----------------------------------------------------------------------------------------------------------


def _degrees(celsius: float, *, fahrenheit: bool) -> str:
    return f"{celsius * 9 / 5 + 32:.0f} °F" if fahrenheit else f"{celsius:.0f} °C"


def _turns(fan: Fan) -> tuple[int, str]:
    """Its speed to the nearest ten, and which part of the most that is; the part is empty when nobody knows it."""
    rpm = round(fan.rpm / 10) * 10
    return rpm, f"{min(100.0, 100 * fan.rpm / fan.most):.0f}%" if fan.most else ""


def in_a_line(heat: Heat, *, fahrenheit: bool = False) -> str:
    """What every turn hears: processor 62 °C, graphics 55 °C, fan 1,360 rpm (28%). Empty when nothing is known."""
    said = list[str]()
    if heat.processor is not None:
        said.append(f"processor {_degrees(heat.processor, fahrenheit=fahrenheit)}")
    if heat.graphics is not None:
        said.append(f"graphics {_degrees(heat.graphics, fahrenheit=fahrenheit)}")
    if heat.fans is not None:
        name = "fan" if len(heat.fans) == 1 else "each fan"
        turning = [_turns(fan) for fan in heat.fans]
        if not turning:
            said.append("no fan")
        elif not any(rpm for rpm, _ in turning):
            said.append(f"{name} stands still")
        else:
            each = [f"{rpm:,} rpm{f' ({part})' if part else ''}" if rpm else "one still" for rpm, part in turning]
            said.append(f"{'fan' if len(each) == 1 else 'fans'} {' and '.join(each)}")
    if heat.level:
        said.append(_HELD_BACK[heat.level])
    elif heat.level == 0 and heat.processor is not None and heat.processor >= _WARM:
        said.append(f"which is fine: {_HELD_BACK[0]}")
    return ", ".join(said)


def all_of_it(heat: Heat, *, fahrenheit: bool = False) -> dict[str, str]:
    """All of it, each in plain words; what isn't known is missing."""
    said = dict[str, str]()
    if heat.processor is not None and heat.hottest is not None:
        mean, most = (_degrees(each, fahrenheit=fahrenheit) for each in (heat.processor, heat.hottest))
        said["processor"] = f"{mean} on average over its cores, the hottest {most}"
    if heat.graphics is not None:
        said["graphics"] = _degrees(heat.graphics, fahrenheit=fahrenheit)
    if heat.fans is not None:
        said["fan"] = "; ".join(map(_fan_in_words, heat.fans)) or "no fan"
    if heat.level is not None:
        said["heat"] = _HELD_BACK[heat.level]
        if heat.level == 0 and heat.processor is not None:
            low = _degrees(_WARM, fahrenheit=fahrenheit).split()[0]
            high = _degrees(_FINE, fahrenheit=fahrenheit)
            said["heat"] += (
                f"; at work an Apple chip is at {low} to {high}, a single core a bit above, and that is fine"
            )
    return said


def _fan_in_words(fan: Fan) -> str:
    rpm, part = _turns(fan)
    most = f"{fan.most:,.0f} rpm" if fan.most else ""
    if not rpm:
        return f"stands still{f', at most {most}' if most else ''}"
    return f"{rpm:,} rpm{f', {part} of its most ({most})' if part else ''}"


__all__ = ["Fan", "Heat", "Sensors", "all_of_it", "clock", "in_a_line"]
