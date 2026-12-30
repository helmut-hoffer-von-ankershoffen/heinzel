"""The toggle of a task turns it to its other side, and says in one sentence what became of its end (ADR 0264).

A press never makes a task go away that still runs: an end that has passed is dropped, and times that would never come
are refused.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._rule_ends",
    "heinzel.modules.heinzel._rule_sides",
]

from datetime import datetime
from typing import TYPE_CHECKING, Any

from heinzel import HeinzelError
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_times import moment_of, next_own
from heinzel.modules.heinzel._rule_ends import ends_of, ends_waiting, without_passed
from heinzel.modules.heinzel._rule_sides import on_schedule, on_trigger

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel.modules.heinzel._job_models import JobWhen
    from heinzel.modules.heinzel._rule_models import Rule


def to_trigger[W: JobWhen](when: W, rule: "Rule", now: datetime) -> tuple[W, str]:
    """The same task on a trigger, and what became of its end; no words when it just stays."""
    left, passed = without_passed(when, now)
    new = on_trigger(type(when), left, rule)
    if passed is not None:
        return new, _dropped(passed, now)
    waited = {name: said for name, said in ends_of(new).items() if name in ends_waiting(when)}
    return new, f"Its end counts again: {_in_words(waited, now)}." if waited and not ends_of(when) else ""


def to_schedule[W: JobWhen](when: W, now: datetime) -> tuple[W, str]:
    """The same task at the times it had, and what became of its end; no words when it just stays.

    Raises:
        HeinzelError: If it never had times, or none of them would come any more.
    """
    left, passed = without_passed(when, now)
    new = on_schedule(left)
    if isinstance(new, OwnWhen) and next_own(new, now) is None:
        if new.once is not None:
            msg = f"Its one moment has passed: {moment_of(new.once, now)}. Say its new times in the chat"
        else:
            msg = "None of its times would come before it ends. Say its new times or another end in the chat"
        raise HeinzelError(msg)
    if passed is not None:
        return new, _dropped(passed, now)
    if waits := ends_waiting(new):
        return new, f"One moment alone has no end, so its end waits with its trigger: {_in_words(waits, now)}."
    return new, ""


def _dropped(end: datetime, now: datetime) -> str:
    return f"Its end had passed, so it has none now: {moment_of(end, now)}."


def _in_words(ends: "Mapping[str, Any]", now: datetime) -> str:
    words = list[str]()
    if (count := ends.get("count")) is not None:
        words.append("once" if count == 1 else f"{count} times")
    if (until := ends.get("until")) is not None:
        words.append(f"until {moment_of(datetime.fromisoformat(str(until)), now)}")
    return ", ".join(words)


__all__ = ["to_schedule", "to_trigger"]
