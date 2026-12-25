"""The fields of a job: which are different, whether somebody else changed them, and how they are stored (ADR 0198).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_times"]

from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

_LATER: Final = frozenset({"first", "last"})
"""Fields of a job's times that came after a release: they are stored when they say something, and only then."""


def as_stored(model: BaseModel) -> "JsonValue":
    """`model` as the journal keeps it, so that an hz from before a field was there can still read all that is older.

    It refuses a job with a field it doesn't know, and after an update that was taken back the jobs would be gone.
    """

    def known(value: "JsonValue") -> "JsonValue":
        if isinstance(value, dict):
            return {name: known(each) for name, each in value.items() if name not in _LATER or each is not None}
        return [known(each) for each in value] if isinstance(value, list) else value

    return known(model.model_dump(mode="json"))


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
