"""How often and until when a task runs, as it goes from a trigger to a schedule and back (ADR 0264).

The end is of the task, not of one of its two sides, so it goes along. One moment alone can have no end beside it: then
the end of the trigger waits with that rule.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._job_models import JobWhen

ENDS: Final = ("count", "until")


def ends_of(when: "JobWhen | None") -> dict[str, Any]:
    """The ends a task says itself; a job has none."""
    return {name: said for name in ENDS if (said := getattr(when, name, None)) is not None}


def ends_on_trigger(when: "JobWhen | None") -> dict[str, Any]:
    """The ends it has once it runs on its trigger again: its own, else those that wait with the rule."""
    return {**_waiting(when), **ends_of(when)}


def ends_beside(before: "JobWhen | None", now: "JobWhen") -> "dict[str, JsonValue] | None":
    """The ends that wait with the rule while the task runs at the times of `now`; None without any."""
    if before is None:
        return None
    if before.rule is None:
        return _waiting(before) or None
    if getattr(now, "once", None) is None:
        return None
    return before.model_dump(mode="json", include={*ends_of(before)}) or None


def _waiting(when: "JobWhen | None") -> "dict[str, JsonValue]":
    if when is None or when.rule is not None or when.aside is None:
        return {}
    return {name: said for name, said in (when.aside.schedule or {}).items() if name in ENDS}


__all__ = ["ends_beside", "ends_of", "ends_on_trigger"]
