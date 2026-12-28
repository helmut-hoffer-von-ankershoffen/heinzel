"""Works out dates for a Heinzel: a term from a day, in words and exact (ADR 0214).

A model reads "within 14 days of the invoice" well and counts it badly: two runs of the same one were a day apart. So
hz counts, and says what it counted: the day, its weekday, how far it is from today, and for a term in months, which
day is its last. It knows no holidays, and says nothing of what a law makes of a Sunday.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import calendar
from datetime import date, timedelta
from typing import Final, Literal

from pydantic import Field

from heinzel import HeinzelError
from heinzel.spec._model import BaseModel

type Unit = Literal["days", "weeks", "months", "years"]

_IN_DAYS: Final[dict[str, int]] = {"days": 1, "weeks": 7}
_IN_MONTHS: Final[dict[str, int]] = {"months": 1, "years": 12}


class Term(BaseModel):
    """A term to count: so many days, weeks, months or years after a day, or before it."""

    day: date
    amount: int = Field(ge=0, le=5_000)
    unit: Unit
    before: bool = False


def counted(term: Term) -> date:
    """The day `term` leads to; from the 31st to a month with fewer days it is that month's last one.

    Raises:
        HeinzelError: If there is no such day in the calendar.
    """
    amount = -term.amount if term.before else term.amount
    try:
        if term.unit in _IN_DAYS:
            return term.day + timedelta(days=amount * _IN_DAYS[term.unit])
        month = term.day.year * 12 + term.day.month - 1 + amount * _IN_MONTHS[term.unit]
        year, month = month // 12, month % 12 + 1
        return date(year, month, min(term.day.day, calendar.monthrange(year, month)[1]))
    except (OverflowError, ValueError):
        msg = "That is outside the calendar"
        raise HeinzelError(msg) from None


def day_words(day: date) -> str:
    """A day with its weekday, as hz writes it for a model: Friday, 25 December 2026 (2026-12-25)."""
    return f"{day:%A}, {day.day} {day:%B} {day.year} ({day.isoformat()})"


def distance(day: date, today: date) -> str:
    """How far `day` is from `today`, in words."""
    days = (day - today).days
    if abs(days) <= 1:
        return ("yesterday", "today", "tomorrow")[days + 1]
    return f"in {days} days from today" if days > 0 else f"{-days} days ago"


def answered(term: Term, today: date) -> str:
    """What hz answers: the day, how far it is, and the last day of a term that begins with its first."""
    end = counted(term)
    unit = term.unit.removesuffix("s") if term.amount == 1 else term.unit
    way = "before" if term.before else "after"
    said = [f"{term.amount} {unit} {way} {day_words(term.day)} is {day_words(end)}, {distance(end, today)}."]
    if not term.before and term.amount:
        last = end - timedelta(days=1)
        said.append(
            f"If the term begins with {term.day.isoformat()} itself, as a contract does, its last day is "
            f"{day_words(last)}, {distance(last, today)}."
        )
    said.append(f"Today is {day_words(today)}. hz counts every day; it knows no holidays.")
    return " ".join(said)


__all__ = ["Term", "Unit", "answered", "counted", "day_words", "distance"]
