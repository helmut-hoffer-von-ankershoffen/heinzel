"""How often and until when a task runs, as it goes from a trigger to a schedule and back (ADR 0264).

The end is of the task, not of one of its two sides. This is all there is to say about it:

- An end that is named counts, whatever else the same change says.
- An end that is taken away is gone everywhere, also where it only waits.
- Else it stays. One moment alone can have none, so there the end waits with the rule until the trigger counts again.
- An end that has passed is not carried to another side: the toggle drops it and says so (`_rule_turn`); a Heinzel
  hears that it has to name another one or take it away (`_own_tools`).
- Undo writes back exactly what stood, also what waited.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._rule_models"]

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from heinzel.modules.heinzel._rule_models import Aside

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._job_models import JobWhen

ENDS: Final = ("count", "until")


def ends_of(when: "JobWhen | None") -> dict[str, Any]:
    """The ends a task says itself; a job has none."""
    return {name: said for name in ENDS if (said := getattr(when, name, None)) is not None}


def ends_on_trigger(when: "JobWhen | None") -> dict[str, Any]:
    """The ends it has once it runs on its trigger again: its own, else those that wait with the rule."""
    return {**ends_waiting(when), **ends_of(when)}


def ends_waiting(when: "JobWhen | None") -> "dict[str, JsonValue]":
    """The ends that wait with the rule while the task runs at times."""
    if when is None or when.rule is not None or when.aside is None:
        return {}
    return {name: said for name, said in (when.aside.schedule or {}).items() if name in ENDS}


def with_ends_beside[W: JobWhen | None](before: "JobWhen | None", now: W, named: Mapping[str, Any] | None = None) -> W:
    """The times of `now` with the ends that wait beside them; `named`: those a change says, None for one taken away."""
    if now is None or now.rule is not None or now.aside is None or now.aside.rule is None:
        return now
    said = {**(named or {})}
    waits: dict[str, Any]
    if getattr(now, "once", None) is not None:
        waits = {**ends_on_trigger(before), **said}
    else:  # they have ends of their own, and one that is named or taken away waits no more
        waits = {name: end for name, end in ends_waiting(before).items() if name not in {*said, *ends_of(now)}}
    kept: dict[str, JsonValue] = {
        name: end.isoformat() if hasattr(end, "isoformat") else end for name, end in waits.items() if end is not None
    }
    return now.model_copy(update={"aside": Aside(rule=now.aside.rule, schedule=kept or None)})


def without_passed[W: JobWhen](when: W, now: datetime) -> tuple[W, datetime | None]:
    """The same without an end that has passed, its own or one that waits; and that end."""
    if (own := getattr(when, "until", None)) is not None:
        return (when, None) if own > now else (when.model_copy(update={"until": None}), own)
    waits = ends_waiting(when)
    if when.aside is None or "until" not in waits or (end := datetime.fromisoformat(str(waits["until"]))) > now:
        return when, None
    left = {name: said for name, said in waits.items() if name != "until"}
    return when.model_copy(update={"aside": Aside(rule=when.aside.rule, schedule=left or None)}), end


__all__ = ["ends_of", "ends_on_trigger", "ends_waiting", "with_ends_beside", "without_passed"]
