"""One value out of plain data, for a rule: the same reader for files and for the answers of tools (ADR 0264).

A way leads to it: names and positions. Of rows, `where` keeps those whose columns equal something, and `take` makes
one value of many. No pattern and no formula, so whoever wrote the data can change the value and nothing else.

What isn't surely a value is none: a sum over a cell that is no number is not known, never a little less. No message
repeats what stands in the data, for that may be a stranger's.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_words",
]

import math
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Final, cast

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._rule_models import Comparison, Literals, plain_number
from heinzel.modules.heinzel._rule_words import of_others

SHORT: Final = 200
"""How long a text is that a rule compares."""
_STEPS: Final = 12
_MOST_WHERE: Final = 6
_NAMED: Final = 12
_NUMBER: Final = 40
"""How long a cell with a number is at most."""
_NAME: Final = 40
TAKES: Final = ("count", "sum", "min", "max", "average", "first", "last")
MONTH, TODAY, YEAR = "$month", "$today", "$year"
_DAYS: Final = (MONTH, TODAY, YEAR)

_PLAIN: Final = re.compile(r"[+-]?\d+(?:\.\d+)?")
_GROUPED: Final = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?")
_GROUPED_BY_DOTS: Final = re.compile(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_COMMA: Final = re.compile(r"[+-]?\d+,\d+")
_MONEY: Final = re.compile(
    r"(?i)(?:^(?:[€$£¥]|eur\b|usd\b|gbp\b|chf\b)\s*)|(?:\s*(?:[€$£¥%]|\beur|\busd|\bgbp|\bchf)$)"
)
_CENTS: Final = re.compile(r"^\D*\d+\.\d{1,2}\D*$")
_CENTS_BY_COMMA: Final = re.compile(r"\d,\d{1,2}\D*$")
_ISO_DAY: Final = re.compile(r"(\d{4})[-/](\d{1,2})(?:[-/](\d{1,2}))?(?!\d)")
_DOTTED_DAY: Final = re.compile(r"(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})(?!\d)")
_SLASHED_DAY: Final = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?!\d)")
_YES: Final = frozenset({"true", "yes", "ja", "x"})
_NO: Final = frozenset({"false", "no", "nein", ""})


class NothingThereError(HeinzelError):
    """The way leads to nothing: refused when a rule is set, and not known later."""

    strange = True
    """Whether what it names instead may be a stranger's words; the source that knows better says so."""


@dataclass(slots=True)
class Table:
    """Rows with named columns, from a CSV or a table in Markdown: every cell is text."""

    columns: list[str]
    rows: list[dict[str, object]]
    comma: bool = False
    """Whether the comma is the decimal sign in it."""


@dataclass(frozen=True, slots=True)
class Wanted:
    """Which value of the data a rule asks for."""

    way: tuple[str | int, ...] = ()
    where: Mapping[str, object] = field(default_factory=dict[str, object])
    take: str = ""


@dataclass(slots=True)
class _Many:
    """What a way led to when it went through rows: a value of each."""

    values: list[object]
    comma: bool


def wanted(spec: Mapping[str, Any]) -> tuple[Wanted, dict[str, Any]]:
    """What `way`, `where` and `take` of a source ask for, and the same as hz keeps it.

    Raises:
        HeinzelError: If they are not written as they should be.
    """
    way, where, take = _way(spec.get("way")), spec.get("where"), spec.get("take", "")
    if where is None:
        where = {}
    if (
        not isinstance(where, dict)
        or len(cast("dict[str, object]", where)) > _MOST_WHERE
        or not all(isinstance(each, str | int | float) for each in cast("dict[str, object]", where).values())
    ):
        msg = f'where is an object with up to {_MOST_WHERE} columns and what each equals: {{"category": "eating out"}}'
        raise HeinzelError(msg)
    fits = cast("dict[str, object]", where)
    if any(isinstance(each, str) and each.startswith("$") and each not in _DAYS for each in fits.values()):
        msg = f"In where only {', '.join(_DAYS)} stand for a time"
        raise HeinzelError(msg)
    if take in {"", "value", None}:
        take = ""
    elif take not in TAKES:
        msg = f"take is one of {', '.join(TAKES)}; without it, it is the value itself"
        raise HeinzelError(msg)
    kept = ({"way": list(way)} if way else {}) | ({"where": fits} if fits else {}) | ({"take": take} if take else {})
    return Wanted(way, fits, str(take)), kept


