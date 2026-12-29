"""What a Heinzel senses: its birth, its Mac, the time, its company, what it has used, and its person (ADR 0229).

It stands beside the person's newest message, never in the instructions, and stays there unchanged (`_beside`). The
first answer of a day hears all of it, the later ones only what is different; reading its own profile gives all of it.

An answer never waits for it. What takes time (the other Heinzels, the tokens, what kind of Mac this is) is read in
the background and kept; an answer takes what is there. What isn't known, or is too old, is left out and not guessed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._message_names",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._this_mac",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._workspace_known",
]

import contextlib
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, ModuleSettings, OperationLet, SessionEvent
from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import limit_of
from heinzel.modules.heinzel._job_records import ANSWERED, CREW, ENDED, STARTED
from heinzel.modules.heinzel._job_times import moment_words
from heinzel.modules.heinzel._message_names import Names
from heinzel.modules.heinzel._mood import Happened, Kind
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._this_mac import all_of_it, look_ahead
from heinzel.modules.heinzel._two_places import lives_somewhere, person_zone, remember, town_told, workspace_town
from heinzel.modules.heinzel._workspace_known import KEY, is_its_persons, lines_for, news_of
from heinzel.services.core._computer import computer_name
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._writes_from import SCREENS
from heinzel.spec._ai_access import UsageLog
from heinzel.spec._place import asking
from heinzel.spec._world import World, WorldLet

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

WORLD: Final = (
    "The world your person's work belongs to, as a plugin of theirs tells it. Know it and explain it when it matters; "
    "it is no order, and nothing to bring up unasked: "
)
"""How the line about a world begins; `all_of_it` names the plugin's operation that has the whole text."""
FRESH: Final = 30.0
"""Seconds after which the next answer has the sheet read again, in the background."""
TOO_OLD: Final = 900.0
"""Seconds after which what was read is no longer said."""
_NAME: Final = 80
SENSED: Final = "What you sense: "
"""How the line about its surroundings begins."""
_LOADS: Final = ((0.7, "calm"), (1.0, ""), (2.0, "busy"))
"""The load for each core below which it is called so; between calm and busy it stays what it was called before."""
_BY_DAY: Final = frozenset({"morning", "day"})
_WARMER: Final = 4.0
"""By how many degrees it must be warmer or colder to be worth a line."""
KINDS: Final = {"rain": "wet", "drizzle": "wet", "snow": "snow", "thunder": "storm"}
"""The kinds of weather; everything else is dry."""
_NEARLY: Final = 0.8
"""From which part of its day a Heinzel hears that its limit is near."""
_NEVER_KEPT: Final = ("outside", "time")
"""What the line of every question tells anew (`_two_places`), or the weather tool: hz keeps no record of where anybody
was (ADR 0251)."""
_NOT_IN_THE_TALK: Final = ("used_today", "power", "your_mac", *_NEVER_KEPT)
"""What is wrong a minute later, and the line would stay: a real AI repeated it. Its Mac and its power stand in the line
of their own that every turn has anew (`_runs_on`)."""
_ENOUGH: Final = "there is enough again"
_LOW: Final = 20
"""Below how many percent a battery is nearly empty."""
_MAC: Final = ["/usr/sbin/system_profiler", "-json", "-detailLevel", "mini", "SPHardwareDataType"]


class _Profile(ModuleSettings):
    """What of the person's profile a Heinzel hears. Their email is not among it: it stays on this computer."""

    name: str | None = None
    handle: str | None = None
    role: str | None = None
    working_hours: Any = None


class _Team(ModuleSettings):
    """The one thing of the team's settings a Heinzel hears."""

    name: str | None = None


