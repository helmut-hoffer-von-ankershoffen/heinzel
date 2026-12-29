"""How warm a Heinzel's Mac is: true numbers or none, told where the changing facts are, and never a chip written to."""

import ast
import asyncio
import ctypes
import inspect
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.modules.heinzel import _mac_heat, _senses, _this_mac, _turn_ahead
from heinzel.modules.heinzel._mac_heat import Fan, Heat, Message, Sensors
from heinzel.modules.heinzel._runs_on import RunsOn, line_of
from heinzel.modules.heinzel._this_mac import Slow

pytestmark = pytest.mark.unit

LOOK = _this_mac._look  # the real one: conftest puts another in its place, so that no test asks this machine
M4 = {key: 60.0 + at for at, key in enumerate(_mac_heat._CORES["M4"].split())}  # 60 to 71, on average 65.5
COOL = dict.fromkeys(_mac_heat._GRAPHICS["M4"].split(), 50.0)
FAN = {"FNum": 1, "F0Ac": 1359.0, "F0Mx": 4900.0}


class Mac:
    """A made-up Mac: both libraries of macOS that are asked, with a chip that says what the test wants."""

    def __init__(self, chip="Apple M4", level=0, **keys) -> None:
        self.chip, self.level, self.keys = chip, level, keys
        self.asked: list[tuple[int, str]] = []
        self.open = self.opened = self.held = self.listening = 0
        self.there, self.lets_in, self.answers, self.length = True, True, 0, ctypes.sizeof(Message)

    # The driver
    def mach_task_self(self):
        return 1

    def IOServiceMatching(self, _name):  # noqa: N802 - macOS's own name
        return 7

    def IOServiceGetMatchingService(self, _port, _wanted):  # noqa: N802 - macOS's own name
        self.held += self.there
        return 5 if self.there else 0

    def IOObjectRelease(self, _driver):  # noqa: N802 - macOS's own name
        self.held -= 1

    def IOServiceOpen(self, _driver, _me, _kind, way):  # noqa: N802 - macOS's own name
        if self.lets_in:
            way._obj.value = 9
            self.open += 1
            self.opened += 1
            return 0
        return -536870207  # not permitted

    def IOServiceClose(self, _way):  # noqa: N802 - macOS's own name
        self.open -= 1

    def IOConnectCallStructMethod(self, _way, entry, asked, _size, said, length):  # noqa: N802 - macOS's own name
        asked, said = asked._obj, said._obj
        key = asked.key.to_bytes(4, "big").decode()
        self.asked.append((asked.wanted, key))
        length._obj.value = self.length
        assert entry == 2
        if self.answers:
            return self.answers
        if key not in self.keys:
            said.result = 132
            return 0
        value = self.keys[key]
        kind, held = (b"ui8 ", bytes([value])) if key == "FNum" else (b"flt ", struct.pack("<f", value))
        said.kind.size, said.kind.name = len(held), int.from_bytes(kind, "big")
        if asked.wanted == 5:
            said.holds[: len(held)] = list(held)
        return 0

    # The rest of macOS
    def sysctlbyname(self, _name, room, _size, _new, _length):
        room.value = self.chip.encode()
        return 0

    def notify_register_check(self, _name, _mine):
        self.listening += 1
        return 0

    def notify_get_state(self, _mine, level):
        level._obj.value = self.level
        return 0

    def notify_cancel(self, _mine):
        self.listening -= 1


@pytest.fixture
def on(monkeypatch):
    """Run on that Mac."""

    def use(mac):
        monkeypatch.setattr(_mac_heat.sys, "platform", "darwin")
        monkeypatch.setattr(_mac_heat.platform, "machine", lambda: "arm64")
        monkeypatch.setattr(_mac_heat, "_iokit", lambda: mac)
        monkeypatch.setattr(_mac_heat, "_system", lambda: mac)
        return mac

    return use


@pytest.fixture
def passing(monkeypatch):
    """The clock, which the test moves."""
    now = [1000.0]
    monkeypatch.setattr(_mac_heat, "clock", lambda: now[0])
    return now