def _way(said: object) -> tuple[str | int, ...]:
    if said is None:
        return ()
    if isinstance(said, str):
        parts = [each for each in re.split(r"[./]|\[(-?\d+)\]", said.removeprefix("$")) if each]
        said = [int(each) if re.fullmatch(r"-?\d+", each) else each for each in parts]
    steps = cast("list[object]", said) if isinstance(said, list) else [said]
    if len(steps) > _STEPS or any(isinstance(each, bool) or not isinstance(each, str | int) for each in steps):
        msg = f'way is a list of up to {_STEPS} names and positions, like ["builds", 0, "state"]; -1 is the last one'
        raise HeinzelError(msg)
    return tuple(cast("list[str | int]", steps))


# The way --------------------------------------------------------------------------------------------------------------


def _names(them: Iterable[object], what: str) -> str:
    """The names that are there, short and in the frame of foreign data."""
    said = [clean_text(str(each))[:_NAME] for each in them]
    more = f" and {len(said) - _NAMED} more" if len(said) > _NAMED else ""
    return f"{what}:\n{of_others([', '.join(said[:_NAMED]) + more])}" if said else f"{what}: none"


def _rows(here: object) -> list[dict[str, object]] | None:
    """The rows, if it is a list of them."""
    if isinstance(here, Table):
        return here.rows
    if isinstance(here, _Many):
        here = here.values
    if not isinstance(here, list):
        return None
    many = cast("list[object]", here)
    return cast("list[dict[str, object]]", many) if all(isinstance(each, dict) for each in many) else None


def _column(columns: Collection[str], said: str) -> str:
    """How a column or field is really written.

    Raises:
        NothingThereError: If there is none.
    """
    if said in columns:
        return said
    alike = [each for each in columns if each.strip().casefold() == said.strip().casefold()]
    if len(alike) != 1:
        msg = f"There is no “{said[:_NAME]}”. {_names(columns, 'There are')}"
        raise NothingThereError(msg)
    return alike[0]


def _columns(here: object, rows: Sequence[Mapping[str, object]]) -> list[str]:
    return here.columns if isinstance(here, Table) else list(dict.fromkeys(name for row in rows for name in row))


def found_at(data: object, ask: Wanted, today: date) -> object:
    """What the way leads to: a value, a list, a table of the rows that fit, or a column of them.

    Raises:
        NothingThereError: If it leads to nothing.
    """
    here, left = data, dict(ask.where)
    for step in ask.way:
        rows = _rows(here)
        if left and rows is not None:
            here, left = _fitting(here, rows, left, today), {}
            rows = _rows(here)
        if isinstance(here, dict):
            fields = cast("dict[str, object]", here)
            here = fields[_column([str(name) for name in fields], str(step))]
        elif isinstance(step, int):
            here = _one_of(here, step)
        elif rows is not None:
            if not rows and not isinstance(here, Table):
                here = _Many([], comma=False)
                continue
            name = _column(_columns(here, rows), step)
            here = _Many([row.get(name) for row in rows], comma=_by_comma(here))
        else:
            msg = f"Nothing has names where “{step[:_NAME]}” is looked for: it is {_kind(here)}"
            raise NothingThereError(msg)
    if left:
        if (rows := _rows(here)) is None:
            msg = f"where goes with rows, and this is {_kind(here)}"
            raise NothingThereError(msg)
        here = _fitting(here, rows, left, today)
    return here


def _by_comma(here: object) -> bool:
    return isinstance(here, Table | _Many) and here.comma


def _one_of(here: object, at: int) -> object:
    many = here.rows if isinstance(here, Table) else here.values if isinstance(here, _Many) else here
    if not isinstance(many, list):
        msg = f"There is no position {at}: it is {_kind(here)}"
        raise NothingThereError(msg)
    them = cast("list[object]", many)
    if not -len(them) <= at < len(them):
        msg = f"there is no entry {at} in it now, for it has {len(them)}"
        raise HeinzelError(msg)
    if isinstance(here, Table):  # one row, with its columns even where it leaves some out
        return Table(here.columns, [here.rows[at]], here.comma)
    return _Many([them[at]], comma=True) if isinstance(here, _Many) and here.comma else them[at]


def _kind(here: object) -> str:
    if isinstance(here, Table | _Many | list):
        return "a list"
    return "an object with fields" if isinstance(here, dict) else "a single value"