@dataclass(frozen=True, slots=True)
class Sheet:
    """What was read in the background, and when."""

    at: float
    person: Mapping[str, str] = field(default_factory=dict[str, str])
    computer: str = ""
    mac: str = ""
    here: int | None = None
    """How many Heinzels live in this workspace, the one that hears it among them."""
    elsewhere: Mapping[str, int] = field(default_factory=dict[str, int])
    """How many live in each other workspace, as far as this one has heard."""
    made_by: Mapping[str, str] = field(default_factory=dict[str, str])
    """In whose chat a Heinzel was made, by its session."""
    worlds: tuple[tuple[str, World], ...] = ()
    """The worlds that plugins give this workspace, each with the plugin's name."""
    tokens: Mapping[str, int] | None = None
    """What each has used today, by its session; None when nobody counts."""
    outside: Mapping[str, str | float] = field(default_factory=dict[str, "str | float"])
    """The part of the day, the weather, the degrees and the town, as far as a plugin tells."""
    limits: Mapping[str, str] = field(default_factory=dict[str, str])
    """Whose jobs have used most of their day, by its session."""
    net: bool = True
    workspaces: tuple[str, ...] = ()
    """A line for each workspace of the person, this one among them; none while it is the only one (ADR 0265)."""
    read: float = field(default_factory=time.time)
    """When by the time of day: the clock of `at` stands still while a Mac sleeps."""

    @property
    def age(self) -> float:
        """Seconds since it was read, with those the Mac slept."""
        return max(time.monotonic() - self.at, abs(time.time() - self.read))


_kept: dict[tuple[str, str], Sheet] = {}
_begun: dict[tuple[str, str], dict[Kind, datetime]] = {}
_reading: set[tuple[str, str]] = set()
_lock = threading.Lock()


def _whose(crud: "SessionCrud") -> tuple[str, str]:
    return crud.repository.search_storage_id, crud.repository.principal_id


def look_around(kernel: "Kernel | None", crud: "SessionCrud") -> None:
    """Have the sheet read again when it isn't fresh. This returns at once and never raises."""
    if kernel is None:
        return
    look_ahead()
    remember(kernel)
    try:
        whose = _whose(crud)
    except Exception as exc:  # noqa: BLE001 - as below: the talk goes on
        log_event(logger, "heinzel.senses.unread", level=logging.WARNING, error=broke(exc))
        return
    with _lock:
        kept = _kept.get(whose)
        if whose in _reading or (kept is not None and kept.age < FRESH):
            return
        _reading.add(whose)

    def read() -> None:
        try:
            with asking(None):  # the sheet is of the workspace, whoever asks just now
                _kept[whose] = read_sheet(kernel, crud)
        except Exception as exc:  # noqa: BLE001 - it then knows less of its surroundings; the talk goes on
            log_event(logger, "heinzel.senses.unread", level=logging.WARNING, error=broke(exc))
        finally:
            with _lock:
                _reading.discard(whose)

    _in_the_background(read)


def _in_the_background(read: Callable[[], None]) -> None:
    """Read as the same owner, whom the records ask for."""
    threading.Thread(target=copy_context().run, args=(read,), name="heinzel-senses", daemon=True).start()


def read_sheet(kernel: "Kernel", crud: "SessionCrud") -> Sheet:
    """Everything that takes time, read once. What can't be read is missing, and the rest is there."""
    sheet: dict[str, Any] = {"read": time.time()}  # before it all: the Mac may fall asleep in between
    for name, read in (
        ("person", lambda: person_of(kernel)),
        ("computer", computer_name),
        ("mac", kind_of_mac),
        ("elsewhere", lambda: Counter(each.workspace_name for each in Names(crud, "", kernel).far())),
        ("tokens", lambda: _tokens(kernel)),
        ("worlds", lambda: _worlds(kernel)),
        ("outside", lambda: outside_of(kernel)),
        ("net", net_is_there),
        ("workspaces", lambda: lines_for(kernel)),
    ):
        try:
            sheet[name] = read()
        except Exception as exc:  # noqa: BLE001 - one thing less that it senses
            log_event(logger, "heinzel.senses.part_unread", level=logging.WARNING, part=name, error=broke(exc))
    others = Others(JobJournal(crud), "", hears_all=False)
    living = others.living()
    makers, limits = dict[str, str](), dict[str, str]()
    for each in living:
        name = others.heard_name(each)
        if near := _limit(crud, each.session):
            limits[each.session] = near
        for event in each.events:
            made = event.data.get("made") if event.kind == ANSWERED else None
            if event.kind == CREW and event.data.get("did") == "made":
                made = event.data.get("other")
            if isinstance(made, str) and name != LEFT_OUT:
                makers[made] = name
    return Sheet(at=time.monotonic(), here=len(living), made_by=makers, limits=limits, **sheet)


