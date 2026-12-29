"""The one toggle of a task: it runs on a schedule or on a trigger, never on both (ADR 0264).

The side that is not chosen is kept beside it, so that switching to and fro loses nothing. `JobWhen` itself holds that
only one of them counts; this file only says what the other becomes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._session_bodies",
]

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_fields import as_read, beside, on_a_trigger
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._rule_models import Aside, Rule
from heinzel.modules.heinzel._session_bodies import immutable_body

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionEvent, SessionWriter
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._model import BaseModel


def times_of(when: JobWhen | None) -> dict[str, Any]:
    """The times of a task: those it runs at, or those it had before it ran on a trigger."""
    if when is None:
        return {}
    if when.rule is None:
        return when.schedule
    return dict(when.aside.schedule or {}) if when.aside is not None else {}


def rule_of(when: JobWhen | None) -> Rule | None:
    """The rule of a task: the one it runs by, or the one it had before it ran on a schedule."""
    if when is None:
        return None
    return when.rule if when.rule is not None else when.aside.rule if when.aside is not None else None


def on_trigger[W: JobWhen](kind: type[W], before: W | None, rule: Rule, ends: Mapping[str, Any] | None = None) -> W:
    """The same task on a trigger; its times wait beside it. `ends`: how often and until when, for its own schedule."""
    times = times_of(before)
    kept = {name: getattr(before, name, None) for name in ("count", "until")} if "count" in kind.model_fields else {}
    said = {name: value for name, value in {**kept, **(ends or {})}.items() if value is not None}
    return kind.model_validate({"rule": rule, "aside": Aside(schedule=times) if times else None, **said})


def on_schedule[W: JobWhen](before: W) -> W:
    """The same task at the times it had before.

    Raises:
        HeinzelError: If it never had any.
    """
    if before.rule is None:
        return before
    if not (times := times_of(before)):
        msg = "It never ran on a schedule; say its times first"
        raise HeinzelError(msg)
    ends = {} if "once" in times else {n: v for n in ("count", "until") if (v := getattr(before, n, None)) is not None}
    return type(before).model_validate({**times, **ends, "aside": Aside(rule=before.rule)})


def with_rule_beside[W: JobWhen | None](before: JobWhen | None, now: W) -> W:
    """New times, with the rule the task had until now kept beside them; None stays None."""
    if now is None or now.rule is not None or (rule := rule_of(before)) is None:
        return now
    return now.model_copy(update={"aside": Aside(rule=rule)})


def all_beside(writer: "SessionWriter", job: HeinzelJob) -> "dict[str, JsonValue]":
    """What stands beside the words of a job in their record, and its rule in a private body of its own."""
    if (rule := on_a_trigger(job)) is None:
        return beside(job)
    return {**beside(job), "trigger": immutable_body(writer, "job-rule", rule, control=True).model_dump(mode="json")}


def job_in(job: "type[BaseModel]", crud: "SessionCrud", session: str, event: "SessionEvent") -> "JsonValue":
    """The words of a job out of its record, with the rule that stands beside them. `job`: how the caller knows one."""
    stored = crud.read_body(session, event)
    trigger: JsonValue = None
    if isinstance(body := event.data.get("trigger"), dict):
        trigger = crud.read_body(session, event.model_copy(update={"data": body}))
    return as_read(job, stored, event.data, trigger if isinstance(trigger, dict) else None)


__all__ = ["all_beside", "job_in", "on_schedule", "on_trigger", "rule_of", "times_of", "with_rule_beside"]
