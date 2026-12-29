"""The fields of a job: which are different, whether somebody else changed them, and how they are stored (ADR 0198).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_day",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._one_day",
]

from typing import TYPE_CHECKING, Any, Final, cast, get_args

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._one_day import apart
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._job_models import HeinzelJob

_LATER: Final = frozenset(
    {
        "first",
        "last",
        "but",
        "thinking",
        "day",
        "until",
        "itself",
        "job_is",
        "heard",
        "skill",
        "rule",
        "aside",
    }
)
"""Fields that came after a release: they are stored when they say something, and only then."""
_ONLY_YES: Final = frozenset({"with_sound"})
"""Those of them that say nothing with a no."""
TRIGGER: Final = ("rule", "aside")
"""Those of its when that stand in a body of their own: a rule may name places and files."""
BESIDE: Final = ("thinking", "skill", "with_sound")
"""Those that stand beside the words of a job in its record."""


def as_stored(model: BaseModel, without: "Collection[str]" = ()) -> "JsonValue":
    """`model` as the journal keeps it, so that an hz from before a field was there can still read all that is older.

    It refuses a job with a field it doesn't know, and after an update that was taken back the jobs would be gone.
    `without`: its fields that stand elsewhere (`beside`).
    """

    def known(value: "JsonValue") -> "JsonValue":
        if isinstance(value, dict):
            return {
                name: known(each)
                for name, each in value.items()
                if (name not in _LATER or each is not None) and (name not in _ONLY_YES or each is True)
            }
        return [known(each) for each in value] if isinstance(value, list) else value

    return known(model.model_dump(mode="json", exclude=set(without)))


def beside(job: "HeinzelJob") -> "dict[str, JsonValue]":
    """What stands beside the words of a job in its record: its level (ADR 0203), skill (ADR 0237), sound, other days.

    An hz of before there were any reads the job without them, and chooses for itself.
    """
    said: dict[str, JsonValue] = {name: getattr(job, name, None) for name in BESIDE}  # one in memory may be from before
    said["with_sound"] = True if said["with_sound"] is True else None
    said["but"] = [{"day": f"{day}", "at": [*clocks]} for day, clocks in apart(job.when).items()] or None
    return {name: value for name, value in said.items() if value is not None}


def words_alone(job: "HeinzelJob") -> "JsonValue":
    """The words of a job without what stands `beside` them."""
    stored = cast("dict[str, Any]", as_stored(job, without=BESIDE))
    for later in ("but", *TRIGGER):
        stored["when"].pop(later, None)
    return stored


def on_a_trigger(job: "HeinzelJob") -> "dict[str, JsonValue] | None":
    """The rule of a job and its other side, which stand in a private body of their own; None without any.

    An hz of before there were any reads such a job without them: it then runs only when asked.
    """
    said = {name: each for name in TRIGGER if (each := getattr(job.when, name, None)) is not None}
    return {name: as_stored(each) for name, each in said.items()} or None


def as_read(
    job: type[BaseModel],
    stored: "JsonValue",
    record: "Mapping[str, JsonValue]",
    trigger: "Mapping[str, JsonValue] | None" = None,
) -> "JsonValue":
    """The words of a job with the level, the skill, the sound, the days and the rule that stand beside them.

    `job`: how this process knows one; one that began before an update has no such field, and there hz chooses.
    """
    if not isinstance(stored, dict):
        return stored
    said: dict[str, JsonValue] = {}
    if (level := record.get("thinking")) in get_args(Thinking) and "thinking" in job.model_fields:
        said["thinking"] = level
    if isinstance(skill := record.get("skill"), str) and "skill" in job.model_fields:
        said["skill"] = skill
    if record.get("with_sound") is True and "with_sound" in job.model_fields:
        said["with_sound"] = True
    when, days = stored.get("when"), record.get("but")
    if isinstance(when, dict) and days and "but" in JobWhen.model_fields:
        said["when"] = {**when, "but": days}
    if isinstance(when, dict) and trigger and "rule" in JobWhen.model_fields:
        said["when"] = {**when, **cast("dict[str, JsonValue]", said.get("when", {})), **trigger}
    return {**stored, **said}


class ChangedMeanwhileError(HeinzelError):
    """Words that were written over other ones than stand now; it says both, so that nothing is lost."""

    def __init__(self, now: str, yours: str, what: str = "role") -> None:
        """`what`: the field of the job, or `role`; whoever may not hear `now` is told without it."""
        super().__init__(
            f"Somebody changed this in the meantime, so yours is not saved. It is now: “{now}”. Yours: “{yours}”"
        )
        self.what = what


def different[M: BaseModel](was: M, new: M) -> dict[str, Any]:
    """The fields that are not the same, as they are in `new`."""
    return {name: getattr(new, name) for name in type(new).model_fields if getattr(was, name) != getattr(new, name)}


def still_as_seen[M: BaseModel](now: M, saw: M, new: M) -> None:
    """Refuse to write over what somebody else has just changed.

    Raises:
        ChangedMeanwhileError: If they did; it says both.
    """
    for name, wanted in different(saw, new).items():
        there = getattr(now, name)
        if there != wanted and there != getattr(saw, name):
            words = (when_in_words(there), when_in_words(wanted)) if name == "when" else (str(there), str(wanted))
            raise ChangedMeanwhileError(*words, name)