def _fitting(here: object, rows: list[dict[str, object]], where: Mapping[str, object], today: date) -> object:
    """The rows in which each of these columns equals what stands beside it.

    Raises:
        HeinzelError: If there is no such column, or it is to be a day and holds none.
    """
    fits, comma = [True] * len(rows), _by_comma(here)
    for said, value in where.items():
        if not rows and not isinstance(here, Table):
            break
        name = _column(_columns(here, rows), said)
        if value in _DAYS:
            days = _days([row.get(name) for row in rows], name)
            fits = [
                so and day is not None and _within(day, str(value), today) for so, day in zip(fits, days, strict=True)
            ]
        else:
            cells = [(name in row, row.get(name)) for row in rows]
            fits = [
                so and there and _equals(cell, value, comma=comma)
                for so, (there, cell) in zip(fits, cells, strict=True)
            ]
    kept = [row for so, row in zip(fits, rows, strict=True) if so]
    return Table(here.columns, kept, here.comma) if isinstance(here, Table) else kept


def _equals(cell: object, value: object, *, comma: bool) -> bool:
    text = "" if cell is None else str(cell).strip().casefold()
    if isinstance(value, bool):
        return text in (_YES if value else _NO)
    if isinstance(value, int | float):
        return number_of(cell, comma=comma) == value
    return text == str(value).strip().casefold()


# Numbers and days -----------------------------------------------------------------------------------------------------


def number_of(cell: object, *, comma: bool = False) -> float | None:
    """The number in a cell, with money or percent beside it; `comma`: that is the decimal sign there.

    None if it is no number.
    """
    if isinstance(cell, bool) or cell is None:
        return None
    if isinstance(cell, int | float):
        return cell if math.isfinite(cell) else None
    text = str(cell).strip().replace("\u2212", "-").replace("\u00a0", " ")
    return _number_in(_MONEY.sub("", text).strip(), comma=comma) if len(text) <= _NUMBER else None


def _number_in(text: str, *, comma: bool) -> float | None:
    by_dots, by_commas = _GROUPED_BY_DOTS.fullmatch(text), _GROUPED.fullmatch(text)
    if by_commas and not comma:  # 1,234.50
        return float(text.replace(",", ""))
    if by_dots and (comma or not _PLAIN.fullmatch(text)):  # 1.234,50, or 1.234.567
        return float(text.replace(".", "").replace(",", "."))
    if _PLAIN.fullmatch(text):
        return float(text)
    if _COMMA.fullmatch(text):
        return float(text.replace(",", "."))
    return float(text.replace(",", "")) if by_commas else None


def comma_in(cells: Iterable[str], *, likely: bool = False) -> bool:
    """Whether the comma is the decimal sign in these cells; `likely`: it is where none of them tells."""
    by_dot = by_comma = False
    for each in (cell for cell in cells if len(cell) <= _NUMBER):
        by_dot = by_dot or _CENTS.match(each) is not None
        by_comma = by_comma or _CENTS_BY_COMMA.search(each) is not None
    return by_comma or likely if not by_dot else False


def _days(cells: Sequence[object], name: str) -> list[date | None]:
    """The day in each cell; None for an empty one.

    Raises:
        HeinzelError: If one holds no day, or it can be read in two ways.
    """
    slashed = [match for each in cells if (match := _SLASHED_DAY.match(str(each).strip())) is not None]
    first = any(int(each[1]) > 12 for each in slashed)  # noqa: PLR2004 - no month has that number
    second = any(int(each[2]) > 12 for each in slashed)  # noqa: PLR2004 - as above
    if slashed and first == second:
        msg = f"the days in “{name[:_NAME]}” can be read in two ways, as day/month or month/day"
        raise HeinzelError(msg)
    days = list[date | None]()
    for number, each in enumerate(cells, 1):
        if each is None or not str(each).strip():
            days.append(None)
            continue
        if (day := _day(each, day_first=first)) is None:
            msg = f"“{name[:_NAME]}” in row {number} is no day hz can read"
            raise HeinzelError(msg)
        days.append(day)
    return days


def _day(cell: object, *, day_first: bool) -> date | None:
    if isinstance(cell, date):
        return cell.date() if isinstance(cell, datetime) else cell
    text = str(cell).strip()
    if (moment := _of_moment(text)) is not None:
        return moment
    if match := _ISO_DAY.match(text):
        year, month, day = match[1], match[2], match[3] or "1"
    elif match := _DOTTED_DAY.match(text):
        day, month, year = match.groups()
    elif match := _SLASHED_DAY.match(text):
        day, month, year = match.groups() if day_first else (match[2], match[1], match[3])
    else:
        return None
    try:
        return date(_year(year), int(month), int(day))
    except ValueError:
        return None