# True numbers -------------------------------------------------------------------------------------------------------


def test_the_temperature_is_the_mean_of_the_cores_with_the_hottest_beside_it(on):
    on(Mac(**M4, **COOL, **FAN))
    heat = Sensors().read()
    assert (heat.processor, heat.hottest, heat.graphics) == (65.5, 71.0, 50.0)
    assert heat.fans == (Fan(1359.0, 4900.0),)
    assert heat.level == 0


@pytest.mark.parametrize("nonsense", [-22.2, 0.0, 3.5, 130.5, 9999.0, float("nan"), float("inf")])
def test_a_sensor_that_says_nonsense_never_counts(on, nonsense):
    on(Mac(Tp01=nonsense, Tp05=70.0, Te05=60.0, Tg0G=nonsense))
    heat = Sensors().read()
    assert (heat.processor, heat.hottest, heat.graphics) == (65.0, 70.0, None)


def test_a_sensor_that_stands_still_counts_no_longer_until_it_moves_again(on, passing):
    mac, sensors = on(Mac(Tp01=51.8, Tp05=70.0)), Sensors()
    told = []
    for turn in range(5):
        mac.keys["Tp05"] = 70.0 + turn
        told.append(sensors.read().processor)
        passing[0] += 30
    assert told == pytest.approx([60.9, 61.4, 72.0, 73.0, 74.0], abs=0.01)
    mac.keys["Tp01"] = 52.0
    assert sensors.read().processor == pytest.approx(63.0)


def test_the_same_number_twice_within_a_moment_is_no_sign_of_a_stuck_sensor(on, passing):
    on(Mac(Tp01=60.0))
    sensors = Sensors()
    assert [sensors.read().processor for _ in range(10)] == [60.0] * 10


@pytest.mark.parametrize(
    "chip", ["Apple M99", "Apple M4 Extreme", "Apple M4 (Virtual)", "Apple A18", "Intel(R) Core(TM) i7"]
)
def test_an_unknown_chip_has_no_temperature_and_no_guess_but_still_its_fan(on, chip):
    on(Mac(chip, **M4, **COOL, **FAN))
    heat = Sensors().read()
    assert (heat.processor, heat.hottest, heat.graphics) == (None, None, None)
    assert heat.fans == (Fan(1359.0, 4900.0),)


def test_a_chip_of_a_known_family_has_its_own_graphics(on):
    on(Mac("Apple M4 Pro", Tg0G=20.0, Tg1U=60.0, Tp01=70.0))
    assert (Sensors().read().graphics, Sensors().read().processor) == (60.0, 70.0)


@pytest.mark.parametrize(("system", "machine"), [("linux", "aarch64"), ("darwin", "x86_64"), ("win32", "arm64")])
def test_nobody_is_asked_on_linux_or_an_intel_mac(on, monkeypatch, system, machine):
    mac = on(Mac(**M4, **FAN))
    monkeypatch.setattr(_mac_heat.sys, "platform", system)
    monkeypatch.setattr(_mac_heat.platform, "machine", lambda: machine)
    heat = Sensors().read()
    assert heat == Heat(heat.at)
    assert not mac.asked


def test_a_virtual_machine_has_no_such_chip_and_says_nothing_of_heat(on):
    mac = on(Mac(**M4))
    mac.there = False
    heat = Sensors().read()
    assert heat == Heat(heat.at)
    assert (mac.opened, mac.held, mac.listening) == (0, 0, 0)


def test_no_fan_is_said_only_when_the_chip_says_so(on):
    on(Mac(**M4))  # it knows neither how many there are nor the first one: a MacBook Air
    assert Sensors().read().fans == ()
    on(Mac(**M4, FNum=0))
    assert Sensors().read().fans == ()
    on(Mac(**M4, F0Ac=1200.0))  # one turns, and nobody says how many there are
    assert Sensors().read().fans is None
    refusing = on(Mac(**M4))
    refusing.answers = -536870206
    assert Sensors().read().fans is None


