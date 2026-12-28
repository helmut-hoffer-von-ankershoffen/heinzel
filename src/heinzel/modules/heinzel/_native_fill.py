"""Fills the values into the template of a face: `$`, `each`, `when` and the card's own memory (ADR 0249).

A value becomes one text, one number or null in the place that names it, never a part, and nothing is looked for in it
again. Whatever depends on a private value is marked `private`: the part that shows it, and also one that only has its
colour, its goal or its very presence from it. The finished tree is checked by `_native_tree`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Final, cast

from heinzel.modules.heinzel._artifact_models import Cell, Row
from heinzel.modules.heinzel._native_models import LOCK, Memory, Native, Paint
from heinzel.modules.heinzel._native_tree import MAX_MORE, MAX_TEXT, Node, TreeError, inside, safe_address, walk

type Ticks = list[str]
type Remembered = float | Ticks

_NAME: Final = re.compile(r"\.?[A-Za-z_][\w-]*(?:\.[\w -]+|\[\d{1,3}\]){0,3}\Z")
_INLINE: Final = re.compile(r"\{\$(\.?[A-Za-z_][\w.\[\]-]*)\}")
_PART: Final = re.compile(r"[^.\[\]]+")
_MOMENT: Final = re.compile(r"\d{4}-\d\d-\d\d(?:T\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)?)?\Z")
_DAY: Final = re.compile(r"\d{4}-\d\d-\d\d\Z")
_CHILDREN: Final = ("parts", "rows")
_FIXED: Final = ("to", "opens")
_ROWS_ROOM: Final = 60
"""So many parts of a face may be rows; a list counts the rest, for a face takes only so many (`MAX_NODES`)."""
"""What never comes from a value: an address that leaves with a tap."""
_SAID_FOR: Final = {"type": "is", "kind": "is", "children": "parts", "items": "parts", "content": "parts"}
_OF: Final = ("last", "first", "sum", "average", "min", "max", "count", "change")
_WAYS: Final = ("below", "above", "equals", "missing", "ticked")
_WHEN: Final = frozenset({"when", "then", "else"})
_COLOURED: Final = frozenset({"number", "text", "gauge", "icon"})
DOES: Final = ("add", "set", "turn", "tick", "roll", "look")
MAX_BUTTONS: Final = 24
_MOST: Final = 1e9
_WEEK: Final = {
    False: ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    True: ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"),
}


@dataclass(frozen=True, slots=True)
class Source:
    """The rows of one named value, and whether they are the person's own data."""

    rows: Sequence[Row]
    private: bool = True
    hidden: frozenset[str] = frozenset()
    """The columns that are private while the others are not; the Lock Screen gets none of them."""


@dataclass(frozen=True, slots=True)
class Press:
    """What one button does, out of the stored design alone."""

    key: str
    do: str
    to: str = ""
    by: float = 1
    low: float = 0
    high: float = 0
    row: str = ""


@dataclass(slots=True)
class Filled:
    """A face with its values, and the buttons in it."""

    face: Node
    presses: dict[str, Press] = field(default_factory=dict[str, Press])
    shown: dict[str, object] = field(default_factory=dict[str, object])
    """What each part shows that hangs on the card's memory, by its key."""
    private: bool = False


@dataclass(frozen=True, slots=True)
class _Said:
    """One value and where it is from."""

    value: object
    private: bool = False
    own: bool = False
    """Whether it hangs on the card's memory."""
    names: tuple[str, ...] = ()