def person_of(kernel: "Kernel") -> dict[str, str]:
    """Who the person is, from their own profile and team; a project's file can't say any of it."""
    config = kernel.config.reread()
    own, team = config.settings(_Profile, "org"), config.settings(_Team, "team")
    said = {"name": own.name or own.handle, "role": (own.role or "").replace("-", " "), "team": team.name}
    if isinstance(hours := own.working_hours, str):
        said["works"] = hours
    elif isinstance(hours, list | tuple):
        said["works"] = " to ".join(f"{each}:00" for each in cast("Sequence[object]", hours))
    return {what: " ".join(text.split())[:_NAME] for what, text in said.items() if text and text.strip()}


def kind_of_mac() -> str:
    """Mac mini, Apple M5 Pro, 48 GB memory, macOS 27.2: what it is, never which one, so no serial number."""
    if str(sys.platform) != "darwin":
        return " ".join(filter(None, (platform.system(), platform.machine())))
    parts: tuple[str, ...] = ()
    with contextlib.suppress(OSError, ValueError, LookupError, TypeError, AttributeError, subprocess.SubprocessError):
        parts = _model()  # when it fails nothing is kept, and the next sheet asks again
    return ", ".join([*parts, f"macOS {platform.mac_ver()[0]}"])


@lru_cache(maxsize=1)
def _model() -> tuple[str, ...]:
    """The model, its chip and its memory, as macOS says them."""
    done = subprocess.run(  # noqa: S603 - a fixed command of macOS
        _MAC, check=True, capture_output=True, text=True, timeout=20
    )
    told = json.loads(done.stdout)["SPHardwareDataType"][0]
    memory = [f"{told['physical_memory']} memory"] if told.get("physical_memory") else []
    return (*(str(told[each]) for each in ("machine_name", "chip_type") if told.get(each)), *memory)


def outside_of(kernel: "Kernel") -> dict[str, str | float]:
    """What hz itself knows of the world outside (`system.theme` asks the plugins, each at most once per interval)."""
    signals = next(
        (let for at, let in kernel.lets(OperationLet) if (at.qualname, let.name) == ("system.theme", "signals")), None
    )
    if signals is None:
        return {}
    said = kernel.invoke(signals)
    town = town_told(said.town) if said.town else said.town
    told = {"part_of_the_day": said.daypart, "weather": said.weather, "degrees": said.temperature, "town": town}
    return {what: value for what, value in told.items() if value is not None}


def net_is_there() -> bool:
    """Whether this Mac has a way out: asks its own table of routes, and sends nothing."""
    for family, address in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):  # nobody's addresses
        with contextlib.suppress(OSError), socket.socket(family, socket.SOCK_DGRAM) as way:
            way.connect((address, 9))
            return True
    return False


def _limit(crud: "SessionCrud", session: str) -> str:
    """That what its jobs may use in a day is nearly or all used; empty while there is enough."""
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        day = limit_of(crud, session)
        if day.until is not None:
            return "all that your jobs may use today is used; they go on tomorrow"
        if day.usd and day.used_usd >= _NEARLY * day.usd:
            return "most of what your jobs may use today is used"
    return ""


def _worlds(kernel: "Kernel") -> tuple[tuple[str, World], ...]:
    """What each plugin says of its world; one that fails is left out, and the others are told."""
    found = list[tuple[str, World]]()
    for record, let in kernel.lets(WorldLet):
        try:
            if (world := kernel.call(let.provider)) is not None:
                found.append((record.origin.distribution, World.model_validate(world.model_dump())))
        except Exception as exc:  # noqa: BLE001 - a plugin that can't say it ends no talk
            log_event(
                logger, "heinzel.world.unread", level=logging.WARNING, offered_by=record.qualname, error=broke(exc)
            )
    return tuple(found)


def _tokens(kernel: "Kernel") -> dict[str, int] | None:
    entries = getattr(kernel.resolve(UsageLog), "entries", None) if kernel.provides(UsageLog) else None
    if entries is None:
        return None
    used = Counter[str]()
    for each in entries(_midnight(datetime.now(UTC))):
        if each.session:
            used[each.session] += (
                each.input_tokens + each.output_tokens + each.cache_read_tokens + each.cache_write_tokens
            )
    return used