@pytest.mark.parametrize("rpm", [-5.0, 60000.0, float("nan")])
def test_a_fan_that_says_nonsense_is_not_known(on, rpm):
    on(Mac(**M4, FNum=1, F0Ac=rpm, F0Mx=4900.0))
    assert Sensors().read().fans is None


def test_a_level_nobody_knows_is_not_told(on):
    on(Mac(level=77, **M4))
    assert Sensors().read().level is None


# In words -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("heat", "said"),
    [
        (Heat(0, 62.3, 70.0, 55.4, (Fan(1359, 4900),), 0), "processor 62 °C, graphics 55 °C, fan 1,360 rpm (28%)"),
        (Heat(0, 62.3, 70.0, 55.4, (), 0), "processor 62 °C, graphics 55 °C, no fan"),
        (Heat(0, 41.0, 44.0, None, (Fan(0.0, 4900),), 0), "processor 41 °C, fan stands still"),
        (Heat(0, fans=(Fan(1200),)), "fan 1,200 rpm"),
        (Heat(0, fans=(Fan(0, 5000), Fan(0, 5000))), "each fan stands still"),
        (Heat(0, fans=(Fan(2000, 5000), Fan(2500, 5000))), "fans 2,000 rpm (40%) and 2,500 rpm (50%)"),
        (Heat(0, 92.0, 97.0, None, None, 0), "processor 92 °C, which is fine: macOS doesn't slow it for heat"),
        (Heat(0, 92.0, 97.0, None, None, None), "processor 92 °C"),
        (Heat(0, 92.0, 97.0, None, (), 2), "processor 92 °C, no fan, macOS slows it for heat"),
        (Heat(0), ""),
    ],
)
def test_the_line_says_it_in_a_few_words(heat, said):
    assert _mac_heat.in_a_line(heat) == said


def test_all_of_it_says_what_the_numbers_mean_in_the_degrees_its_person_reads():
    heat = Heat(0, 62.3, 70.6, 55.4, (Fan(1359, 4900),), 0)
    assert _mac_heat.all_of_it(heat) == {
        "processor": "62 °C on average over its cores, the hottest 71 °C",
        "graphics": "55 °C",
        "fan": "1,360 rpm, 28% of its most (4,900 rpm)",
        "heat": "macOS doesn't slow it for heat; at work an Apple chip is at 80 to 100 °C, a single core a bit above, "
        "and that is fine",
    }
    told = _mac_heat.all_of_it(heat, fahrenheit=True)
    assert told["processor"] == "144 °F on average over its cores, the hottest 159 °F"
    assert "176 to 212 °F" in told["heat"]
    assert _mac_heat.in_a_line(heat, fahrenheit=True).startswith("processor 144 °F, graphics 132 °F")
    assert _mac_heat.all_of_it(Heat(0, fans=())) == {"fan": "no fan"}
    assert _mac_heat.all_of_it(Heat(0, fans=(Fan(0.0, 4900),))) == {"fan": "stands still, at most 4,900 rpm"}
    assert _mac_heat.all_of_it(Heat(0, 99.0, 99.0, level=2))["heat"] == "macOS slows it for heat"
    assert _mac_heat.all_of_it(Heat(0)) == {}


@pytest.mark.parametrize(
    ("chosen", "locale", "fahrenheit"),
    [
        ("", "en_US", True),
        ("", "en_US@rg=dezzzz", False),
        ("", "de_DE@rg=uszzzz", True),
        ("", "en_DE", False),
        ("", "zh-Hans_US", True),
        ("", "", False),
        ("Celsius", "en_US", False),
        ("Fahrenheit", "de_DE", True),
    ],
)
def test_the_degrees_are_those_the_person_chose_or_their_region_uses(monkeypatch, chosen, locale, fahrenheit):
    def says(*command):
        if command[-1] == "AppleTemperatureUnit":
            if not chosen:
                raise OSError
            return f"{chosen}\n"
        return f"{locale}\n"

    monkeypatch.setattr(_this_mac, "_says", says)
    assert _this_mac._reads_fahrenheit() is fahrenheit


