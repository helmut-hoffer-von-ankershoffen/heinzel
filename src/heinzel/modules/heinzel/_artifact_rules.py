"""Which number of a value counts for a rule, and which rule speaks (ADR 0238). Nothing here reads or sends.

Only a day or an hour that is over counts, so the running one never rings. Of all rules on one number that hold, the
strongest speaks alone, once for each hour. A failed look is no number.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._said_language",
]

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Final, Literal

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_models import Page, Row, Rule
from heinzel.modules.heinzel._artifact_word import Span, counted_by, limits
from heinzel.modules.heinzel._said_language import named as language_named

_RUNNING: Final = ("running", "partial", "incomplete")
_DAY: Final = timedelta(days=1)
_HOUR: Final = timedelta(hours=1)
_MONTH: Final = timedelta(days=28)
"""The shortest one."""
_ENOUGH: Final = 3


@dataclass(frozen=True, slots=True)
class Last:
    """The newest number that counts."""

    number: float
    start: datetime | None
    """When its hour or day began; None for a value without a time."""
    end: datetime | None
    per: Span | None = None


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _moment(value: object) -> datetime | None:
    if not isinstance(value, str) or len(value) < len("2027-01-31"):
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.astimezone()


def time_column(rows: Sequence[Row]) -> str | None:
    return next((name for name in rows[-1] if all(_moment(row.get(name)) is not None for row in rows)), None)


def number_column(rows: Sequence[Row], wanted: str) -> str | None:
    """The column a rule is about: the one it names, else the only one with numbers; None when hz can't tell.

    Any row may show it: the number of the hour that is still running is often not there yet.
    """
    found = dict.fromkeys(name for row in rows for name, value in row.items() if _number(value) is not None)
    if wanted:
        return wanted if wanted in found else None
    return next(iter(found)) if len(found) == 1 else None


def _starts(rows: Sequence[Row]) -> list[datetime]:
    """When the rows begin, each time once."""
    if not rows or (time := time_column(rows)) is None:
        return []
    return sorted({at for row in rows if (at := _moment(row.get(time))) is not None})


def _seen_step(rows: Sequence[Row]) -> timedelta | None:
    """How long one row is: the shortest way to the next; one row alone doesn't show it."""
    return min((later - earlier for earlier, later in pairwise(_starts(rows))), default=None)


def _step(rows: Sequence[Row]) -> timedelta | None:
    """How long one row is; of one row alone it is guessed: one that begins at midnight is a day."""
    if (seen := _seen_step(rows)) is not None or not (starts := _starts(rows)):
        return seen
    alone = starts[0].astimezone()
    return None if alone.minute or alone.second else _HOUR if alone.hour else _DAY


def span_of(rows: Sequence[Row]) -> Span | None:
    """Over which time each row counts; None when it is another one, or hz can't tell."""
    step = _step(rows)
    if step is None:
        return None
    if step == _HOUR:
        return "hour"
    near = _HOUR  # when the clock is changed
    if _MONTH - near <= step <= _MONTH + 3 * _DAY + near:
        return "month"
    return "day" if abs(step - _DAY) <= near else "week" if abs(step - 7 * _DAY) <= near else None


def _seen_span(rows: Sequence[Row]) -> Span | None:
    return None if _seen_step(rows) is None else span_of(rows)


_FITS: Final[Mapping[Span, tuple[timedelta, timedelta]]] = {
    "hour": (_HOUR, _DAY - _HOUR),
    "day": (_DAY - _HOUR, 7 * _DAY - _HOUR),
    "week": (7 * _DAY - _HOUR, _MONTH - _HOUR),
    "month": (_MONTH - _HOUR, 12 * _MONTH),
}
"""How far apart such rows may be: one after the other, or with gaps up to where the next longer time begins."""


def fits(said: Span, rows: Sequence[Row]) -> bool:
    """Whether these rows can be hours, days, weeks or months, as `said`; yes when nothing shows it.

    Days begin at the same time of day. So rows that don't are hours, however far apart: some tools leave out an hour
    in which nothing was.
    """
    if (step := _seen_step(rows)) is None:
        return True
    if (
        said == "hour"
        and step >= _HOUR
        and all(
            len({(at.hour, at.minute) for at in clocks}) > 1
            for clocks in ([each.astimezone(zone) for each in _starts(rows)] for zone in (None, UTC))
        )
    ):
        return True
    return _FITS[said][0] <= step < _FITS[said][1]


def shows_another(said: Span, rows: Sequence[Row]) -> bool:
    """Whether a rule that stands has to end: at least three rows agree that they are of another time."""
    return len(_starts(rows)) >= _ENOUGH and not fits(said, rows)


def by_their_time(  # noqa: PLR0913, PLR0917 - what it was, what it is, and what they said
    page: Page,
    before: Page | None,
    told: Sequence[Rule],
    rows: Mapping[str, Sequence[Row]],
    was: Mapping[str, Sequence[Row]],
    message: str,
) -> Page:
    """The page with the time of each rule kept: below 2 in an hour is never looked for in a whole day.

    A rule that stood before keeps its time, unless they name another one together with its number. `told`: the rules
    their person asks for in `message`. `rows`: what each value shows now; `was`: what it showed before.

    Raises:
        HeinzelError: If a rule would count by another time than its person said; the text is for the model.
    """
    rules = list[Rule]()
    for rule in page.rules:
        now = rows.get(rule.value, [])
        stood = next((each for each in before.rules if each.is_like(rule)), None) if before is not None else None
        asked = stood is None or any(map(rule.is_like, told))
        said = counted_by(message, rule.limit, beside=stood is not None) if asked else None
        named = said if said != "unclear" else None
        had = (stood.per or _seen_span(was.get(rule.value, []))) if stood is not None else None
        if (per := named or had) is not None and not fits(per, now):
            raise HeinzelError((_OTHER if named else _STANDS).format(value=rule.value, said=per))
        if per is not None and now and time_column(now) is None:
            per = None  # one number without a time: hz can't say over which time it counts
        new = {} if stood is not None and stood.language else {"language": language_named(message)}
        rules.append(rule.model_copy(update={"per": per or _seen_span(now), **new}))
    return page.model_copy(update={"rules": rules})


