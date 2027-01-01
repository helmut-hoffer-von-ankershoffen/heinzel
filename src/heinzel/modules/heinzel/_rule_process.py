"""For a rule: what runs on this Mac, and hz's own variables (ADR 0264).

Of a program hz knows the name, how often it runs, and how much of the Mac it takes. Never what it was started with, for
a password may stand there, and only programs of the same user. A variable is one its person or the Heinzel named: hz
never lists them, and refuses one whose name or value looks like a key.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_files",
    "heinzel.modules.heinzel._rule_values",
]

import contextlib
import os
import re
from dataclasses import replace
from datetime import timedelta
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any, Final, cast, override

import psutil

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_files import OUTSIDE
from heinzel.modules.heinzel._rule_models import Comparison
from heinzel.modules.heinzel._rule_sources import Look, Source, Value, as_kept
from heinzel.modules.heinzel._rule_values import SHORT, refuse_unlike
from heinzel.spec._place import from_outside
from heinzel.spec._telemetry import looks_like_credential

if TYPE_CHECKING:
    from heinzel.modules.heinzel._rule_models import Literals
    from heinzel.modules.heinzel._rule_sources import Language

_NAME: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_SECRET: Final = re.compile(
    r"key|token|secret|passw|passphrase|pwd|auth|cookie|credential|session|private|cert|signature|salt|e?mail"
    r"|dsn|(^|_)(pat|pass|pin|otp|jwt|sig)(_|$)|database_url|connection",
    re.IGNORECASE,
)
_IN_AN_ADDRESS: Final = re.compile(r"://[^/\s]*@")
_CLOSED: Final = "This variable looks like a key or a sign-in, so hz doesn't look at it"
_TAKES: Final = ("runs", "count", "cpu", "memory")
_LONGEST: Final = 100
_A_MOMENT: Final = 0.3
"""So many seconds a trial measures."""
_MEASURED: Final = timedelta(minutes=5)
"""How old the look before may be that the use of the processor is counted from."""


def _refuse_a_key(name: str, value: str = "") -> None:
    if _SECRET.search(name) or _IN_AN_ADDRESS.search(value) or looks_like_credential(value, free_text=True):
        raise HeinzelError(_CLOSED)


class VariableSource(Source):
    """A variable of hz's own process: it stays as it was when hz started."""

    every = least = timedelta(minutes=5)
    how = (
        '{"variable": "NAME"}: a variable of hz\'s own process, with is. It changes only when hz starts, and never '
        "holds a key; for what changes watch a file or a tool, and say why"
    )

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With its name.

        Raises:
            HeinzelError: If it isn't there, or looks like a key.
        """
        if from_outside():
            raise HeinzelError(OUTSIDE)
        name = each.spec["variable"]
        if len(each.spec) != 1 or not isinstance(name, str) or not _NAME.fullmatch(name.strip().removeprefix("$")):
            msg = 'variable is the name of one variable, and nothing beside it: {"variable": "DEPLOY_ENV"}'
            raise HeinzelError(msg)
        name = name.strip().removeprefix("$")
        _refuse_a_key(name)
        return as_kept(each, {"variable": name})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        kept = self.selected(look, each)
        value = _variable(str(kept.spec["variable"]))
        if isinstance(each.value, bool):
            msg = "A variable is a text: compare it with a text or a number"
            raise HeinzelError(msg)
        refuse_unlike(value, each.value)
        return kept

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        del look, keep
        value = _variable(str(each.spec["variable"]))
        return Value(value, outside=True, shown="" if value else "empty")

    @override
    def named(self, each: Comparison) -> str:
        return self.subject(each, "", "en")

    @override
    def subject(self, each: Comparison, place: str, language: "Language") -> str:
        del place
        name = each.spec["variable"]
        return {"en": f"the variable {name} of hz", "de": f"die Variable {name} von hz"}[language]


def _variable(name: str) -> str:
    """What it holds.

    Raises:
        HeinzelError: If it isn't set, or looks like a key.
    """
    _refuse_a_key(name)
    if (value := os.environ.get(name)) is None:
        msg = (
            f"hz's process has no variable {name}. It sees only those it was started with; for a value that changes, "
            "watch a file or a tool instead"
        )
        raise HeinzelError(msg)
    _refuse_a_key(name, value)
    if len(value) > SHORT:
        msg = f"This variable is longer than {SHORT} letters"
        raise HeinzelError(msg)
    return " ".join(value.split())


class ProgramSource(Source):
    """A program of the same user on this Mac."""

    every = least = timedelta(seconds=30)
    how = (
        '{"program": "ffmpeg", "take": "runs"}: true or false; or count, cpu (percent of one core) or memory '
        "(percent of the Mac), with back. hz looks twice a minute, so it may miss one that runs for some seconds. "
        "“When it is done” is runs is true with wake false"
    )

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With its name and what is asked of it.

        Raises:
            HeinzelError: If that is not one name, or the comparison doesn't fit.
        """
        if from_outside():
            raise HeinzelError(OUTSIDE)
        name, take = each.spec["program"], each.spec.get("take") or "runs"
        if not isinstance(name, str) or not name.strip() or len(name) > _LONGEST or "/" in name:
            msg = "program is the name of one program as Activity Monitor shows it, like ffmpeg, without a path"
            raise HeinzelError(msg)
        if set(each.spec) - {"program", "take"} or take not in _TAKES:
            msg = f"A program goes with take alone, which is one of {', '.join(_TAKES)}"
            raise HeinzelError(msg)
        return as_kept(each, {"program": name.strip(), "take": take})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        kept = self.selected(look, each)
        take = kept.spec["take"]
        if (take == "runs") is not isinstance(each.value, bool):
            msg = "runs is true or false: compare it with is" if take == "runs" else f"{take} is a number"
            raise HeinzelError(msg)
        if take != "runs" and (each.way not in {"more", "less"} or isinstance(each.value, str)) and take != "count":
            msg = f"Compare {take} with more or less and a number"
            raise HeinzelError(msg)
        if take in {"cpu", "memory"} and each.back is None and isinstance(each.value, int | float):
            by = 0.9 if each.way == "more" else 1.1
            kept = replace(kept, back=round(each.value * by, 2))
        return kept

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        del keep
        name, take = str(each.spec["program"]).casefold(), each.spec["take"]
        mine = [one for one in _running(look) if (one.info["name"] or "").casefold() == name]
        value: Literals
        if take == "runs":
            return Value(bool(mine), shown="it runs" if mine else "it does not run")
        if take == "count":
            value = len(mine)
        elif take == "memory":
            value = round(sum(_of(one, "memory") for one in mine), 1)
        else:
            value = _cpu(look, name, mine)
        return Value(value)

    @override
    def named(self, each: Comparison) -> str:
        return self.subject(each, "", "en")

    @override
    def subject(self, each: Comparison, place: str, language: "Language") -> str:
        del place
        name = {"en": f"“{each.spec['program']}”", "de": f"„{each.spec['program']}“"}[language]
        return {
            "runs": {"en": f"{name} running on your Mac", "de": f"dass {name} auf deinem Mac läuft,"},
            "count": {"en": f"the number of running {name}", "de": f"die Zahl der laufenden {name}"},
            "cpu": {
                "en": f"the use of one core by {name}, in percent,",
                "de": f"die Last eines Kerns durch {name} in %",
            },
            "memory": {"en": f"the memory of {name}, in percent,", "de": f"der Speicher von {name} in %"},
        }[str(each.spec["take"])][language]

    @override
    def clause(self, each: Comparison, place: str, language: "Language") -> str:
        if each.spec["take"] != "runs":
            return ""
        yes = each.value is (each.way == "is")
        return {
            "en": f"“{each.spec['program']}” {'runs' if yes else 'does not run'} on your Mac",
            "de": f"„{each.spec['program']}“ auf deinem Mac {'' if yes else 'nicht '}läuft",
        }[language]