# In the environment -------------------------------------------------------------------------------------------------


@pytest.fixture
def warm(monkeypatch):
    """A Mac on which nothing but its warmth is known."""
    monkeypatch.setattr(_this_mac, "started", lambda: None)
    monkeypatch.setattr(_this_mac, "_moment", lambda _name: None)
    monkeypatch.setattr(_this_mac, "power", lambda: "plugged in, battery 80%")

    def tell(heat, *, fahrenheit=None):
        monkeypatch.setattr(_this_mac, "_heat", heat)
        monkeypatch.setattr(_this_mac, "_fahrenheit", fahrenheit)

    return tell


def test_the_changing_line_of_a_turn_tells_it_behind_the_power(warm):
    warm(Heat(_mac_heat.clock(), 62.3, 70.0, 55.4, (Fan(1359, 4900),), 0))
    line = line_of(RunsOn(model="acme-1"))
    assert line.endswith("Your Mac: plugged in, battery 80%; processor 62 °C, graphics 55 °C, fan 1,360 rpm (28%).")


def test_what_it_looks_up_has_all_of_it_and_no_line_that_stays_does(warm):
    warm(Heat(_mac_heat.clock(), 62.3, 70.0, 55.4, (), 0), fahrenheit=True)
    told = _this_mac.all_of_it(datetime.now().astimezone())
    assert {"processor", "graphics", "fan", "heat"} <= told.keys()
    assert told["graphics"] == "132 °F"
    assert "your_mac" not in _senses._to_stay({"your_mac": told, "day": "2026-12-28"})


def test_after_two_minutes_it_is_no_longer_told_as_now(warm):
    warm(Heat(_mac_heat.clock() - 121, 62.3, 70.0, 55.4, (), 0))
    assert _this_mac.in_a_line() == "plugged in, battery 80%"
    assert "processor" not in _this_mac.all_of_it(datetime.now().astimezone())


def test_the_clock_of_a_reading_counts_the_sleep_of_a_mac():
    assert _mac_heat.clock() == pytest.approx(time.clock_gettime(time.CLOCK_MONOTONIC_RAW), abs=5)
    if sys.platform == "darwin":  # Python's own stands still in sleep, so this one is never behind it
        assert _mac_heat.clock() >= time.monotonic() - 1


# It costs nothing ---------------------------------------------------------------------------------------------------


@pytest.fixture
def looks(monkeypatch):
    """Whether hz looks again, without a thread and without a program of macOS."""
    begun, waited = [], []

    class Now:
        def __init__(self, target, **_named) -> None:
            self.target = target

        def start(self) -> None:
            begun.append(1)
            self.target()

        def join(self, most) -> None:
            waited.append(most)

    monkeypatch.setattr(_this_mac.sys, "platform", "darwin")
    monkeypatch.setattr(_this_mac.threading, "Thread", Now)
    monkeypatch.setattr(_this_mac, "_look", LOOK)
    monkeypatch.setattr(_this_mac, "_says", lambda *_command: "")
    monkeypatch.setattr(_this_mac, "_screens", lambda: 1)
    for name in ("_slow", "_heat", "_fahrenheit"):
        monkeypatch.setattr(_this_mac, name, None)
    _this_mac._sensors.cache_clear()
    yield SimpleNamespace(begun=begun, waited=waited)
    _this_mac._sensors.cache_clear()


def test_it_is_read_in_the_background_and_again_only_when_it_is_no_longer_fresh(on, looks, monkeypatch):
    mac = on(Mac(**M4, **COOL, **FAN))
    _this_mac.look_ahead()
    assert _this_mac.warmth().processor == 65.5
    asked = len(mac.asked)
    _this_mac.look_ahead()
    assert (len(looks.begun), len(mac.asked)) == (1, asked)
    slept = _this_mac._heat
    monkeypatch.setattr(_this_mac, "_heat", Heat(slept.at - 7 * 3600, slept.processor))  # the Mac slept, hz too
    _this_mac.look_ahead()
    assert (len(looks.begun), _this_mac.warmth().processor) == (2, 65.5)


