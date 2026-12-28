"""A table a Heinzel writes as CSV: numbers are numbers, days are days, and hz works out the formulas (ADR 0236).

Excel works a formula out again when a number changes. hz works it out, too, so that the Heinzel sees the result, a
preview shows it, and a CSV, which has no formulas, gets the value. Only the few functions hz knows are taken: none of
them reads another file or the internet.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._make_words",
]

import csv
import io
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._make_words import clean

type Value = float | str | bool
type _Many = list[Value]
MOST_CELLS: Final = 100_000
_DEEPEST: Final = 60
_NOTHING: Final = 1e-9
_NUMBER: Final = re.compile(r"[-+]?\d{1,15}(\.\d+)?")
_COMMA: Final = re.compile(r"[-+]?\d{1,15}(,\d+)?")
_PERCENT: Final = re.compile(r"([-+]?\d{1,6}(?:[.,]\d+)?) ?%")
_TOKEN: Final = re.compile(
    r"\s*(?:(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)|\"((?:[^\"]|\"\")*)\"|(\$?[A-Za-z]{1,2}\$?\d{1,6})(?![\w(])"
    r"|([A-Za-z][A-Za-z.]*)|(<>|<=|>=|[-+*/^&=<>(),;:%]))"
)
FUNCTIONS: Final = (
    "SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA", "PRODUCT", "SUMPRODUCT", "ROUND", "ABS", "IF",
)  # fmt: skip


@dataclass(slots=True)
class Cell:
    """One cell."""

    value: Value | date
    formula: str = ""
    """Without its `=`; the value is what it comes to."""
    places: int = 0
    """How many digits behind the point are shown."""
    percent: bool = False


def column(number: int) -> str:
    """The letters of a column, from 0."""
    name = ""
    number += 1
    while number:
        number, rest = divmod(number - 1, 26)
        name = chr(65 + rest) + name
    return name


def sheet_of(text: str) -> list[list[Cell]]:
    """The cells of a table written as CSV, each formula worked out.

    Raises:
        HeinzelError: If it is too large, or a formula can't be worked out; the text says where.
    """
    text = clean(text).strip("\n")
    head = text.split("\n", 1)[0]
    mark = max(",;\t", key=head.count)
    rows = _rows(text, mark)
    while rows and not any(rows[-1]):
        rows.pop()
    if not rows or sum(map(len, rows)) > MOST_CELLS:
        msg = "The table is empty" if not rows else f"A table takes {MOST_CELLS:,} cells at most"
        raise HeinzelError(msg)
    cells = [[_cell(said, comma=mark == ";") for said in row] for row in rows]
    _Works(cells).all()
    return cells


def _rows(text: str, mark: str) -> list[list[str]]:
    """The cells as they are written. A comma within the brackets of a formula parts no cells, quoted or not."""
    rows, row, cell, quoted, deep, at = list[list[str]](), list[str](), "", False, 0, 0
    while at < len(text):
        sign = text[at]
        at += 1
        if quoted:
            if sign != '"':
                cell += sign
            elif text[at : at + 1] == '"':
                cell += sign
                at += 1
            else:
                quoted = False
        elif sign == '"' and not cell.strip():
            cell, quoted = "", True
        elif sign == "\n" or (sign == mark and not deep):
            row.append(cell)
            cell, deep = "", 0
            if sign == "\n":
                rows.append(row)
                row = []
        else:
            if cell.lstrip().startswith("="):
                deep = max(0, deep + (sign == "(") - (sign == ")"))
            cell += sign
    return [*rows, [*row, cell]]


def _cell(said: str, *, comma: bool) -> Cell:
    said = said.strip()
    if said.startswith("=") and len(said) > 1:
        return Cell("", said[1:].strip())
    if found := _PERCENT.fullmatch(said):
        number = found[1].replace(",", ".")
        return Cell(round(float(number) / 100, 12), places=len(number.partition(".")[2]), percent=True)
    plain = said.replace(",", ".") if comma and _COMMA.fullmatch(said) else said
    digits = plain.lstrip("+-")
    # A number that begins with 0 or + is one to dial or an id, such as 04109
    if _NUMBER.fullmatch(plain) and not said.startswith("+") and not re.match(r"0\d", digits):
        return Cell(float(plain), places=len(plain.partition(".")[2]))
    if re.fullmatch(r"\d{4}-\d\d-\d\d", said):
        try:
            return Cell(date.fromisoformat(said))
        except ValueError:
            pass
    return Cell(said)


class _Works:
    """Works out the formulas of one table."""

    def __init__(self, cells: list[list[Cell]]) -> None:
        self._cells, self._open, self._done = cells, set[tuple[int, int]](), set[tuple[int, int]]()

    def all(self) -> None:
        for y, row in enumerate(self._cells):
            for x, cell in enumerate(row):
                if cell.formula:
                    self._worked(x, y)

    def _worked(self, x: int, y: int) -> Cell | None:
        """The cell there, worked out.

        Raises:
            HeinzelError: If its formula can't be.
        """
        if not (0 <= y < len(self._cells) and 0 <= x < len(self._cells[y])):
            return None
        cell, here = self._cells[y][x], (x, y)
        if not cell.formula or here in self._done:
            return cell
        name = f"{column(x)}{y + 1}"
        if here in self._open or len(self._open) > _DEEPEST:
            msg = f"The formula in {name} goes round in a circle"
            raise HeinzelError(msg)
        self._open.add(here)
        try:
            reader = _Formula(cell.formula, self._at)
            cell.value = reader.value()
            cell.places = 0 if isinstance(cell.value, float) and reader.counts else reader.places
            cell.percent = reader.percent
        except HeinzelError as exc:
            if str(exc).startswith("The formula in"):
                raise
            msg = f"The formula in {name}, ={cell.formula[:80]}: {exc}"
            raise HeinzelError(msg) from None
        except (ArithmeticError, ValueError, RecursionError):
            msg = f"The formula in {name}, ={cell.formula[:80]}, comes to no number"
            raise HeinzelError(msg) from None
        self._open.discard(here)
        self._done.add(here)
        return cell

    def _at(self, x: int, y: int) -> Cell | None:
        return self._worked(x, y)


class _Formula:
    """Reads one formula and works it out."""

    def __init__(self, said: str, at: Callable[[int, int], Cell | None]) -> None:
        self._at, self._here = at, 0
        self.places, self.percent, self.counts = 0, False, False
        self._tokens = list[tuple[str, str]]()
        where = 0
        while where < len(said.rstrip()):
            found = _TOKEN.match(said, where)
            if found is None:
                msg = f"hz can't read “{said[where : where + 20]}”"
                raise HeinzelError(msg)
            kind = ("number", "text", "cell", "name", "sign")[(found.lastindex or 1) - 1]
            self._tokens.append((kind, found[found.lastindex or 1]))
            where = found.end()

    def value(self) -> Value:
        value = self._compare()
        if self._here < len(self._tokens):
            msg = f"hz can't read it from “{self._tokens[self._here][1]}” on"
            raise HeinzelError(msg)
        return value

    def _next(self, *signs: str) -> str:
        if self._here < len(self._tokens) and self._tokens[self._here][0] == "sign":
            sign = self._tokens[self._here][1]
            if sign in signs:
                self._here += 1
                return sign
        return ""

    def _compare(self) -> Value:
        left = self._joined()
        while sign := self._next("=", "<>", "<", ">", "<=", ">="):
            right = self._joined()
            # Words come after numbers, as in Excel, and large and small letters are the same
            one, other = (
                (
                    isinstance(each, str),
                    0.0 if isinstance(each, str) else float(each),
                    str(each).casefold() if isinstance(each, str) else "",
                )
                for each in (left, right)
            )
            left = {
                "=": one == other,
                "<>": one != other,
                "<": one < other,
                ">": one > other,
                "<=": one <= other,
                ">=": one >= other,
            }[sign]
        return left

    def _joined(self) -> Value:
        left = self._sum()
        while self._next("&"):
            left = shown(left) + shown(self._sum())
        return left

    def _sum(self) -> Value:
        left = self._product()
        while sign := self._next("+", "-"):
            right = _number(self._product())
            left = _number(left) + (right if sign == "+" else -right)
        return left

    def _product(self) -> Value:
        left = self._power()
        while sign := self._next("*", "/"):
            right = _number(self._power())
            if sign == "/" and not right:
                msg = "it divides by nothing"
                raise HeinzelError(msg)
            left = _number(left) * right if sign == "*" else _number(left) / right
        return left

    def _power(self) -> Value:
        left = self._signed()
        while self._next("^"):
            left = _number(left) ** _number(self._signed())
            if isinstance(left, complex):
                raise ArithmeticError  # noqa: TRY004 - no number comes of it
        return left

    def _signed(self) -> Value:
        if sign := self._next("-", "+"):
            signed = _number(self._signed())
            return -signed if sign == "-" else signed
        value = self._one()
        while self._next("%"):
            value = _number(value) / 100
        return value

    def _one(self) -> Value:
        if self._next("("):
            value = self._compare()
            self._close()
            return value
        kind, said = self._tokens[self._here] if self._here < len(self._tokens) else ("", "its end")
        self._here += 1
        if kind == "number":
            return float(said)
        if kind == "text":
            return said.replace('""', '"')
        if kind == "cell":
            return self._cell(*_place(said), alone=True)
        if kind == "name" and said.upper() in {"TRUE", "FALSE"}:
            return said.upper() == "TRUE"
        if kind == "name":
            return self._function(said.upper())
        msg = f"hz did not expect “{said}”"
        raise HeinzelError(msg)

    def _close(self) -> None:
        if not self._next(")"):
            msg = "a “)” is missing"
            raise HeinzelError(msg)

    def _cell(self, x: int, y: int, *, alone: bool) -> Value:
        cell = self._at(x, y)
        if cell is None or cell.value == "":
            return 0.0 if alone else ""
        if isinstance(cell.value, date):
            return float((cell.value - date(1899, 12, 30)).days)
        if isinstance(cell.value, float):
            self.places = max(self.places, 0 if cell.percent else cell.places)
        return cell.value

    def _function(self, name: str) -> Value:
        if name not in FUNCTIONS:
            msg = f"hz doesn't know {name}; it has {', '.join(FUNCTIONS)}, and + - * / ^ & and comparisons"
            raise HeinzelError(msg)
        if not self._next("("):
            msg = f"a “(” is missing after {name}"
            raise HeinzelError(msg)
        asked = list[_Many]()
        if not self._next(")"):
            asked.append(self._argument())
            while self._next(",", ";"):
                asked.append(self._argument())
            self._close()
        if not asked:
            msg = f"{name} needs something to work with"
            raise HeinzelError(msg)
        self.counts = self.counts or name in {"COUNT", "COUNTA"}
        value = _worked_out(name, asked)
        if name == "ROUND":
            self.places = max(0, int(_number(asked[1][0]))) if len(asked) > 1 else 0
        return value

    def _argument(self) -> _Many:
        """A range of cells, or one value.

        Raises:
            HeinzelError: If the range is too large.
        """
        if self._here + 2 < len(self._tokens) and [each[0] for each in self._tokens[self._here : self._here + 3]] == [
            "cell",
            "sign",
            "cell",
        ]:
            first, sign, last = (each[1] for each in self._tokens[self._here : self._here + 3])
            if sign == ":":
                self._here += 3
                (x1, y1), (x2, y2) = _place(first), _place(last)
                if (abs(x2 - x1) + 1) * (abs(y2 - y1) + 1) > MOST_CELLS:
                    msg = f"{first}:{last} is too large"
                    raise HeinzelError(msg)
                return [
                    self._cell(x, y, alone=False)
                    for y in range(min(y1, y2), max(y1, y2) + 1)
                    for x in range(min(x1, x2), max(x1, x2) + 1)
                ]
        return [self._compare()]


def _worked_out(name: str, asked: Sequence[_Many]) -> Value:
    every = [each for many in asked for each in many]
    numbers = [each for each in every if isinstance(each, float)]
    if name == "IF":
        return every[1] if every[0] else every[2] if len(every) > 2 else False  # noqa: PLR2004 - if, then, else
    if name == "ROUND":
        digits = int(_number(every[1])) if len(every) > 1 else 0
        value, step = _number(every[0]), 10.0**digits
        return (int(abs(value) * step + 0.5 + 1e-9) / step) * (1 if value >= 0 else -1)
    if name == "ABS":
        return abs(_number(every[0]))
    if name == "COUNTA":
        return float(sum(each != "" for each in every))
    if name == "SUMPRODUCT":
        if len({len(many) for many in asked}) > 1:
            msg = "the ranges of SUMPRODUCT are not of one size"
            raise HeinzelError(msg)
        return float(
            sum(
                _product_of([each if isinstance(each, float) else 0.0 for each in row])
                for row in zip(*asked, strict=True)
            )
        )
    if name == "AVERAGE" and not numbers:
        msg = "there is no number for AVERAGE"
        raise HeinzelError(msg)
    return {
        "SUM": lambda: float(sum(numbers)),
        "AVERAGE": lambda: sum(numbers) / len(numbers),
        "MIN": lambda: min(numbers, default=0.0),
        "MAX": lambda: max(numbers, default=0.0),
        "COUNT": lambda: float(len(numbers)),
        "PRODUCT": lambda: _product_of(numbers),
    }[name]()


def _product_of(numbers: Sequence[float]) -> float:
    value = 1.0
    for each in numbers:
        value *= each
    return value


def _number(value: Value) -> float:
    if isinstance(value, str):
        msg = f"“{value[:40]}” is no number"
        raise HeinzelError(msg)
    return float(value)


def _place(said: str) -> tuple[int, int]:
    letters, digits = re.sub(r"[\d$]", "", said).upper(), re.sub(r"\D", "", said)
    x = 0
    for letter in letters:
        x = x * 26 + ord(letter) - 64
    return x - 1, int(digits) - 1


def shown(value: Value | date, places: int | None = None, *, percent: bool = False) -> str:
    """A value as it is written in a CSV or a preview."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float | int):
        number = value * 100 if percent else value
        text = f"{number:.{places}f}" if places is not None else f"{round(number, 10):.10f}".rstrip("0").rstrip(".")
        return f"{'0' if text in {'-0', ''} else text}{'%' if percent else ''}"
    return value


def as_csv(cells: Sequence[Sequence[Cell]]) -> str:
    """The table with the value of each formula in its place."""
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(
        [shown(cell.value, _places(cell), percent=cell.percent) for cell in row] for row in cells
    )
    return out.getvalue()


def _places(cell: Cell) -> int:
    """The digits shown: those written, and more if a result would else look like another number."""
    if not isinstance(cell.value, float):
        return 0
    value = cell.value * 100 if cell.percent else cell.value
    return cell.places if not cell.formula or abs(round(value, cell.places) - value) < _NOTHING else max(2, cell.places)


def formulas(cells: Sequence[Sequence[Cell]], most: int = 30) -> Iterator[str]:
    """What the formulas come to, for the Heinzel.

    Yields:
        A line for each of the first ones.
    """
    for y, row in enumerate(cells):
        for x, cell in enumerate(row):
            if cell.formula and most:
                most -= 1
                yield f"{column(x)}{y + 1} ={cell.formula} is {shown(cell.value, _places(cell), percent=cell.percent)}"


digits = _places

__all__ = ["FUNCTIONS", "Cell", "as_csv", "column", "digits", "formulas", "sheet_of", "shown"]