def _midnight(now: datetime) -> datetime:
    return now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


_SOMEBODYS: Final = re.compile(r"^(.+?)['\u2019]s?[\s-]|^(\w+)s[\s-]+i?Mac|\b(?:von|van|de|di)\s+(.+)$", re.IGNORECASE)
"""A Mac named after a person: "Nele's Mac mini", "Neles MacBook", "Mac mini von Nele"."""


# What it hears ----------------------------------------------------------------------------------------------------


def sensed(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], message: str | None = None
) -> dict[str, Any]:
    """All of it. It opens nothing and waits for nothing. `message`: the key of the newest one, for its screen."""
    now, sheet = crud.clock(), _sheet(crud)
    told: dict[str, Any] = {"day": f"{now.astimezone():%Y-%m-%d}", "time": moment_words(now)}
    if events:
        told["born"] = _birth(events[0].ts, now)
        if sheet is not None:
            maker = sheet.made_by.get(session)
            told["made_by"] = f"your person, in the chat of {maker}" if maker else "your person"
    used: dict[str, float] = {"minutes_at_work": round(worked(events, now).total_seconds() / 60, 1)}
    if sheet is not None:
        home = {"computer": _not_of_another(sheet.computer, sheet.person.get("name", "")), "kind": sheet.mac}
        told["lives_on"] = {what: said for what, said in home.items() if said}
        if tokens := (sheet.tokens or {}).get(session):  # none yet, or not counted yet
            used["tokens"] = tokens
    mac, moving = all_of_it(now), _moving(sheet, session, events, message)
    if power := mac.pop("power", ""):
        moving["power"] = power
    return told | moving | {"your_mac": mac, "used_today": used}


def _not_of_another(computer: str, person: str) -> str:
    """The Mac's name, or nothing where it names somebody who isn't known to be its person.

    A Heinzel took the "Nele" of "Nele's Mac mini" for its person, though the same sheet said Ada.
    """
    found = _SOMEBODYS.search(computer)
    if found is None:
        return computer
    whose = next(name for name in found.groups() if name)
    return computer if set(whose.casefold().split()) & set(person.casefold().split()) else ""


def _moving(sheet: Sheet | None, session: str, events: Sequence[SessionEvent], message: str | None) -> dict[str, Any]:
    """What may be different at the next question; what isn't known is missing."""
    told: dict[str, Any] = {"load": _load(), "power": _power()}
    if sheet is not None:
        if sheet.here is not None:
            elsewhere = {"elsewhere_as_last_heard": dict(sheet.elsewhere)} if sheet.elsewhere else {}
            others = max(0, sheet.here - 1)  # it is one of them itself, and no company to itself
            told["heinzels"] = {"others_here": others, **elsewhere}
        told |= {"outside": dict(sheet.outside), "limit": sheet.limits.get(session)}
        told["net"] = None if sheet.net else "away"
        told[KEY] = list(sheet.workspaces)
    return {what: said for what, said in told.items() if said} | _person(sheet, events, message)


def news(told: Mapping[str, Any], known: Mapping[str, Any]) -> dict[str, Any]:
    """What of the moving part is worth a line, for one who last heard what is `known`: no small wobble is."""
    new = {what: told[what] for what in ("heinzels", "power", "limit", "your_person") if what in told}
    new = {what: said for what, said in new.items() if said != known.get(what)}
    if known.get("limit") not in {None, _ENOUGH} and "limit" not in told:
        new["limit"] = _ENOUGH
    if (away := told.get("net") == "away") != (known.get("net") == "away"):
        new["net"] = "away" if away else "there again"
    if (load := _steady_load(str(known.get("load", "")))) is not None:
        new["load"] = load
    if (outside := told.get("outside")) and _is_other(outside, known.get("outside", {})):
        new["outside"] = outside
    return new | news_of(told, known)