def _running(look: Look) -> list[psutil.Process]:
    """The programs of this user, listed once for all rules."""
    there = look.answers.get("programs")
    if there is not None and there[0] == look.now:
        return cast("list[psutil.Process]", there[1])
    me, mine = os.getuid(), list[psutil.Process]()
    for each in psutil.process_iter(["name", "uids", "status"]):
        uids = each.info["uids"]
        if uids is not None and uids.real == me and each.info["status"] != psutil.STATUS_ZOMBIE:
            mine.append(each)
    look.answers["programs"] = (look.now, mine)
    return mine


def _of(one: psutil.Process, what: str) -> float:
    with contextlib.suppress(psutil.Error, OSError):
        if what == "memory":
            return float(one.memory_percent())
        user, system, *_ = cast("tuple[float, ...]", one.cpu_times())
        return user + system
    return 0.0


def _cpu(look: Look, name: str, mine: list[psutil.Process]) -> float:
    """How much of one core they took since the look before.

    Raises:
        HeinzelError: If there was none: the first look only begins to count.
    """
    if look.trial and f"cpu\0{name}" not in look.answers:
        look.answers[f"cpu\0{name}"] = (look.now, (monotonic(), _used(mine)))
        sleep(_A_MOMENT)
    key, clock, now = f"cpu\0{name}", monotonic(), _used(mine)
    before = look.answers.get(key)
    look.answers[key] = (look.now, (clock, now))
    if before is None or not timedelta(0) <= look.now - before[0] < _MEASURED:
        msg = "hz has just begun to measure it"
        raise HeinzelError(msg)
    since, then = cast("tuple[float, dict[tuple[int, float], float]]", before[1])
    took = sum(max(0.0, used - then.get(one, 0.0)) for one, used in now.items())
    return round(100 * took / max(clock - since, 0.1), 1)


def _used(mine: list[psutil.Process]) -> dict[tuple[int, float], float]:
    """The seconds of a core each of them took since it began; one that ended meanwhile is left out."""
    used = dict[tuple[int, float], float]()
    for one in mine:
        with contextlib.suppress(psutil.Error, OSError):
            used[one.pid, one.create_time()] = _of(one, "cpu")
    return used


__all__ = ["ProgramSource", "VariableSource"]
