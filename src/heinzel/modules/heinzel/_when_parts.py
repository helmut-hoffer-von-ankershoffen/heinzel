"""Times are two things: the time of the day, and the days (ADR 0220).

"Nine, on Mondays" changes both in one sentence, and "undo the days" means the days alone: it stays at nine. A record
holds the times whole, so a part that goes back is put into the times of today. Where that makes no times at all, such
as Mondays without a time, both go back, and hz's line names what stands.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
]

from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_times import when_of
from heinzel.modules.heinzel._said_changes import quoted
from heinzel.modules.heinzel._said_language import times

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import JobWhen

WHEN: Final = "when"
CLOCK: Final = "when.clock"
DAYS: Final = "when.days"
_FIELDS: Final = {
    CLOCK: ("times", "every_minutes", "first", "last", "it_is", "count", "until"),
    DAYS: ("days", "but", "every_weeks", "of_month", "not_on", "starts"),
}


def _once(when: Any) -> bool:  # noqa: ANN401 - a `JobWhen`, or none
    """Whether it is one moment, or a trigger: its day and its time are one thing."""
    return when is None or getattr(when, "once", None) is not None or getattr(when, "rule", None) is not None


def parts_of_when(was: Any, now: Any) -> frozenset[str]:  # noqa: ANN401 - each a `JobWhen`, or none
    """Which of the two are different; the whole where they can't be told apart."""
    if _once(was) or _once(now):
        return frozenset([WHEN])
    differ = [
        part
        for part, names in _FIELDS.items()
        if any(getattr(was, name, None) != getattr(now, name, None) for name in names)
    ]
    return frozenset(differ or [WHEN])


def when_with(then: "tuple[Any, str]", part: str, today: "tuple[Any, str]") -> "tuple[Any, str]":
    """The times of `today` with this `part` of them as it was `then`."""
    if _once(then[0]) or _once(today[0]):
        return then
    now = cast("JobWhen", today[0])
    names = [name for name in _FIELDS[part] if name in type(now).model_fields]
    try:
        made = type(now).model_validate(now.model_dump() | {name: getattr(then[0], name) for name in names})
    except ValidationError:
        return then  # days without a time are no times
    return made, when_of(made) if isinstance(made, OwnWhen) else when_in_words(made)


def comes_line(what: str, runs: str, language: str) -> str:
    """What the person reads where the times of something went back: when it comes now, in hz's own words."""
    if language == "German":
        return f"Rückgängig gemacht: {quoted(what, language)} kommt jetzt {times(language, runs)}."
    return f"Undone: {quoted(what, language)} comes {runs} now."


__all__ = ["CLOCK", "DAYS", "WHEN", "comes_line", "parts_of_when", "when_with"]