_OTHER: Final = (
    "Your person counts by the {said}, and {value} has not one row for each {said}. Leave {value} as it is and add one "
    "more value to data, like prs_per_{said}: the same tool, with its args for one row each {said}. Name that one in "
    "the rule. If no tool of yours can count by the {said}, tell them so"
)
_STANDS: Final = (
    "Your person has a rule on {value} that counts by the {said}, so {value} keeps one row for each {said}. Leave it "
    "as it is, and add what you want to show as one more value with a name of its own"
)


def another_number(page: Page, before: Page | None, message: str) -> str:
    """What to ask back when a new rule is about another number than the person means; else empty.

    They said 0 and the rule has below 1, or they said “it” and it is on another value than their rules so far, or
    they want an alert and the rule has a notice.
    """
    new = [rule for rule in page.rules if before is None or not any(map(rule.is_like, before.rules))]
    for rule in new:  # a quiet notice in place of an alert would go unseen, and nobody would know why
        other: Literal["notice", "alert"] = "notice" if rule.do == "alert" else "alert"
        if rule.limit in limits(message, other) and rule.limit not in limits(message, rule.do):
            word = "alert them" if other == "alert" else "tell them"
            return f"Your person asked you to {word} at {rule.limit:g} and your rule has do={rule.do}: write do={other}"
    kept = {(rule.do, rule.limit) for rule in page.rules if not rule.asks}
    for rule in page.rules:
        said = limits(message, rule.do) if rule.asks else {}
        if said and rule.limit not in said and not any((rule.do, each) in kept for each in said):
            number, way = next(iter(said.items()))
            return (
                f"Your person said {number:g} and your rule has {rule.way}={rule.limit:g}: write {way or 'equals'}="
                f"{number:g}, their own number. Only if you mean yours, say it again as it is"
            )
    old = [rule for rule in before.rules if not rule.asks] if before is not None else []
    times = {rule.value: counted_by(message, rule.limit) for rule in new}
    if unclear := next((rule for rule in new if times[rule.value] == "unclear"), None):
        return (
            f"Your person names more than one time, or one hz can't compare. Over which one do they count "
            f"{unclear.limit:g}: one hour, day, week or month? The rule needs a value with one row for each. If "
            f"you can't tell, ask them. Only if {unclear.value} is surely right, say it again as it is"
        )
    if not old or not new or {rule.value for rule in old} & {rule.value for rule in new} or any(times.values()):
        return ""
    return (
        f"Their other rule is on {old[-1].value}, so “it” is that number: name {old[-1].value} in this rule too. "
        f"Only if they mean {new[0].value}, say it again as it is"
    )


def _end(start: datetime, per: Span | None, step: timedelta | None) -> datetime:
    """When the time that began then is over: a day at the next midnight, also when the clock is changed on it."""
    if per is None or per == "hour":
        return start + (_HOUR if per else step or timedelta())
    here = start.astimezone().replace(tzinfo=None)
    if here.hour or here.minute:  # of another place
        return start + {"day": _DAY, "week": 7 * _DAY, "month": _MONTH + 3 * _DAY}[per]
    if per == "month":
        return here.replace(year=here.year + here.month // 12, month=here.month % 12 + 1).astimezone()
    return (here + (_DAY if per == "day" else 7 * _DAY)).astimezone()


def last_full(rows: Sequence[Row], wanted: str, as_of: datetime, per: Span | None = None) -> Last | None:
    """The number of the last hour or day that is over; None when there is none. `per`: the time its rule has."""
    if not rows or (column := number_column(rows, wanted)) is None:
        return None
    over = [row for row in rows if not any(row.get(name) is True for name in _RUNNING)]
    if (time := time_column(rows)) is None:
        number = _number(over[-1].get(column)) if over else None
        return None if number is None else Last(number, None, None)
    step, per, found = _step(rows), per or span_of(rows), list[Last]()
    for row in over:
        start, number = _moment(row.get(time)), _number(row.get(column))
        if start is None or number is None:
            continue
        end = _end(start, per, step)
        if end <= as_of:
            found.append(Last(number, start, end, per))
    return max(found, key=lambda each: each.start or as_of) if found else None


def strongest(rules: Iterable[Rule], number: float) -> Rule | None:
    """The rule that speaks: an alert before a notice, and of two of a kind the one that says more."""
    hold = [rule for rule in rules if not rule.asks and rule.holds(number)]
    return min(
        hold, key=lambda rule: (rule.do != "alert", rule.way != "equals", abs(number - rule.limit)), default=None
    )


__all__ = [
    "Last",
    "another_number",
    "by_their_time",
    "fits",
    "last_full",
    "number_column",
    "shows_another",
    "span_of",
    "strongest",
    "time_column",
]