def test_an_answer_waits_a_moment_only_while_nobody_knows_and_a_job_until_it_is_known(on, looks, monkeypatch):
    on(Mac(**M4))
    monkeypatch.setattr(_this_mac, "warmth", lambda: None)
    _this_mac.look_ahead()
    assert len(looks.waited) == 1
    assert 0 < looks.waited[0] <= 0.002  # macOS rounds it up by one to two thousandths, and 5 ms is the most
    monkeypatch.setattr(_this_mac, "warmth", lambda: Heat(0))
    monkeypatch.setattr(_this_mac, "_heat", None)
    _this_mac.look_ahead()
    assert len(looks.waited) == 1
    monkeypatch.setattr(_this_mac, "_heat", None)
    _this_mac.look_ahead(_this_mac.UNHURRIED)
    assert looks.waited[1:] == [_this_mac.UNHURRIED]


@pytest.mark.parametrize("hurried", [True, False])
def test_a_job_waits_until_its_mac_is_known_and_an_answer_only_a_moment(on, looks, monkeypatch, hurried):
    async def at_once(does, *given):
        return does(*given)

    on(Mac(**M4))
    monkeypatch.setattr(_this_mac, "warmth", lambda: None)
    monkeypatch.setattr(_turn_ahead, "load_engine", lambda: None)
    monkeypatch.setattr(_turn_ahead, "ASKED", threading.Event())
    monkeypatch.setattr(_turn_ahead.asyncio, "to_thread", at_once)  # `looks` has taken the threads away
    asyncio.run(_turn_ahead.begin_turn(hurried=hurried))
    assert looks.waited == [_this_mac._MOMENT if hurried else _this_mac.UNHURRIED]


def test_telling_it_asks_nobody_and_takes_no_time(on, warm):
    mac = on(Mac(**M4))
    warm(Heat(_mac_heat.clock(), 62.3, 70.0, 55.4, (Fan(1359, 4900),), 0))
    took = []
    for _ in range(50):
        began = time.perf_counter()
        _this_mac.in_a_line()
        took.append(time.perf_counter() - began)
    assert sorted(took)[25] < 0.005
    assert not mac.asked


def test_which_sensors_there_are_is_asked_once_and_then_only_those_are_read(on):
    mac, sensors = on(Mac(**M4, **FAN)), Sensors()
    sensors.read()
    first = len(mac.asked)
    mac.asked.clear()
    sensors.read()
    assert {wanted for wanted, _ in mac.asked} == {5}
    assert {key for _, key in mac.asked} == {*M4, *FAN}
    assert len(mac.asked) < first


def test_ten_thousand_readings_leave_nothing_open(on):
    mac, sensors = on(Mac(Tp01=60.0, FNum=0)), Sensors()
    for _ in range(10_000):
        sensors.read()
    assert mac.opened == 10_000
    assert (mac.open, mac.held, mac.listening) == (0, 0, 0)
    assert (len(sensors._kinds), len(sensors._before)) == (len(_mac_heat._CORES["M4"].split()) + 8 + 1, 1)


def test_a_refusal_or_a_wrong_length_ends_nothing_and_is_only_not_known(on, monkeypatch):
    mac = on(Mac(**M4, **FAN))
    mac.lets_in = False
    assert Sensors().read().processor is None
    mac.lets_in, mac.answers = True, -536870206  # what the driver says to a wrong length
    assert Sensors().read().fans is None
    mac.answers, mac.length = 0, 76
    assert Sensors().read().processor is None
    mac.length = ctypes.sizeof(Message)
    monkeypatch.setattr(mac, "IOConnectCallStructMethod", lambda *_asked: ctypes.c_uint32("no number"))
    assert Sensors().read().processor is None
    assert (mac.open, mac.held, mac.listening) == (0, 0, 0)
    monkeypatch.setattr(_mac_heat, "_iokit", lambda: ctypes.CDLL("/nowhere/IOKit"))
    assert Sensors().read().level is None