def _of_moment(text: str) -> date | None:
    """The day of a moment with a zone on the person's clock; None for a plain day."""
    from heinzel.modules.heinzel._two_places import theirs  # noqa: PLC0415 - few data have such moments

    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return theirs(moment).date() if moment.tzinfo is not None else moment.date()


def _year(said: str) -> int:
    return int(said) if len(said) > 2 else 2000 + int(said)  # noqa: PLR2004 - 26 is 2026


def _within(day: date, time: str, today: date) -> bool:
    if time == TODAY:
        return day == today
    return day.year == today.year and (time == YEAR or day.month == today.month)


# One value ------------------------------------------------------------------------------------------------------------


def value_of(data: object, ask: Wanted, today: date) -> Literals:
    """The value a rule compares: yes or no, a number, or a short text.

    Raises:
        NothingThereError: If there is none.
    """
    here = found_at(data, ask, today)
    if not ask.take:
        if isinstance(here, Table) and ask.way and isinstance(ask.way[-1], int):
            raise NothingThereError(_names(here.columns, "That is a whole row. Name a column in way. There are"))
        one_row = bool(ask.where) or any(isinstance(each, int) for each in ask.way)
        if isinstance(here, _Many) and len(here.values) == 1 and one_row:
            return _single(here.values[0], comma=here.comma)
        if isinstance(here, Table):
            many = f"That is a table with {len(here.rows)} rows. Say in take what to make of them, and in way which"
            raise NothingThereError(_names(here.columns, f"{many} column. There are"))
        if isinstance(here, _Many | list):
            number = len(here.values if isinstance(here, _Many) else cast("list[object]", here))
            msg = f"That is a list of {number}. Say in take what to make of it: {', '.join(TAKES)}"
            raise NothingThereError(msg)
        return _single(here, comma=False)
    return _taken(here, ask.take)


def _single(value: object, *, comma: bool) -> Literals:
    if isinstance(value, dict):
        raise NothingThereError(_names(cast("dict[str, object]", value), "That has fields. Name one in way. There are"))
    if isinstance(value, list | Table | _Many):
        msg = f"That is a list. Say in take what to make of it: {', '.join(TAKES)}"
        raise NothingThereError(msg)
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        if not math.isfinite(value):
            msg = "it is no number that can be compared"
            raise HeinzelError(msg)
        return value
    if isinstance(value, date):
        return value.isoformat()
    text = "" if value is None else " ".join(clean_text(str(value)).split())
    if comma and (number := number_of(text, comma=True)) is not None:
        return number
    return text if len(text) <= SHORT else f"{text[: SHORT - 1]}…"


def _taken(here: object, take: str) -> Literals:
    """One value of many.

    Raises:
        HeinzelError: If they can't be made one now.
        NothingThereError: If they never can.
    """
    many = _entries(here)
    if take == "count":
        return len(many)
    if isinstance(here, Table):
        raise NothingThereError(_names(here.columns, f"To take the {take}, name a column in way. There are"))
    if not many and take != "sum":
        msg = "nothing in it fits now"
        raise HeinzelError(msg)
    if take in {"first", "last"}:
        return _single(many[0 if take == "first" else -1], comma=_by_comma(here))
    numbers = list[float]()
    for at, each in enumerate(many, 1):
        if (number := number_of(each, comma=_by_comma(here))) is None:
            msg = f"the {take} can't be made: entry {at} is no number"
            raise HeinzelError(msg)
        numbers.append(number)
    made = {"min": min, "max": max}.get(take, math.fsum)(numbers) if numbers else 0.0
    made = made / len(numbers) if take == "average" else made
    return int(made) if float(made).is_integer() else round(made, 6)


def _entries(here: object) -> list[object]:
    """What there are many of; the empty cells of a column are none.

    Raises:
        NothingThereError: If it is a single value.
    """
    if isinstance(here, _Many):
        return [each for each in here.values if each is not None and each != ""]
    if isinstance(here, Table):
        return cast("list[object]", here.rows)
    if isinstance(here, dict):
        return list(cast("dict[str, object]", here).values())
    if isinstance(here, list):
        return cast("list[object]", here)
    msg = "take goes with a list or with rows, and that is a single value"
    raise NothingThereError(msg)


def texts_of(data: object, ask: Wanted, today: date) -> list[str]:
    """The text of each row, line or entry the way leads to; a single value is one.

    Raises:
        HeinzelError: If it leads to nothing.
    """
    here = found_at(data, ask, today)
    many = (
        here.rows
        if isinstance(here, Table)
        else here.values
        if isinstance(here, _Many)
        else cast("list[object]", here)
        if isinstance(here, list)
        else [here]
    )
    return [text for each in many if (text := _as_text(each))]