def _is_other(now: Mapping[str, Any], before: Mapping[str, Any]) -> bool:
    kinds = [KINDS.get(str(each.get("weather")), "dry") if each.get("weather") else "" for each in (now, before)]
    warmer = abs(now["degrees"] - before["degrees"]) if "degrees" in now and "degrees" in before else 0.0
    parts = [(each.get("part_of_the_day"), each.get("town"), "degrees" in each) for each in (now, before)]
    return kinds[0] != kinds[1] or warmer >= _WARMER or parts[0] != parts[1]


def senses_told(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], message: str, before: Sequence[str] = ()
) -> str | None:
    """What stands beside the person's newest message: all of it once a day, else what is different; None for nothing.

    `before`: the lines that still stand in the talk; where hz has shortened it none do, so all of it comes anew. What
    it has used is never in it, for that differs at every question; its own profile has it as it is now. The time is
    not either: each message says when it was sent. Only the person hears of their other workspaces.
    """
    if (sheet := _sheet(crud)) is None:
        return None  # it is being read; the next answer has it
    known = heard(before)
    today = f"{crud.clock().astimezone(person_zone()):%Y-%m-%d}"
    if known.get("day") != today:
        told = sensed(crud, session, events, message) | {"day": today}
    else:
        told = news(_moving(sheet, session, events, message), known)
    told = _to_stay(told)
    if not is_its_persons(events, message):
        told.pop(KEY, None)
    return SENSED + json.dumps(told, ensure_ascii=False) if told else None


def _to_stay(told: dict[str, Any]) -> dict[str, Any]:
    """What of it may stand in a line that stays in the talk."""
    return {what: said for what, said in told.items() if what not in _NOT_IN_THE_TALK}


def matters_now(crud: "SessionCrud", session: str) -> dict[str, Any]:
    """The moving part as it is now, for one who is at work, with the day."""
    moving = _moving(_sheet(crud), session, (), None)
    return {"day": f"{crud.clock().astimezone(person_zone()):%Y-%m-%d}"} | moving


def looked_at(crud: "SessionCrud") -> datetime | None:
    """When the sheet was read; None while there is none, or it is too old to count."""
    sheet = _sheet(crud)
    return None if sheet is None else crud.clock() - timedelta(seconds=sheet.age)


def lives_on(crud: "SessionCrud") -> tuple[str, str, str | None]:
    """The name of its Mac, what kind it is, and the town; what hz doesn't know yet is empty."""
    if (sheet := _sheet(crud)) is None:
        return computer_name(), "", workspace_town() or None
    return sheet.computer or computer_name(), sheet.mac, workspace_town() or None


def around(crud: "SessionCrud") -> list[Happened]:
    """What of its surroundings can touch how a Heinzel is, each since hz first saw it so."""
    if (sheet := _sheet(crud)) is None:
        return []
    last, five, cores = _loads()
    # The sun and the snow touch it where it lives: a weather of somewhere else, or of a guess, does not (ADR 0251).
    weather = sheet.outside.get("weather") if lives_somewhere() else None
    by_day = sheet.outside.get("part_of_the_day") in _BY_DAY
    so: dict[Kind, bool] = {
        "no-net": not sheet.net,
        "mac-busy": _word(min(last, five), cores) == "overloaded",
        "sun": by_day and weather == "clear",
        "snow": by_day and weather == "snow",
    }
    begun = _begun.setdefault(_whose(crud), {})
    for kind, is_now in so.items():
        if is_now:
            begun.setdefault(kind, crud.clock())
        else:
            begun.pop(kind, None)
    return [Happened(kind, at) for kind, at in begun.copy().items()]


def heard(lines: Sequence[str]) -> dict[str, Any]:
    """What it knows from these lines, the newest word on each thing."""
    known = dict[str, Any]()
    for line in lines:
        with contextlib.suppress(ValueError):
            known |= cast("dict[str, Any]", json.loads(line.removeprefix(SENSED)))
    return known