def test_a_refusal_once_is_no_reason_to_know_nothing_later(on):
    mac, sensors = on(Mac(**M4)), Sensors()
    mac.answers = -536870206
    assert sensors.read().processor is None
    mac.answers = 0
    assert sensors.read().processor == 65.5


# Only reading -------------------------------------------------------------------------------------------------------


def test_what_goes_to_the_chip_has_the_length_its_driver_wants():
    assert ctypes.sizeof(Message) == 80


def test_the_chip_is_only_ever_asked_to_read(on):
    mac, sensors = on(Mac(**M4, **COOL, **FAN)), Sensors()
    sensors.read()
    sensors.read()
    assert {wanted for wanted, _ in mac.asked} == {5, 9}
    for other in {*range(256)} - {5, 9}:
        with pytest.raises(ValueError, match="only ever read"):
            _mac_heat._ask(mac, 9, other, "F0Tg", 4)
    assert {wanted for wanted, _ in mac.asked} == {5, 9}


def test_there_is_one_way_to_the_chip_and_nothing_is_put_into_what_goes_there():
    """Nothing else in hz calls its driver, and the 32 bytes that a change would need are never filled."""
    tree = ast.parse(inspect.getsource(_mac_heat))
    calls = [
        each
        for each in ast.walk(tree)
        if isinstance(each, ast.Call) and getattr(each.func, "attr", "") == "IOConnectCallStructMethod"
    ]
    assert len(calls) == 1
    ask = next(each for each in tree.body if isinstance(each, ast.FunctionDef) and each.name == "_ask")
    assert calls[0] in [*ast.walk(ask)]
    put = {
        target.attr
        for each in ast.walk(tree)
        if isinstance(each, ast.Assign)
        for whole in each.targets
        for target in ast.walk(whole)
        if isinstance(target, ast.Attribute) and isinstance(target.ctx, ast.Store)
    }
    assert "holds" not in put
    assert {"key", "wanted", "size"} <= put
    package = _mac_heat.__file__.rpartition("/modules/")[0]
    others = [
        each.name
        for each in Path(package).rglob("*.py")
        if "IOConnectCall" in each.read_text(encoding="utf-8") or "AppleSMC" in each.read_text(encoding="utf-8")
    ]
    assert others == ["_mac_heat.py"]


# This machine -------------------------------------------------------------------------------------------------------


def test_the_machine_the_tests_run_on_says_something_sensible_or_nothing():
    heat = Sensors().read()
    for degrees in (heat.processor, heat.hottest, heat.graphics):
        assert degrees is None or 10 < degrees < 130
    assert (heat.processor is None) == (heat.hottest is None)
    if heat.processor is not None:
        assert heat.processor <= heat.hottest
    for fan in heat.fans or ():
        assert 0 <= fan.rpm <= 20_000
    assert heat.level in {None, 0, 1, 2, 3, 4}


def test_a_look_that_began_a_moment_ago_is_not_begun_twice(on, looks):
    on(Mac(**M4))
    assert _this_mac._reading.acquire(blocking=False)
    _this_mac.look_ahead()
    assert not looks.begun
    _this_mac._reading.release()


def test_the_first_look_reads_the_sensors_before_any_program_of_macos_runs(on, looks, monkeypatch):
    on(Mac(**M4))
    known = []

    def says(*command):
        known.append(_this_mac.warmth())
        return "Fahrenheit" if "AppleTemperatureUnit" in command else ""

    monkeypatch.setattr(_this_mac, "_says", says)
    _this_mac.look_ahead()
    assert known
    assert all(heat is not None and heat.processor == 65.5 for heat in known)
    assert _this_mac._fahrenheit is True


def test_what_was_slow_before_is_still_there(on, looks):
    on(Mac(**M4))
    _this_mac.look_ahead()
    assert isinstance(_this_mac._slow, Slow)
    assert _this_mac._slow.screens == 1