def _as_text(each: object) -> str:
    if isinstance(each, dict):
        fields = cast("dict[str, object]", each)
        return "; ".join(
            f"{name}: {_as_text(value)}" for name, value in fields.items() if not (value is None or value == "")
        )
    if isinstance(each, list):
        return ", ".join(_as_text(one) for one in cast("list[object]", each))
    return "" if each is None else clean_text(str(each)).strip()


_TAKEN: Final[dict[str, tuple[str, str]]] = {
    "sum": ("the sum of", "die Summe von"),
    "min": ("the smallest", "das kleinste"),
    "max": ("the largest", "das größte"),
    "average": ("the average of", "der Durchschnitt von"),
    "first": ("the first", "das erste"),
    "last": ("the last", "das letzte"),
}
_TIMES: Final = {
    TODAY: ("today", "heute"),
    MONTH: ("in this month", "in diesem Monat"),
    YEAR: ("in this year", "in diesem Jahr"),
}


def in_a_phrase(spec: Mapping[str, Any], place: str, language: str) -> str:
    """What `way`, `where` and `take` ask for, as the beginning of a sentence. `place`: “in “spending.csv””."""
    de = language == "de"
    quoted = "„{}“" if de else "“{}”"
    way, where = cast("list[object]", spec.get("way") or []), cast("dict[str, object]", spec.get("where") or {})
    take = spec.get("take", "")
    name = quoted.format(".".join(str(step) for step in way)) if way else ""
    if take == "count":
        what = ("die Zahl der " if de else "the number of ") + (
            f"{'Einträge bei' if de else 'entries of'} {name}" if way else "Zeilen" if de else "rows"
        )
    elif take:
        what = f"{_TAKEN[take][de]} {name}".strip()
    else:
        what = name or ("der Wert" if de else "the value")
    said = list[str]()
    for column, value in where.items():
        each = quoted.format(column)
        if value in _DAYS:
            said.append(f"{each} {_TIMES[str(value)][1]} liegt" if de else f"{each} is {_TIMES[str(value)][0]}")
        else:
            shown = str(value).lower() if isinstance(value, bool) else quoted.format(value)
            said.append(f"{each} {shown} ist" if de else f"{each} is {shown}")
    only = (f" (nur wo {' und '.join(said)})" if de else f" (only where {' and '.join(said)})") if said else ""
    return f"{what} {place}{only}"


def refuse_a_clock(each: Comparison) -> None:
    """Refuse more or less than a text: only the clock is compared so.

    Raises:
        HeinzelError: If it is one.
    """
    if each.way in {"more", "less"} and isinstance(each.value, str):
        msg = "Compare it with a number, or with is"
        raise HeinzelError(msg)


def refuse_unlike(value: Literals, compared: Literals) -> None:
    """Refuse a comparison that this kind of value can never fulfil.

    Raises:
        HeinzelError: If yes or no is compared with a text or a number, or a number with a text.
    """
    wanted_ = compared if isinstance(compared, tuple) else (compared,)
    plain = isinstance(value, str) and value.casefold() in {"true", "false"}
    if any(isinstance(each, bool) for each in wanted_) and not isinstance(value, bool) and not plain:
        msg = "It is no yes or no, so compare it with a text or a number"
        raise HeinzelError(msg)
    if isinstance(value, bool) and not all(
        isinstance(each, bool) or str(each).strip().casefold() in {"true", "false"} for each in wanted_
    ):
        msg = "It is a yes or no: compare it with is and true or false"
        raise HeinzelError(msg)
    numbers = [each for each in wanted_ if isinstance(each, int | float) and not isinstance(each, bool)]
    texts = [each for each in wanted_ if isinstance(each, str) and plain_number(each) is None]
    if len(texts) == len(wanted_) and isinstance(value, int | float) and not isinstance(value, bool):
        msg = "It is a number, so compare it with a number"
        raise HeinzelError(msg)
    if numbers and isinstance(value, str) and value and plain_number(value) is None:
        msg = "It is a text and no number, so compare it with a text"
        raise HeinzelError(msg)


__all__ = [
    "TAKES",
    "NothingThereError",
    "Table",
    "Wanted",
    "comma_in",
    "found_at",
    "in_a_phrase",
    "number_of",
    "refuse_a_clock",
    "refuse_unlike",
    "texts_of",
    "value_of",
    "wanted",
]