def number_of(value: object) -> float | None:
    """A number, also one that is written as text."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return value if math.isfinite(value) else None
    text = str(value).strip()
    if not re.fullmatch(r"-?\d{1,15}(?:\.\d{1,6})?", text):
        return None
    return float(text) if "." in text else int(text)


def _moment(value: object) -> datetime | None:
    """A day or a moment that is written as such; the 40th of a month is none."""
    if not isinstance(value, str) or not _MOMENT.match(value):
        return None
    try:
        return datetime.fromisoformat(value).astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def day_label(value: object, *, german: bool) -> str:
    """A day as it stands below a chart: “Mon 21”, and of a moment its time; anything else as it is.

    A moment at midnight is where a day begins, so it is that day.
    """
    if (at := _moment(value)) is None:
        return "" if value is None else str(value)[:40]
    begins = _DAY.match(str(value)) or (at.hour, at.minute) == (0, 0)
    return f"{_WEEK[german][at.weekday()]} {at.day}" if begins else f"{at:%H:%M}"


def _main_column(row: Row) -> str:
    """The column that is meant when none is named."""
    numbers = [name for name, value in row.items() if number_of(value) is not None]
    return "value" if "value" in row else numbers[0] if numbers else next(iter(row), "")


def _of(rows: Sequence[Row], column: str | None, way: str) -> Cell:
    """One value out of rows: the last one, or what is reckoned of all."""
    if way == "count" or not rows:
        return len(rows) if way == "count" else None
    column = column if column is not None else _main_column(rows[-1])
    if way in {"last", "first"}:
        return rows[-1 if way == "last" else 0].get(column)
    found = [number for row in rows if (number := number_of(row.get(column))) is not None]
    reckon: dict[str, Callable[[list[float]], float | None]] = {
        "sum": math.fsum,
        "min": min,
        "max": max,
        "average": lambda many: round(math.fsum(many) / len(many), 6),
        "change": lambda many: many[-1] - many[-2] if len(many) > 1 else None,
    }
    return reckon[way](found) if found else None


type _Row = tuple[Row, bool, str]
"""A row of `each`: its columns, whether it is private, and by what a tick knows it again."""


def _together(value: object, many: Sequence[_Said]) -> _Said:
    """A value made of several: private, or of the memory, as soon as one of them is."""
    names = tuple(name for each in many for name in each.names)
    return _Said(value, any(each.private for each in many), any(each.own for each in many), names)


class Filler:
    """Fills one card."""

    def __init__(self, native: Native, sources: Mapping[str, Source], memory: Mapping[str, Remembered]) -> None:
        """Keep the design, the values by name and what the card remembers."""
        self._native, self._sources, self._memory = native, sources, memory
        self._presses, self._shown = dict[str, Press](), dict[str, object]()
        self._links_ok, self._over, self._left_out = True, 0, False

    def face(self, template: object, at: str, *, private: bool = False, links: bool = True) -> Filled:
        """One face with its values. `private`: all of it is; `links`: whether addresses not typed may stay.

        Raises:
            TreeError: If it names a value that isn't there, or a value stands where none may.
        """
        self._presses, self._shown = dict[str, Press](), dict[str, object]()
        self._links_ok, self._left_out = links, False
        said: dict[str, object] = (
            dict(cast("Mapping[str, object]", template)) if isinstance(template, Mapping) else {"root": template}
        )
        if "root" not in said:
            said = {"root": template}
        root = self._node(said["root"], at, None)
        if root is None:
            msg = f"{at}: nothing is left of it; root can't be left out"
            raise TreeError(msg)
        made: Node = {"root": root}
        for name in ("ground", "tint", "opens"):
            if said.get(name) is None:
                made[name] = None
                continue
            if name == "opens":
                made[name] = self._address(said[name], f"{at}: opens")
                continue
            got = self._value(said[name], f"{at}: {name}", None)
            made[name] = got.value
            if got.private:
                made["private"] = True
        if private or self._left_out:
            root["private"] = True
        return Filled(made, self._presses, self._shown, "private" in made or _any_private(root))

    # --- one value

    def _look(self, name: str, at: str, row: _Row | None, way: str = "last") -> _Said:
        """The value a name stands for.

        Raises:
            TreeError: If there is none of this name.
        """
        name = name.strip()
        if not _NAME.match(name):
            msg = f"{at}: {name[:40]!r} is no name of a value, like merged.count"
            raise TreeError(msg)
        if name.startswith("."):
            return self._of_the_row(name[1:], at, row)
        parts = _PART.findall(name)
        first = parts[0]
        if first in self._native.memory:
            said = self._native.memory[first]
            if parts[1:] == ["goal"]:
                return _Said(said.goal)
            held = self._memory.get(first, said.start)
            return _Said(len(held) if isinstance(held, list) else held, own=True, names=(first,))
        rows, _ = self._rows(first, at)
        column: str | None = None
        for part in parts[1:]:
            if part.isdigit() and "[" in name:
                rows = rows[int(part) : int(part) + 1]
            elif part in _OF and not (rows and part in rows[-1]):
                way = part
            else:
                column = part
        if column is not None and rows and not any(column in each for each in rows):
            msg = f"{at}: {first} has no {column}; it has {', '.join(rows[-1])}"
            raise TreeError(msg)
        source = self._sources[first]
        secret = (column or _main_column(rows[-1] if rows else {})) in source.hidden
        if secret and at.startswith(tuple(LOCK)):
            msg = f"{at}: {name} is never on the Lock Screen; leave it out there"
            raise TreeError(msg)
        private = source.private or secret
        plain = tuple(dict.fromkeys((name, f"{first}.{column}" if column else first, first)))
        return _Said(_of(rows, column, way), private, names=plain)

    @staticmethod
    def _of_the_row(column: str, at: str, row: _Row | None) -> _Said:
        if row is None:
            msg = f"{at}: .{column} is for a part inside each"
            raise TreeError(msg)
        if column not in row[0]:
            msg = f"{at}: a row has no {column}; it has {', '.join(row[0])}"
            raise TreeError(msg)
        return _Said(row[0][column], row[1])

    def _value(self, value: object, at: str, row: _Row | None) -> _Said:
        """What stands there then."""
        if isinstance(value, str) and "{$" in value:
            heard = list[_Said]()

            def put(found: re.Match[str]) -> str:
                heard.append(self._look(found[1], at, row))
                return self._spoken(heard[-1].value)

            return _together(_cut(_INLINE.sub(put, value)), heard)
        if isinstance(value, list):
            return self._listed(cast("list[object]", value), at, row)
        if not isinstance(value, Mapping):
            return _Said(value)
        said = cast("Mapping[str, object]", value)
        if "when" in said:
            holds = self._when(said, at, row)
            got = self._value(said.get("then") if holds.value else said.get("else"), at, row)
            return replace(got, private=got.private or holds.private, own=got.own or holds.own)
        if "$" in said:
            return self._named(said, at, row)
        fields = {name: self._value(each, at, row) for name, each in said.items()}
        return _together({name: each.value for name, each in fields.items()}, list(fields.values()))

    def _listed(self, value: list[object], at: str, row: _Row | None) -> _Said:
        """A list as it is, or, when it names values among words, one text of them."""
        many = [self._value(each, at, row) for each in value]
        names_one = any(isinstance(each, Mapping) and "$" in each for each in value)
        if names_one and all(isinstance(each.value, str | int | float | None) for each in many):
            return _together(_cut("".join(self._spoken(each.value) for each in many)), many)
        return _together([each.value for each in many], many)

    def _spoken(self, value: object) -> str:
        """A value among words; a day or a moment as a person says it: “Mon 21”, today only “09:30”."""
        if (at := _moment(value)) is None:
            return _words(value)
        label = day_label(value, german=self._native.german)
        if _DAY.match(str(value)) or at.date() == datetime.now().astimezone().date():
            return label
        return f"{day_label(at.date().isoformat(), german=self._native.german)}, {label}"

    def _named(self, said: Mapping[str, object], at: str, row: _Row | None) -> _Said:
        """The value of one `$`.

        Raises:
            TreeError: If it takes something that isn't there.
        """
        if more := sorted(set(said) - {"$", "of", "before", "after", "missing"}):
            msg = f"{at}: a value takes $, of, before, after and missing, not {', '.join(more)}"
            raise TreeError(msg)
        way = str(said.get("of") or "last")
        if way not in _OF:
            msg = f"{at}: of is one of {', '.join(_OF)}"
            raise TreeError(msg)
        found = self._look(str(said["$"]), at, row, way)
        shown = found.value if found.value is not None else said.get("missing")
        if said.get("before") or said.get("after"):
            shown = _cut(f"{said.get('before') or ''}{self._spoken(shown)}{said.get('after') or ''}")
        return replace(found, value=_cut(shown) if isinstance(shown, str) else shown)

    def _when(self, said: Mapping[str, object], at: str, row: _Row | None) -> _Said:
        """Whether a condition holds now, and what it hangs on.

        Raises:
            TreeError: If it isn't one.
        """
        asked = said["when"]
        ways: Mapping[str, object] = cast("Mapping[str, object]", asked) if isinstance(asked, Mapping) else {}
        name = ways.get("value", ways.get("$"))
        if isinstance(name, Mapping):
            name = cast("Mapping[str, object]", name).get("$")
        named = [way for way in _WAYS if way in ways]
        if len(named) != 1 or set(said) - _WHEN or (name is None and named != ["ticked"]):
            msg = (
                f'{at}: a condition is {{"when": {{"value": "NAME", "below": 2}}, "then": …, "else": …}}, with one of '
                f"{', '.join(_WAYS)}"
            )
            raise TreeError(msg)
        way = named[0]
        if way == "ticked":
            held = self._memory.get(str(ways[way]), [])
            holds = row is not None and isinstance(held, list) and row[2] in held
            return _Said(holds, row is not None and row[1], own=True)
        got = self._look(str(name), at, row)
        return replace(got, value=self._holds(way, ways[way], got.value, at))

    @staticmethod
    def _holds(way: str, limit: object, value: object, at: str) -> bool:
        if way == "missing":
            return (value is None) is (limit is not False)
        if way == "equals" and isinstance(limit, str | bool):
            return value == limit
        number, wanted = number_of(value), number_of(limit)
        if wanted is None:
            msg = f"{at}: {way} needs a number"
            raise TreeError(msg)
        if number is None:
            return False
        return {"below": number < wanted, "above": number > wanted, "equals": number == wanted}[way]

    def _address(self, value: object, at: str) -> object:
        """An address as it stands in the design, or the chat where it may not leave.

        Raises:
            TreeError: If a value should fill it, or it is no address a card may open.
        """
        if not isinstance(value, str) or "{$" in value:
            msg = f"{at} is a fixed address, chat or waiting; a value can't stand there"
            raise TreeError(msg)
        if value in {"chat", "card", "waiting"}:
            return value
        try:
            safe_address(value)
        except ValueError as exc:
            msg = f"{at} {exc}"
            raise TreeError(msg) from None
        return value if self._links_ok or value in self._native.typed else "chat"

    # --- one part

    def _node(self, value: object, at: str, row: _Row | None) -> Node | None:
        """A part with its values; None when its condition leaves it out."""
        chosen = self._chosen(value, at, row)
        said, private = chosen.value, chosen.private
        if said is None:
            self._left_out = self._left_out or private  # that it is missing tells the value: who holds it is private
            return None
        fields = cast("dict[str, object]", said)
        kind = fields.get("is")
        made: Node = {name: self._address(each, f"{at}: {name}") for name, each in fields.items() if name in _FIXED}
        filled = {
            name: self._field(kind, name, each, at, row)
            for name, each in fields.items()
            if name not in _FIXED and name not in {"press", "expect"}
        }
        if (words := filled.get("words")) is not None and isinstance(words.value, str):
            filled["words"] = replace(words, value=self._spoken(words.value))
        made |= {name: _fitting(name, each.value) for name, each in filled.items() if _stays(name, each.value)}
        if kind == "list" and self._over:
            made["more"], self._over = self._over, 0
        if kind == "button":
            self._button(made, fields.get("press"), at, row)
        painted = self._painted(kind, filled.get("value") or filled.get("words"))
        if painted is not None:
            made["color"] = painted.value
        own = any(each.own for name, each in filled.items() if name not in _CHILDREN)
        if own and "key" not in made:
            place = at if row is None else f"{at} {row[2]}"  # each row has its own, or one tick would tick them all
            made["key"] = f"m-{hashlib.sha256(place.encode()).hexdigest()[:8]}"
            self._shown[str(made["key"])] = made.get("value", made.get("words"))
        if private or any(each.private for each in filled.values()) or (painted is not None and painted.private):
            made["private"] = True
        return made

    def _field(self, kind: object, name: str, value: object, at: str, row: _Row | None) -> _Said:
        if name in _CHILDREN and not isinstance(value, int):  # the squares of days have a number of rows
            return self._many(value, f"{at}.{name}", row)
        if name == "series":
            return self._series(value, at)
        if name == "values" and kind == "days" and isinstance(value, str | Mapping):
            return self._squares(cast("object", value), at)
        return self._value(value, f"{at}: {name}", row)

    def _chosen(self, value: object, at: str, row: _Row | None) -> _Said:
        """The part its conditions choose, as fields; None when that is none.

        Raises:
            TreeError: If it is no part.
        """
        private = False
        while isinstance(value, Mapping) and "when" in value and "is" not in value:
            said = cast("Mapping[str, object]", value)
            holds = self._when(said, at, row)
            private, value = private or holds.private, said.get("then") if holds.value else said.get("else")
        if value is None:
            return _Said(None, private)
        if isinstance(value, str) or (isinstance(value, Mapping) and "$" in value):
            value = {"is": "text", "words": cast("object", value)}
        if not isinstance(value, Mapping):
            msg = f'{at}: a part is an object like {{"is": "text", "words": "…"}}'
            raise TreeError(msg)
        fields = {
            _SAID_FOR.get(str(name), str(name)): each for name, each in cast("Mapping[str, object]", value).items()
        }
        if "when" in fields:  # a whole part with a condition: it is there only while that holds
            holds = self._when({"when": fields.pop("when")}, at, row)
            return _Said(fields if holds.value else None, private or holds.private)
        return _Said(fields, private)

    def _many(self, value: object, at: str, row: _Row | None) -> _Said:
        """The parts of a part; one with `each` stands once for each row.

        Raises:
            TreeError: If they are no list.
        """
        many = cast("list[object]", value) if isinstance(value, list) else [value]
        found, private, room = list[Node](), False, _ROWS_ROOM
        before, self._left_out = self._left_out, False
        over = 0
        for place, each in enumerate(many):
            here = f"{at}[{place}]"
            if isinstance(each, Mapping) and "each" in each:
                said = cast("Mapping[str, object]", each)
                rows, hidden = self._rows(said["each"], here)
                private = private or hidden  # how many there are is a value, too
                part = said.get("part", said.get("node", said.get("row")))
                if part is None:
                    part = {name: value for name, value in said.items() if name not in {"each", "most", "newest"}}
                most = number_of(said.get("most")) or len(rows)
                chosen = list(enumerate(rows))
                if said.get("newest") is True:
                    chosen.reverse()
                chosen = chosen[: int(most)]
                ids = _row_ids(rows)
                over += len(rows) - len(chosen)
                for place_there, (at_row, one) in enumerate(chosen):
                    node = self._node(part, here, (one, hidden, ids[at_row]))
                    room -= sum(1 for _ in walk(node)) if node is not None else 0
                    if room < 0:
                        over += len(chosen) - place_there
                        break
                    found += [node] if node is not None else []
                continue
            node = self._node(cast("Any", each), here, row)
            found += [node] if node is not None else []
        private, self._left_out = private or self._left_out, before
        self._over = min(over, MAX_MORE)  # last: the parts of each row have counted their own
        return _Said(found, private)

    def _rows(self, name: object, at: str) -> tuple[Sequence[Row], bool]:
        if isinstance(name, Mapping):
            name = cast("Mapping[str, object]", name).get("$")
        source = self._sources.get(str(name))
        if source is None:
            there = ", ".join([*self._sources, *self._native.memory]) or "none"
            msg = f"{at}: there is no value {str(name)[:40]}; there are {there}"
            raise TreeError(msg)
        return source.rows, source.private or bool(source.hidden)

    def _series(self, value: object, at: str) -> _Said:
        """The lines of a chart: points that stand there, or a column of a value.

        Raises:
            TreeError: If a column isn't there.
        """
        found, private = list[object](), False
        for each in cast("list[object]", value) if isinstance(value, list) else [value]:
            said = dict(cast("Mapping[str, object]", each)) if isinstance(each, Mapping) else {"data": each}
            if "points" in said and not isinstance(said["points"], str):
                got = self._value(said, f"{at}: series", None)
                found.append(got.value)
                private = private or got.private
                continue
            name = said.pop("data", said.pop("points", None))
            rows, hidden = self._rows(name, f"{at}: series")
            private = private or hidden
            x, y = said.pop("x", None), said.pop("y", None)
            points = points_of(rows, x, y, german=self._native.german)
            if points is None:
                columns = ", ".join(rows[-1]) if rows else "nothing"
                msg = f"{at}: series: {name} has no columns {x or 'x'} and {y or 'y'} for a chart; it has {columns}"
                raise TreeError(msg)
            rest = self._value(said, f"{at}: series", None)
            private = private or rest.private
            found.append({"name": str(name), **cast("dict[str, object]", rest.value), "points": points})
        return _Said(found, private)

    def _squares(self, value: object, at: str) -> _Said:
        """The days of a value as shares of its largest number."""
        name = cast("Mapping[str, object]", value).get("$") if isinstance(value, Mapping) else value
        first, _, column = str(name).partition(".")
        rows, private = self._rows(first, f"{at}: values")
        points = points_of(rows, None, column or None, german=False) or []
        most = max((number for _, number in points if number is not None), default=0)
        shares = [
            None if number is None else max(0.0, min(1.0, number / most)) if most else 0.0 for _, number in points
        ]
        return _Said(shares, private)

    def _painted(self, kind: object, shown: _Said | None) -> _Said | None:
        """The colour the person asked for while this value stands so."""
        if kind not in _COLOURED or shown is None:
            return None
        for paint in self._native.paint:
            if paint.value in shown.names or f"{paint.value}.value" in shown.names:
                got = self._look(paint.value, "paint", None)
                number = number_of(got.value)
                if number is not None and paint.holds(number):
                    return replace(got, value=paint.color)
        return None

    def _button(self, made: Node, value: object, at: str, row: _Row | None) -> None:
        """What a button does, kept beside the tree; the device gets only its key.

        Raises:
            TreeError: If it is nothing a button can do.
        """
        said = {"do": value} if isinstance(value, str) else dict(cast("Mapping[str, object]", value or {}))
        do, to = str(said.get("do", "")), str(said.get("to", ""))
        if do not in DOES or (do != "look" and to not in self._native.memory) or set(said) - {"do", "to", "by"}:
            there = ", ".join(self._native.memory) or "none, so name one in memory"
            msg = (
                f'{at}: a button needs press like {{"do": "add", "to": "glasses", "by": 1}}; do is one of '
                f"{', '.join(DOES)}, to is a name in memory: {there}"
            )
            raise TreeError(msg)
        if do == "tick" and row is None:
            msg = f"{at}: tick is for a button inside each"
            raise TreeError(msg)
        cell = self._native.memory.get(to, Memory())
        by = number_of(said.get("by", cell.start if do == "set" else cell.step))
        if by is None or abs(by) > _MOST:
            msg = f"{at}: by needs a number"
            raise TreeError(msg)
        effect = [do, to, by, cell.low, cell.high, row[2] if do == "tick" and row is not None else ""]
        key = f"p-{hashlib.sha256(json.dumps(effect).encode()).hexdigest()[:8]}"
        self._presses[key] = Press(key, do, to, by, cell.low, cell.high, str(effect[5]))
        if len(self._presses) > MAX_BUTTONS:
            msg = f"{at}: {MAX_BUTTONS} buttons at most"
            raise TreeError(msg)
        made["key"] = key


def points_of(rows: Sequence[Row], x: object, y: object, *, german: bool) -> list[tuple[str, float | None]] | None:
    """The rows as points of a chart: a label and a number each; None when they have none."""
    if not rows:
        return []
    last = rows[-1]
    numbers = [name for name in last if any(number_of(row.get(name)) is not None for row in rows)]
    texts = [name for name in last if name not in numbers]
    across = str(x) if x is not None else next(iter(texts), next(iter(last)))
    up = str(y) if y is not None else next((name for name in numbers if name != across), None)
    if up is None or up not in last or across not in last:
        return None
    return [(day_label(row.get(across), german=german), number_of(row.get(up))) for row in rows][-MAX_TEXT:]


def _stays(name: str, value: object) -> bool:
    """An empty value leaves its field out, except where the part itself says that it is missing."""
    return value is not None or name in {"value", "level", "words"}


def _fitting(name: str, value: object) -> object:
    """A value in the kind the part needs: a number that came as text, a text that came as number."""
    if name in {"value", "low", "high", "goal", "level"} and isinstance(value, str):
        number = number_of(value)
        return number if number is not None else value
    if name in {"words", "say", "label", "unit"}:
        return "–" if value is None and name == "words" else _words(value)  # noqa: RUF001 - a dash
    return value


def _words(value: object) -> str:
    if value is None:
        return "–"  # noqa: RUF001 - a missing value is a dash and no zero
    if isinstance(value, float):
        return f"{value:.0f}" if value.is_integer() and abs(value) < 1e15 else f"{value:.2f}".rstrip("0").rstrip(".")  # noqa: PLR2004
    return str(value) if not isinstance(value, Mapping | list) else ""


def _cut(text: str) -> str:
    return text if len(text) <= MAX_TEXT else f"{text[: MAX_TEXT - 1].rstrip()}…"


def _row_ids(rows: Sequence[Row]) -> list[str]:
    """By what a tick knows each row again when the rows have moved: its first words, else its place.

    Of two rows with the same words the second one is that: the second.
    """
    seen, found = dict[str, int](), list[str]()
    for at, row in enumerate(rows):
        words = next((each for each in row.values() if isinstance(each, str) and each.strip()), None)
        again = at if words is None else seen.get(words, 0)
        if words is not None:
            seen[words] = again + 1
        found.append(hashlib.sha256(json.dumps([words, again]).encode()).hexdigest()[:16])
    return found


def _any_private(node: Mapping[str, object]) -> bool:
    if node.get("private") is True:
        return True
    return any(_any_private(each) for each in inside(node))


def pressed(press: Press, held: Remembered, roll: Callable[[int, int], int]) -> Remembered:
    """What the card remembers after a press, inside the bounds of its design."""
    if press.do == "tick":
        ticks = held if isinstance(held, list) else []
        return [each for each in ticks if each != press.row] if press.row in ticks else [*ticks, press.row][-500:]
    now = held if not isinstance(held, list) else 0
    if press.do == "roll":
        return roll(int(press.low), int(press.high))
    if press.do == "turn":
        views = max(1, int(press.by))
        return (int(now) + 1) % views
    after = now + press.by if press.do == "add" else press.by
    return round(min(max(after, press.low), press.high), 6)


__all__ = ["DOES", "Filled", "Filler", "Paint", "Press", "Source", "day_label", "number_of", "points_of", "pressed"]