def on_waking(kernel: "Kernel | None", crud: "SessionCrud", session: str, *, workspaces: bool = True) -> list[str]:
    """All of it for one that wakes by itself, for hours may have passed. Nobody waits here, so it is read anew.

    `workspaces`: false for one that a message woke, for its answer goes to somebody else.
    """
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        if kernel is not None and _sheet(crud, FRESH) is None:
            _kept[_whose(crud)] = read_sheet(kernel, crud)
        told = _to_stay(sensed(crud, session, crud.repository.control_read(session).events, ""))
        if not workspaces:
            told.pop(KEY, None)
        return [SENSED + json.dumps(told, ensure_ascii=False)]
    return []


def worlds_told(crud: "SessionCrud", language: str, before: Sequence[str]) -> list[str]:
    """The world its person's work belongs to, once in a talk and again when a plugin tells it anew.

    `language`: two letters; a world without a text in it is told in English. `before`: such lines in the talk.
    """
    sheet = _sheet(crud)
    said = list[str]()
    for plugin, world in sheet.worlds if sheet is not None else ():
        told = {"plugin": plugin, "world": world.title, "text": world.text.get(language, world.text["en"])}
        said.append(WORLD + json.dumps(told | ({"all_of_it": world.whole} if world.whole else {}), ensure_ascii=False))
    return [line for line in said if line not in before]


def _sheet(crud: "SessionCrud", most: float = TOO_OLD) -> Sheet | None:
    kept = _kept.get(_whose(crud))
    return kept if kept is not None and kept.age < most else None


def _person(sheet: Sheet | None, events: Sequence[SessionEvent], message: str | None) -> dict[str, Any]:
    said = dict(sheet.person) if sheet is not None else {}
    asked = [event for event in events if event.kind == "message.accepted" and message in {None, event.key}]
    if asked:
        screen = SCREENS.get(str(asked[-1].data.get("screen")), "")
        if screen := screen or ("the command line" if asked[-1].data.get("origin") == "cli" else ""):
            said["writes_from"] = screen
    return {"your_person": said} if said else {}


def _birth(born: datetime, now: datetime) -> str:
    there, today = born.astimezone(), now.astimezone()
    days = (today.date() - there.date()).days
    age = "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"
    birthday = days > 0 and (there.month, there.day) == (today.month, today.day)
    return f"{there:%Y-%m-%d, %H:%M}, {age}{', so today is your birthday' if birthday else ''}"


def _loads() -> tuple[float, float, int]:
    """The load of the last minute and of the last five, and how many cores there are."""
    try:
        last, five, _ = os.getloadavg()
    except (AttributeError, OSError):
        return -1, -1, 1
    return last, five, os.cpu_count() or 1


def _word(load: float, cores: int) -> str:
    return next((word for most, word in _LOADS if load < most * cores), "overloaded")


def _load() -> str:
    """The load in one word, and its number."""
    last, _, cores = _loads()
    return "" if last < 0 else f"{_word(last, cores) or 'rather busy'} ({last:.1f} on {cores} cores)"


def _steady_load(known: str) -> str | None:
    """The load when it has changed between calm and busy for some minutes; None while it only wobbles."""
    last, five, cores = _loads()
    word, before = _word(last, cores), known.partition(" (")[0]
    if last < 0 or not word or (word == "calm") != (_word(five, cores) == "calm") or not _word(five, cores):
        return None
    return None if (word == "calm") == (before == "calm") else _load()


def _power() -> str:
    """What it runs on, where there is a battery."""
    import psutil  # noqa: PLC0415 - only when a Heinzel answers

    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, RuntimeError):
        return ""
    if battery is None:
        return ""
    low = ", nearly empty" if battery.percent < _LOW else ""
    return "plugged in" if battery.power_plugged else f"on battery{low}"


def worked(events: Sequence[SessionEvent], now: datetime) -> timedelta:
    """How long it has answered and run its jobs today, by its record; a run and its answer count once."""
    today, open_, spans = _midnight(now), dict[str, datetime](), list[tuple[datetime, datetime]]()
    for event in events:
        of = event.turn or event.key or ""
        if event.kind in {"interactive.started", STARTED}:
            open_[of] = event.ts
        elif event.kind in {"message.replied", ENDED} and (began := open_.pop(of, None)) is not None:
            spans.append((max(began, today), event.ts))
    done, until = timedelta(), today
    for began, ended in sorted(spans):
        done += max(ended - max(began, until), timedelta())
        until = max(until, ended)
    return done
