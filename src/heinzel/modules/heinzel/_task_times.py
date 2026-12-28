"""No time stands in what a job does: hz knows when it runs, and the text would say the old one after a change.

"Every Sunday at 18:00, ask Mira …" stayed so when the job was moved to 18:30, and its page showed both. What a Heinzel
writes as a task is therefore freed of the job's own times. Any other time stays: "the train leaves at 18:05" is what
the job is about. What the person types on the page is theirs, letter for letter. A file of its own, which no published
hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen

_DAYS: Final = {
    "mon": ("monday", "montag"),
    "tue": ("tuesday", "dienstag"),
    "wed": ("wednesday", "mittwoch"),
    "thu": ("thursday", "donnerstag"),
    "fri": ("friday", "freitag"),
    "sat": ("saturday", "samstag", "sonnabend"),
    "sun": ("sunday", "sonntag"),
}
_WORK: Final = ("mon", "tue", "wed", "thu", "fri")
_NAMED: Final = {word: day for day, words in _DAYS.items() for word in words}
_DAY: Final = "|".join(_NAMED)
_EVERY: Final = r"(?:every|each|on|jeden|jede|jedes|immer|am)\s+"
_CLOCK: Final = (
    r"(?:(?:always\s+|immer\s+)?(?:at|around|um|gegen)\s+)"
    r"(?P<hour{n}>[01]?\d|2[0-4])(?:[:.](?P<minute{n}>[0-5]\d))?"
    r"(?:\s*(?P<half{n}>am|pm|a\.m\.|p\.m\.))?(?:\s*(?:o'clock|uhr))?(?![\w:.]*\d)"
)
_WHICH_DAYS: Final = (
    rf"(?P<days{{n}}>{_EVERY}(?:{_DAY})s?(?:\s*(?:,|and|und|&)\s*(?:{_DAY})s?)*|(?:{_DAY})s(?=\W))"
    r"|(?P<daily{n}>(?:every|each)\s+(?:single\s+)?(?:day|morning|noon|afternoon|evening|night)|daily|täglich|"
    r"jeden\s+(?:tag|morgen|mittag|nachmittag|abend)|jede\s+nacht)"
    r"|(?P<work{n}>(?:every|each|on)\s+(?:weekdays?|workdays?|working\s+days?)|werktags|an\s+(?:werktagen|wochentagen))"
    r"|(?P<often{n}>(?:every|alle)\s+(?P<count{n}>\d+)\s+(?P<unit{n}>minutes?|minuten|hours?|stunden)"
    r"|every\s+(?:half\s+(?:an\s+)?)?hour|hourly|stündlich|jede\s+(?:halbe\s+)?stunde|jede\s+halbe\s+stunde)"
)
_BEGINS: Final = r"(?:^|(?<=[.!?:;]\s)|(?<=\n))"
_BOTH: Final = re.compile(
    rf"(?:(?:{_WHICH_DAYS.replace('{n}', '1')})\s*,?\s*{_CLOCK.replace('{n}', '1')}"
    rf"|{_CLOCK.replace('{n}', '2')}\s*,?\s*(?:{_WHICH_DAYS.replace('{n}', '2')}))",
    re.IGNORECASE,
)
_DAYS_ALONE: Final = _WHICH_DAYS.replace("{n}", "3")
_LAST: Final = _WHICH_DAYS.replace("{n}", "4")
_AT_AN_END: Final = re.compile(rf"{_BEGINS}(?:{_DAYS_ALONE})(?=\W)|(?:{_LAST})(?=\s*(?:[.!?;]|$))", re.IGNORECASE)
_FIRST: Final = re.compile(rf"{_BEGINS}{_CLOCK.replace('{n}', '5')}", re.IGNORECASE)
_ANYWHERE: Final = re.compile(rf"(?<!\w){_CLOCK.replace('{n}', '5')}", re.IGNORECASE)


def _part(found: re.Match[str], name: str) -> str:
    """One named piece, whichever of the ways to say it was met."""
    return next((said for n in "12345" if (said := found.groupdict().get(f"{name}{n}"))), "").casefold()


def _clock(found: re.Match[str]) -> str | None:
    if not (hour := _part(found, "hour")):
        return None
    at, half = int(hour), _part(found, "half").replace(".", "")
    at = at % 12 + 12 * (half == "pm") if half else at
    return f"{at % 24:02d}:{_part(found, 'minute') or '00'}"


def _fits(found: re.Match[str], when: "JobWhen") -> bool:
    """Whether these words say when `when` runs, and not another time the job is about."""
    clock = _clock(found)
    if clock is not None and clock not in when.times:
        return False
    if days := _part(found, "days"):
        return {_NAMED[day] for day in re.findall(_DAY, days)} == set(when.days)
    if _part(found, "daily"):
        return bool(when.times) and not when.days and not getattr(when, "of_month", None)
    if _part(found, "work"):
        return set(when.days) == set(_WORK)
    if often := _part(found, "often"):
        half = "half" in often or "halbe" in often
        count, unit = int(_part(found, "count") or 1), _part(found, "unit")
        return when.every_minutes == (30 if half else count if unit.startswith("minute") else 60 * count)
    return clock is not None


def _pieces(text: str, when: "JobWhen", earlier: "Sequence[JobWhen]") -> Iterator[tuple[int, int]]:
    # A clock time alone in the middle may be what the job is about; the one it has just been moved from is not.
    for shape, whens in (
        (_BOTH, [when, *earlier]),
        (_AT_AN_END, [when, *earlier]),
        (_FIRST, [when]),
        (_ANYWHERE, earlier),
    ):
        for found in shape.finditer(text):
            if any(_fits(found, each) for each in whens):
                yield found.span()


def without_times(task: str, when: "JobWhen", *earlier: "JobWhen") -> str:
    """`task` without the words that say when it runs, or ran `earlier`; as it is when they are all there is."""
    left = task
    while piece := next(_pieces(left, when, earlier), None):
        begin, end = piece
        before, after = left[:begin], left[end:]
        starts = not before.strip() or before.rstrip(" ").endswith((".", "!", "?", ":", ";", "\n"))
        after = after.lstrip(" ,:-") if starts else after
        if starts and after:
            after = after[0].upper() + after[1:]
        elif not starts:
            before = before.rstrip(" ,")
            after = after if not after or after[0] in ".,;:!?)\n" else f" {after.lstrip()}"
        left = before + after
    return left if re.search(r"\w", left) else task


def timeless(job: "HeinzelJob", *earlier: "JobWhen") -> "HeinzelJob":
    """`job` with a task that says no time of its own, neither of today nor of `earlier`."""
    task = without_times(job.task, job.when, *(each for each in earlier if each != job.when))
    return job if task == job.task else job.model_copy(update={"task": task})


def freed(job: "HeinzelJob", fields: "dict[str, Any]") -> "dict[str, Any]":
    """What a Heinzel would change of `job`, with a task that says neither the times it has nor the new ones."""
    if not {"task", "when"} & set(fields):
        return fields
    after = type(job).model_validate(job.model_dump() | fields)
    task = timeless(after, job.when).task
    return fields if task == after.task else fields | {"task": task}


__all__ = ["freed", "timeless", "without_times"]
