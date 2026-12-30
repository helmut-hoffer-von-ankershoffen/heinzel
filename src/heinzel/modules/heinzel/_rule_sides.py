"""The one toggle of a task: it runs on a schedule or on a trigger, never on both (ADR 0264).

The side that is not chosen is kept beside it, so that switching to and fro loses nothing. `JobWhen` itself holds that
only one of them counts; this file only says what the other becomes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._rule_ends",
    "heinzel.modules.heinzel._session_bodies",
]

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_fields import as_read, beside, on_a_trigger
from heinzel.modules.heinzel._job_models import HeinzelJob, HeinzelJobs, JobView, JobWhen
from heinzel.modules.heinzel._rule_ends import ends_beside, ends_of, ends_on_trigger
from heinzel.modules.heinzel._rule_models import Aside, Rule, rule_in
from heinzel.modules.heinzel._session_bodies import immutable_body

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionEvent, SessionWriter
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._model import BaseModel


def mark_of(job: HeinzelJob) -> "dict[str, JsonValue]":
    """What the record of a run's start says when the task is on a trigger (`_rule_marks`), as it is at that moment."""
    return {"by_rule": True} if rule_in(job.when) is not None else {}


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
    kept = ends_on_trigger(before) if "count" in kind.model_fields else {}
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
    now = type(before).model_validate({**times, **({} if "once" in times else ends_of(before))})
    return with_rule_beside(before, now)


def with_rule_beside[W: JobWhen | None](before: JobWhen | None, now: W) -> W:
    """New times, with the rule the task had until now kept beside them, and its end if they can have none."""
    if now is None or now.rule is not None or (rule := rule_of(before)) is None:
        return now
    return now.model_copy(update={"aside": Aside(rule=rule, schedule=ends_beside(before, now))})


_ON_A_TRIGGER: Final = "on a trigger"
LEFT_OUT: Final = "Left out here"
_LEFT_OUT: Final = f"{LEFT_OUT}: it runs on a trigger, which is its person's own."


def for_others[W: JobWhen](when: W, words: Callable[[W], str]) -> str:
    """When a task runs, for whoever is not its person: a rule names their places. `words`: of its times."""
    return _ON_A_TRIGGER if rule_in(when) is not None else words(when)


def title_for_others(job: HeinzelJob) -> str:
    """What a job is called, for whoever is not its person: the title of one on a trigger may name a place of theirs."""
    return LEFT_OUT if rule_in(job.when) is not None else job.title


def without_rules(jobs: HeinzelJobs) -> HeinzelJobs:
    """The jobs for whoever is not their person: no rule, no words and no run of one, and no question about one.

    When a job on a trigger ran says when its person came or left.
    """

    def bare(each: JobView) -> JobView:
        when = each.job.when
        if rule_in(when) is None:
            job = each.job.model_copy(update={"when": when.model_copy(update={"aside": None})})
            return each.model_copy(update={"job": job})
        job = each.job.model_copy(update={"when": JobWhen(), "title": LEFT_OUT, "task": _LEFT_OUT})
        return each.model_copy(update={"job": job, "last_run": None})

    asks = [each for each in jobs.asks if not _names_a_rule(each.model_dump())]
    return jobs.model_copy(update={"jobs": [bare(each) for each in jobs.jobs], "asks": asks})


def _names_a_rule(said: object) -> bool:
    if isinstance(said, dict):
        return any(
            (name == "rule" and each is not None) or _names_a_rule(each)
            for name, each in cast("dict[str, object]", said).items()
        )
    return isinstance(said, list) and any(map(_names_a_rule, cast("list[object]", said)))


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


__all__ = [
    "LEFT_OUT",
    "all_beside",
    "for_others",
    "job_in",
    "mark_of",
    "on_schedule",
    "on_trigger",
    "rule_of",
    "times_of",
    "title_for_others",
    "with_rule_beside",
    "without_rules",
]
