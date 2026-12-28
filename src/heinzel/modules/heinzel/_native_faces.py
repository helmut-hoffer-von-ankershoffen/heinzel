"""The faces hz makes itself for a widget of a Heinzel on a phone, a tablet and the Mac's desktop (ADR 0249).

They are templates like those a Heinzel writes, so values, colours by a number and what is private go the same way. One
question decides: is it one number, a line of them, or rows of words. The number stands large, then why, then the rest.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from heinzel.modules.heinzel._artifact_models import Row
from heinzel.modules.heinzel._native_fill import Source, number_of
from heinzel.modules.heinzel._native_models import Face, Memory, Native
from heinzel.modules.heinzel._native_room import LETTERS, LOCK_LETTERS, width_of
from heinzel.modules.heinzel._native_tree import Node

_NO_AMOUNT: Final = re.compile(r"(?:^|_)(?:id|ids|number|nr|no|key|iid|year|week)$", re.IGNORECASE)
"""A number in a row that names it and counts nothing."""
_A_TIME: Final = re.compile(
    r"\d{4}-\d\d(?:-\d\d)?(?:T.*)?|\d\d?:\d\d|\w{1,10}\.?,? \d{1,2}\.?|\d{1,2}\.? \w{1,10}\.?|[^\W\d_]{1,10}\.?"
)
_FIRST_WORDS: Final = ("title", "text", "name", "subject", "summary", "words")
_SECOND_WORDS: Final = ("detail", "when", "who", "author", "from", "state", "status", "at")
_LONG: Final = 16
_NARROW: Final = 104
"""Points for a number on the smallest widget, and beside a chart."""
_WIDE: Final = 280
_LOCKED: Final = 60
_CIRCLE: Final = 50
_WEEK: Final = 7
TICKED: Final = "ticked"
"""The memory of a list whose rows can be ticked off."""
_THREE_DIGITS: Final = 100
_PAIRS: Final = 4
"""So many rows to tick off stand two by two on a medium widget, where only two would fit below each other."""
_FEW: Final = 6
"""So many rows have room for a second line each on a large widget."""
_A_DAY: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_SECTION: Final = 10
"""Between two things on one widget: clearly more than between the lines of one."""
_A_LETTER: Final = 2
_ROWS: Final = {"small": 3, "medium": 5, "large": 12, "extraLarge": 14, "rectangular": 2}
_WORDS: Final = {
    False: {
        "nothing": "Nothing now",
        "of": "of",
        "another": "Another number",
        "more": "One more",
        "less": "One less",
        "days": "of … days",
        "waiting": "Waiting for you",
        "several wait": "Waiting for you",
        "no one waits": "Nothing waits",
    },
    True: {
        "nothing": "Gerade nichts",
        "of": "von",
        "another": "Andere Zahl",
        "more": "Eins mehr",
        "less": "Eins weniger",
        "days": "von … Tagen",
        "waiting": "Wartet auf dich",
        "several wait": "Warten auf dich",
        "no one waits": "Nichts wartet",
    },
}

type Shape = Literal["number", "words", "series", "rows", "nothing"]


@dataclass(frozen=True, slots=True)
class _One:
    """One value and how it is best shown."""

    name: str
    shape: Shape
    number: str = ""
    """The column with the number, or with the words of a row."""
    label: str = ""
    """The column beside it: the day of a number, the second words of a row."""


def shape_of(name: str, rows: Sequence[Row]) -> _One:
    """What kind of value these rows are."""
    if not rows:
        return _One(name, "nothing")
    last = rows[-1]
    amounts = [each for each in last if number_of(last[each]) is not None and not _NO_AMOUNT.search(each)]
    if not amounts and len(last) == 1 and number_of(next(iter(last.values()))) is not None:
        amounts = list(last)
    texts = [each for each in last if any(isinstance(row.get(each), str) for row in rows) and each not in amounts]
    first = next((each for each in _FIRST_WORDS if each in texts), texts[0] if texts else "")
    if len(rows) == 1:
        if amounts:
            return _One(name, "number", "value" if "value" in amounts else amounts[0], first)
        if len(texts) == 1 and len(str(last[first])) > 0 and "\n" not in str(last[first]):
            return _One(name, "words", first)
        return _One(name, "rows", first or next(iter(last)), _second(texts, first))
    labels = [str(row.get(first) or "") for row in rows]
    timed = bool(texts) and all(len(each) <= _LONG or each[:4].isdigit() for each in labels)
    if amounts and (not texts or (timed and all(_A_TIME.fullmatch(each) or not each for each in labels))):
        return _One(name, "series", amounts[0], first)
    return _One(name, "rows", first or next(iter(last)), _second(texts, first) or (amounts[0] if amounts else ""))


def _second(texts: list[str], first: str) -> str:
    return next((each for each in _SECOND_WORDS if each in texts and each != first), "")


def _title(words: str) -> Node:
    return {"is": "text", "words": words, "role": "note", "color": "quiet", "weight": "medium"}


def _column(*parts: Node | None, gap: float = 6, **more: object) -> Node:
    return {"is": "column", "gap": gap, **more, "parts": [each for each in parts if each is not None]}


def _number(one: _One, unit: str, role: str = "hero", way: str = "last") -> Node:
    value: Node = {"$": f"{one.name}.{one.number}" if one.number else one.name, "of": way}
    return {"is": "number", "value": value, "role": role, **({"unit": unit} if unit else {})}


def _squares(one: _One, title: str) -> Node:
    """A square for each day, for a value that is only yes or no."""
    return {"is": "days", "values": {"$": f"{one.name}.{one.number}"}, "rows": _WEEK, "color": "accent", "say": title}


def _chart(one: _One, title: str, tall: float | None = None, axes: str = "none", form: str = "bars") -> Node:
    series: Node = {"name": title, "data": one.name, "y": one.number, "color": "accent"}
    if one.label:
        series["x"] = one.label
    size: Node = {"tall": tall} if tall is not None else {"grow": True}
    return {"is": "chart", "form": form, "axes": axes, "series": [series], **size, "say": title}


def _rows(one: _One, most: int, *, second: bool = True, role: str = "body", airy: bool = False) -> Node:
    words: Node = {"is": "text", "words": {"$": f".{one.number}"}, "role": role, "lines": 1, "grow": True}
    row: Node = words
    if second and one.label:
        beside: Node = {"is": "text", "words": {"$": f".{one.label}"}, "role": "small", "color": "quiet", "lines": 1}
        row = {"is": "row", "gap": 8, "parts": [words, beside]}
        if airy:
            row = _column({**words, "weight": "medium", "lines": 2}, {**beside, "role": "note"}, gap=1)
    gap = 12 if airy else 5
    return {"is": "list", "gap": gap, "rows": [{"each": one.name, "most": most * 2, "part": row}], "grow": True}


def _to_tick(one: _One, most: int, *, beside: bool = False) -> Node:
    """Rows with a box each; a press ticks one off, there on the device. `beside`: two next to each other."""
    ticked: Node = {"ticked": TICKED}
    box: Node = {
        "is": "icon",
        "name": {"when": ticked, "then": "checkmark.circle.fill", "else": "circle"},
        "role": "body",
        "color": {"when": ticked, "then": "quiet", "else": "accent"},
    }
    words: Node = {
        "is": "text",
        "words": {"$": f".{one.number}"},
        "role": "body",
        "lines": 1,
        "color": {"when": ticked, "then": "quiet", "else": "ink"},
    }
    row: Node = {"is": "row", "gap": 8, "parts": [box, words, {"is": "space"}]}
    part: Node = {"is": "button", "press": {"do": "tick", "to": TICKED}, "parts": [row], "ground": "ground"}
    rows: list[Node] = [{"each": one.name, "most": most, "part": part}]
    if beside:
        return {"is": "grid", "columns": 2, "gap": 4, "parts": rows}
    return {"is": "list", "gap": 4, "rows": rows, "grow": True}


def _in_the_middle(part: Node) -> Node:
    return {"is": "row", "parts": [{"is": "space"}, part, {"is": "space"}]}


def _in_a_ring(value: Node, aim: float, inside: Node, wide: float = 84) -> Node:
    ring: Node = {"is": "gauge", "form": "ring", "value": value, "low": 0, "high": aim, "color": "accent"}
    return {"is": "layers", "align": "center", "parts": [{**ring, "wide": wide, "tall": wide}, inside]}


class Faces:
    """The faces of one card."""

    def __init__(
        self, title: str, sources: Mapping[str, Source], unit: str = "", *, look: Native | None = None
    ) -> None:
        """Keep its title, its values by name and the unit of its number; `look`: rings, ticks and the language."""
        look = look or Native()
        self._title, self._unit, self._say, self._sources = title, unit, _WORDS[look.german], sources
        self._german, self._goals, self._ticks = look.german, look.goals, look.ticks
        self._labels, self._zero = look.labels, look.zero
        self._secret = {name for name, each in sources.items() if each.private or each.hidden}
        self._all = [shape_of(name, source.rows) for name, source in sources.items()]

    def _called(self, name: str) -> str:
        """The heading over a value: as its Heinzel said it, else its name."""
        return _named(self._labels.get(name) or name)

    def _at_zero(self, one: _One) -> str:
        """The words for a 0; empty when it is none, has no words, or a locked device would tell it by the look."""
        source = self._sources[one.name]
        if source.private or one.number in source.hidden or not source.rows:
            return ""
        said = self._zero.get(one.name) or (self._say["no one waits"] if self._waits(one) else "")
        return said if number_of(source.rows[-1].get(one.number)) == 0 else ""

    def _waiting_words(self) -> str:
        """The heading over what waits; German has another word for one than for several."""
        counts = [self._sources[each.name].rows[-1].get(each.number) for each in self._all if self._waits(each)]
        return self._say["waiting" if counts and number_of(counts[0]) == 1 else "several wait"]

    def _figure(self, one: _One, unit: str, role: str) -> Node:
        """The number, or what its Heinzel says instead of a 0."""
        words = self._at_zero(one)
        if not words:
            return _number(one, unit, role)
        return {"is": "text", "words": words, "role": "title" if role == "hero" else role, "lines": 2}

    def _first(self, *shapes: Shape) -> _One | None:
        return next((one for shape in shapes for one in self._all if one.shape == shape), None)

    def _role(self, one: _One, wide: float, letters: Mapping[str, float] = LETTERS) -> str:
        """As large as its longest number of late allows in this width."""
        said = max((_spelled(row.get(one.number)) for row in self._sources[one.name].rows[-3:]), key=len, default="")
        words = f"{said} {self._unit}".strip()
        return next((role for role in letters if width_of(words, letters[role], bold=True) < wide), "small")

    def _yes_or_no(self, one: _One | None) -> bool:
        """Whether each day of it is only done or not: a run, a glass, a page read."""
        rows: Sequence[Row] = self._sources[one.name].rows if one is not None else []
        if one is not None and self._days_of(one) is None:  # by the hour a 1 is a count, not a day that was done
            return False
        found: set[float | None] = {number_of(row.get(one.number)) for row in rows} if one is not None else set()
        return len(rows) >= _WEEK and found <= {0, 1, None} and 1 in found

    def _days_of(self, one: _One) -> list[str] | None:
        """The day of each row; None when several rows are of one day."""
        found = [str(row.get(one.label) or "")[:10] for row in self._sources[one.name].rows]
        dated = [each for each in found if _A_DAY.fullmatch(each)]
        return None if len(set(dated)) < len(dated) else found

    def _by_the_day(self, one: _One | None) -> _One | None:
        """The same count of today by the hour and of the week by the day: its days say both, today and the chart."""
        if one is None or one.shape != "series" or one.name in self._goals or self._days_of(one) is not None:
            return one
        today = {str(row.get(one.label) or "")[:10] for row in self._sources[one.name].rows}
        for each in self._all:
            if each.shape == "series" and each.number == one.number and (days := self._days_of(each)):
                return each if today == {days[-1]} else one
        return one

    def made(self) -> dict[Face, object]:
        """A template for every size that has something to show."""
        number, series = self._by_the_day(self._first("number", "series")), self._by_the_day(self._first("series"))
        rows, words = self._first("rows"), self._first("words")
        if number is not None:
            return self._with_a_number(number, series, rows)
        lists = [each for each in self._all if each.shape in {"rows", "nothing"}]
        if len(lists) > 1 and (rows is not None or self._secret):
            return self._of_several(None, lists)
        if words is not None:
            return self._of_words(words)
        return self._of_rows(rows) if rows is not None else self._of_nothing()

    def _with_a_number(self, number: _One, series: _One | None, rows: _One | None) -> dict[Face, object]:
        """What the number stands for decides: days of a habit, a goal, what waits, one thing beside others."""
        if number is series and self._yes_or_no(series):
            return self._of_days(number)
        if (aim := self._goals.get(number.name)) is not None:
            return self._of_a_ring(number, aim)
        lists = [each for each in self._all if each.shape in {"rows", "nothing"}]
        if lists and (len(lists) > 1 or self._waits(number)):
            return self._of_several(number, lists)
        if self._waits(number):
            return waiting_cards(self._title, number.name, german=self._german, none=self._zero.get(number.name, ""))
        return self._of_a_number(number, series, rows)

    def _of_days(self, one: _One) -> dict[Face, object]:
        """A habit: how many days it was done, and which."""
        title, days = {**_title(self._title), "lines": 1}, _squares(one, self._title)
        total = _number(one, self._unit, "hero", "sum")
        since: Node = {
            "is": "text",
            "words": {"$": f"{one.name}.{one.number}", "of": "count", **self._say_days()},
            "role": "small",
            "color": "quiet",
            "lines": 2,
        }
        head = _column(title, total, since, gap=2)
        large = _column(head, {**days, "grow": True}, gap=12)
        beside: Node = {"is": "row", "gap": 16, "parts": [{**head, "wide": _NARROW}, {**days, "grow": True}]}
        lock = {"is": "row", "parts": [_column({**title, "role": "small"}, {**total, "role": "title"}, gap=1), days]}
        return {
            "small": _column(title, {**total, "role": "title"}, {**days, "grow": True}, gap=4),
            "medium": beside,
            "large": large,
            "extraLarge": large,
            "circular": _column({**total, "role": "title"}, align="center"),
            "rectangular": lock,
            "inline": {"is": "text", "words": [f"{self._title}: ", {"$": f"{one.name}.{one.number}", "of": "sum"}]},
        }

    def _say_days(self) -> Node:
        before, after = self._say["days"].split("…")
        return {"before": before, "after": after}

    def _of_a_number(self, one: _One, series: _One | None, rows: _One | None) -> dict[Face, object]:
        title, unit, role = _title(self._title), self._unit, self._role(one, _NARROW)
        when: Node | None = None
        if one.shape == "series" and one.label:
            when = {"is": "text", "words": {"$": f"{one.name}.{one.label}"}, "role": "small", "color": "quiet"}
        form = "bars"
        chart = _chart(series, self._title, form=form) if series is not None else None
        head = _column(title, self._figure(one, unit, role), when, gap=2)
        small = _column(
            {**title, "lines": 1 if chart else 2}, self._figure(one, unit, role), chart or {"is": "space"}, gap=4
        )
        beside = chart or (_rows(rows, _ROWS["medium"]) if rows is not None else None)
        medium: Node = (
            {"is": "row", "gap": 16, "parts": [{**head, "wide": 104}, {**beside, "grow": True}]}
            if beside is not None
            else _column(title, self._figure(one, unit, self._role(one, _WIDE)), {"is": "space"}, gap=4)
        )
        head = _column(title, self._figure(one, unit, self._role(one, _WIDE)), when, gap=2)
        big = _chart(series, self._title, axes="x", form=form) if series is not None else None
        more = _rows(rows, _ROWS["large"]) if rows is not None else None
        others = [
            _beside(self._labels.get(each.name) or each.name.replace("_", " "), _number(each, "", "title"))
            for each in self._all
            if each is not one and each is not series and each.shape in {"number", "series"}
        ][:4]
        narrow = self._role(one, _LOCKED if series is not None else 140, LOCK_LETTERS)
        rest: Node | None = None if big or more else {"is": "space"}
        large = _column(head, big, *others, more, rest, gap=12)
        return {
            "small": small,
            "medium": medium,
            "large": large,
            "extraLarge": large,
            "circular": self._in_a_circle(one),
            "rectangular": {
                "is": "row",
                "parts": [
                    _column({**title, "lines": 2, "role": "small"}, _number(one, unit, narrow), gap=1),
                    *([_chart(series, self._title, tall=36)] if series is not None else []),
                ],
            },
            "inline": {"is": "text", "words": [f"{self._title}: ", {"$": f"{one.name}.{one.number}"}, _behind(unit)]},
        }

    def _of_a_ring(self, one: _One, aim: float) -> dict[Face, object]:
        """A ring that fills up to a goal, with the number in it."""
        title = {**_title(self._title), "lines": 1}
        words: Node = {"is": "text", "words": f"{self._say['of']} {aim:g}", "role": "small", "color": "quiet"}
        number = _number(one, "", "title")
        value: Node = {"$": f"{one.name}.{one.number}"}
        inside = _column(number, words, align="center", gap=0)
        home = _column(title, _in_the_middle(_in_a_ring(value, aim, inside)), gap=4)
        said: Node = {"is": "text", "words": [value, f" {self._say['of']} {aim:g}"], "role": "title"}
        beside: Node = {
            "is": "row",
            "gap": 16,
            "parts": [
                _in_a_ring(value, aim, number, 84),
                _column({**title, "lines": 2}, said, gap=2, grow=True),
            ],
        }
        inside = _column(_number(one, "", "hero"), words, align="center", gap=0)
        large = _column(title, _in_the_middle(_in_a_ring(value, aim, inside, 200)), gap=12)
        return {
            "small": home,
            "medium": beside,
            "large": large,
            "extraLarge": large,
            "circular": _in_a_ring(value, aim, _number(one, "", self._role(one, 34, LOCK_LETTERS)), 56),
            "rectangular": _column(
                {**title, "role": "small"},
                {"is": "row", "gap": 4, "parts": [number, words]},
                {"is": "gauge", "form": "bar", "value": value, "low": 0, "high": aim},
                gap=2,
            ),
            "inline": {"is": "text", "words": [f"{self._title}: ", value, f" {self._say['of']} {aim:g}"]},
        }

    def _waits(self, one: _One) -> bool:
        """Whether this number is how many cards wait for the person: a press on it opens the first of them."""
        rows = self._sources[one.name].rows
        return bool(rows) and set(rows[0]) == {"count", "first"}

    def _of_several(self, number: _One | None, lists: list[_One]) -> dict[Face, object]:
        """A number and lists, or several lists, each below its name; the latest goes first where room ends."""

        def latest(one: _One) -> str:
            return max((str(row.get(one.label) or "") for row in self._sources[one.name].rows), default="")

        def below_its_name(one: _One, most: int) -> list[Node]:
            rows = self._sources[one.name].rows
            none: Node = {"is": "text", "words": self._say["nothing"], "role": "note", "color": "quiet"}
            if one.name in self._secret:
                none["private"] = True
            return [_title(self._called(one.name)), _rows(one, most, role="note") if rows else none]

        main = lists[0] if any(each.name in self._secret for each in lists) else max(lists, key=latest)
        waits = number is not None and self._waits(number)
        if number is not None and (none := self._at_zero(number)):
            return self._of_what_comes(number, none, main, lists, below_its_name)
        head: Node | None = None
        if number is not None:
            shown = _number(number, self._unit if not waits else "", self._role(number, _NARROW))
            named = _title(self._waiting_words() if waits else self._called(number.name))
            head = _column({**shown, "say": f"{named['words']}"} if waits else shown, named, gap=1)
        tap: Node | None = {"is": "link", "to": "waiting", "parts": [head]} if waits and head is not None else head
        others = [each for each in lists if each is not main]
        counts: list[Node] = [
            {
                "is": "text",
                "words": [f"{self._called(each.name)}: ", {"$": each.name, "of": "count"}],
                "role": "small",
                "color": "quiet",
            }
            for each in others[:2]
        ]
        beside: list[Node | None] = [
            {**tap, "wide": _NARROW} if tap is not None else None,
            _column(*below_its_name(main, 3), *counts, gap=4, grow=True),
        ]
        medium: Node = {"is": "row", "gap": 16, "parts": [each for each in beside if each is not None]}
        large = _column(tap, *(_column(*below_its_name(each, 4), gap=4, grow=True) for each in lists[:3]), gap=12)
        few = _column(self._short_of(number, waits=waits), _column(*self._first_of(main), gap=2), gap=_SECTION)
        return self._opening(
            waits,
            {
                "small": few,
                "medium": medium,
                "large": large,
                "extraLarge": large,
                "circular": self._in_a_circle(number) if number is not None else self._round(main),
                "rectangular": _column(
                    {**_title(self._called(main.name)), "role": "small", "lines": 1},
                    {**self._first_of(main)[1], "lines": 2},
                ),
            },
        )

    @staticmethod
    def _opening(waits: bool, faces: dict[Face, object]) -> dict[Face, object]:
        """Where no part can be pressed by itself, all of the smallest ones leads to what waits."""
        return {
            size: {"root": face, "opens": "waiting"} if waits and size in {"small", "circular"} else face
            for size, face in faces.items()
        }

    def _short_of(self, number: _One | None, *, waits: bool) -> Node | None:
        """The number and its name in one line, for the smallest one: below each other they would fill it."""
        if number is None:
            return None
        named = self._waiting_words() if waits else self._called(number.name)
        named = named[:1].lower() + named[1:] if waits else named  # “2 warten auf dich” is one sentence
        shown = _number(number, "" if waits else self._unit, "title")
        return {"is": "row", "gap": 6, "parts": [shown, {**_title(named), "role": "small", "lines": 2, "grow": True}]}

    def _of_what_comes(
        self, number: _One, none: str, main: _One, lists: list[_One], below: Callable[[_One, int], list[Node]]
    ) -> dict[Face, object]:
        """The number is 0: what comes next stands first, and the words for the 0 quietly at the end."""
        waits, others = self._waits(number), [each for each in lists if each is not main]
        calm: Node = {"is": "text", "words": none, "role": "small", "color": "quiet", "lines": 1}
        end: Node = {"is": "link", "to": "waiting", "parts": [calm]} if waits else calm
        counts: list[Node] = [
            {**calm, "words": [f"{self._called(each.name)}: ", {"$": each.name, "of": "count"}]} for each in others[:2]
        ]
        feet: Node = {"is": "row", "gap": _SECTION, "parts": [*counts, {"is": "space"}, end]}
        large = _column(*(_column(*below(each, 4), gap=4, grow=True) for each in [main, *others][:3]), end, gap=12)
        return self._opening(
            waits,
            {
                "small": _column(_column(*self._first_of(main), gap=2), {"is": "space"}, calm, gap=4),
                "medium": _column(_column(*below(main, 3), gap=4, grow=True), feet, gap=_SECTION),
                "large": large,
                "extraLarge": large,
                "circular": self._in_a_circle(number),
                "rectangular": _column(
                    {**_title(self._called(main.name)), "role": "small", "lines": 1},
                    {**self._first_of(main)[1], "lines": 2},
                ),
            },
        )

    def _first_of(self, one: _One) -> list[Node]:
        """On the smallest one the first row stands alone, its second words below it: side by side both would be cut."""
        name = _title(self._called(one.name))
        if not self._sources[one.name].rows:
            none: Node = {"is": "text", "words": self._say["nothing"], "role": "note", "color": "quiet"}
            return [name, none | ({"private": True} if one.name in self._secret else {})]
        first: Node = {
            "is": "text",
            "words": {"$": f"{one.name}.{one.number}", "of": "first"},
            "role": "note",
            "lines": 2,
        }
        below: Node = {"is": "text", "words": {"$": f"{one.name}.{one.label}", "of": "first"}, "role": "small"}
        return [name, first, *([{**below, "color": "quiet"}] if one.label else [])]

    def _of_words(self, one: _One) -> dict[Face, object]:
        said: Node = {"$": f"{one.name}.{one.number}"}
        words: Node = {"is": "text", "words": said, "role": "title", "lines": 4}
        face = _column(_title(self._title), words, {"is": "space"}, gap=4)
        lock = _column({**_title(self._title), "role": "small"}, {**words, "role": "note", "lines": 2}, gap=1)
        small = _column(_title(self._title), {**words, "role": "body"}, {"is": "space"}, gap=4)
        return {
            "small": small,
            "medium": face,
            "large": face,
            "extraLarge": face,
            "circular": _symbol("bubble.left", self._title),
            "rectangular": lock,
            "inline": {"is": "text", "words": said},
        }

    def _of_rows(self, one: _One) -> dict[Face, object]:
        title = {**_title(self._title), "lines": 1}
        airy = len(self._sources[one.name].rows) <= _FEW

        def face(size: str, *, second: bool = True, role: str = "body", airy: bool = False) -> Node:
            if self._ticks:
                many = len(self._sources[one.name].rows)
                pairs = size == "medium" and many <= _PAIRS
                return _column(title, _to_tick(one, min(_ROWS[size], many), beside=pairs), gap=6)
            return _column(title, _rows(one, _ROWS[size], second=second, role=role, airy=airy), gap=6)

        return {
            "small": face("small", second=False, role="note"),
            "medium": face("medium"),
            "large": face("large", airy=airy),
            "extraLarge": face("extraLarge", airy=airy),
            "circular": self._round(one),
            "rectangular": _column(
                {**title, "role": "small"},
                {"is": "text", "words": {"$": f"{one.name}.{one.number}", "of": "first"}, "role": "note", "lines": 2},
                gap=1,
            ),
            "inline": {"is": "text", "words": {"$": f"{one.name}.{one.number}", "of": "first"}},
        }

    def _in_a_circle(self, one: _One) -> Node:
        """The number alone; one that is too long for a circle is rounded there, and spoken whole."""
        rows = self._sources[one.name].rows
        value = number_of(rows[-1].get(one.number)) if rows else None
        if value is None or width_of(_spelled(value), LOCK_LETTERS["small"], bold=True) < _CIRCLE:
            role = self._role(one, _CIRCLE, LOCK_LETTERS)
            return self._with_its_mark(one, _number(one, "", "title" if role == "hero" else role))
        said: Node = {"$": f"{one.name}.{one.number}"}
        return self._with_its_mark(one, {"is": "text", "words": _short(value), "role": "body", "say": said})

    def _with_its_mark(self, one: _One, shown: Node) -> Node:
        """In a circle a number alone says nothing: a symbol for what waits, else one short word of its name."""
        if self._waits(one):
            mark: Node = {"is": "icon", "name": "tray.fill", "role": "small", "say": self._waiting_words()}
            return _column(mark, shown, align="center", gap=1)
        words = [*self._called(one.name).split(), *self._title.split()] if len(self._all) > 1 else self._title.split()
        fits = [each for each in words if len(each) > _A_LETTER and width_of(each, LOCK_LETTERS["small"]) < _CIRCLE]
        word: Node | None = {"is": "text", "words": fits[0], "role": "small", "lines": 1} if fits else None
        return _column(shown, word, align="center", gap=0)

    def _round(self, one: _One) -> Node:
        """In a circle there is room for the day of the next date, or for how many rows there are."""
        rows = self._sources[one.name].rows
        if rows and {"day", "start"} <= set(rows[0]):
            day: Node = {"$": f"{one.name}.day", "of": "first"}
            return _column({"is": "text", "words": day, "role": "hero", "say": self._title}, align="center")
        many: Node = {"is": "number", "value": {"$": one.name, "of": "count"}, "role": "title", "say": self._title}
        return self._with_its_mark(one, many)

    def _of_nothing(self) -> dict[Face, object]:
        words: Node = {"is": "text", "words": self._say["nothing"], "role": "body", "color": "quiet", "lines": 2}
        words |= {"private": True} if self._secret else {}
        face = _column(_title(self._title), words, {"is": "space"})
        lock = _column({**_title(self._title), "role": "small"}, {**words, "role": "note"}, gap=1)
        none = _symbol("tray", f"{self._title}: {self._say['nothing']}")
        none |= {"private": True} if self._secret else {}
        return {
            "small": face,
            "medium": face,
            "large": face,
            "extraLarge": face,
            "circular": none,
            "rectangular": lock,
            "inline": words,
        }


def _beside(words: str, node: Node) -> Node:
    return {"is": "row", "parts": [{"is": "text", "words": words, "role": "body", "grow": True, "lines": 1}, node]}


def _symbol(name: str, say: str) -> Node:
    return {"is": "icon", "name": name, "role": "title", "say": say}


def _spelled(value: object) -> str:
    number = number_of(value)
    return "" if number is None else f"{number:,}"


def _short(value: float) -> str:
    """About how much it is, in four or five letters."""
    size, sign = abs(value), "-" if value < 0 else ""
    for step, letter in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if size >= step:
            return f"{sign}{size / step:.{0 if size >= 10 * step else 1}f}{letter}"
    return f"{value:.4g}"


def _named(name: str) -> str:
    """The name of a value as a heading: “goes_out_next” is “Goes out next”."""
    words = name.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def _behind(unit: str) -> str:
    return f" {unit}" if unit else ""


def countdown(title: str, until: str, since: str) -> dict[Face, object]:
    """The time that is left, and how much of it is over since it was made; the device counts."""
    clock: Node = {"is": "clock", "at": until, "shows": "until", "role": "hero"}
    day: Node = {"is": "clock", "at": until, "shows": "date", "role": "note", "color": "quiet"}
    face = _column({**_title(title), "lines": 2}, {**clock, "role": "title"}, day, {"is": "space"}, gap=4)
    ring: Node = {"is": "progress", "form": "ring", "from": since, "until": until, "color": "accent"}
    icon: Node = {"is": "icon", "name": "hourglass", "color": "accent", "say": title}
    medium = _column(_title(title), clock, day, {"is": "space"}, gap=6)
    around: Node = {
        "is": "layers",
        "align": "center",
        "parts": [{**ring, "wide": 140, "tall": 140}, {**icon, "role": "hero"}],
    }
    middle: Node = {"is": "row", "parts": [{"is": "space"}, around, {"is": "space"}]}
    large = _column(_title(title), clock, day, {"is": "space"}, middle, {"is": "space"}, gap=6)
    return {
        "small": face,
        "medium": medium,
        "large": large,
        "extraLarge": large,
        "circular": {"is": "layers", "align": "center", "parts": [ring, {**icon, "role": "title"}]},
        "rectangular": _column({**_title(title), "role": "small"}, {**clock, "role": "title"}, gap=1),
        "inline": {"is": "clock", "at": until, "shows": "until"},
    }


def long_text(title: str, name: str) -> dict[Face, object]:
    """A report or a file: its lines, as many as fit."""
    line: Node = {"each": name, "most": 40, "part": {"is": "text", "words": {"$": ".text"}, "role": "note", "lines": 3}}
    face = _column({**_title(title), "lines": 1}, {"is": "list", "gap": 4, "rows": [line], "grow": True})
    first: Node = {"is": "text", "words": {"$": f"{name}.text", "of": "first"}, "role": "note", "lines": 2}
    return {
        "small": face,
        "medium": face,
        "large": face,
        "extraLarge": face,
        "circular": _symbol("doc.text", title),
        "rectangular": _column({**_title(title), "role": "small", "lines": 1}, first, gap=1),
    }


def drawn(title: str, cell: str, *, german: bool) -> dict[Face, object]:
    """A random number, with a button for another one."""
    say = _WORDS[german]["another"]
    button: Node = {
        "is": "button",
        "press": {"do": "roll", "to": cell},
        "say": say,
        "parts": [{"is": "icon", "name": "arrow.clockwise", "role": "title", "color": "accent"}],
    }
    number: Node = {"is": "number", "value": {"$": cell}, "role": "hero"}
    face = _column({**_title(title), "lines": 2}, number, {"is": "space"}, button, gap=4)
    beside: Node = {"is": "row", "parts": [_column(_title(title), number, gap=2, grow=True), button]}
    return {
        "small": face,
        "medium": beside,
        "large": face,
        "extraLarge": face,
        "circular": {**number, "role": "title"},
        "rectangular": _column({**_title(title), "role": "small"}, {**number, "role": "title"}, gap=1),
    }


def waiting_cards(title: str, name: str = "waiting", *, german: bool, none: str = "") -> dict[Face, object]:
    """How many cards wait; a press opens the first of them. `none`: the words when nothing waits."""
    count: Node = {"is": "number", "value": {"$": f"{name}.count"}, "role": "hero"}
    calm: Node = {"is": "text", "words": none or _WORDS[german]["no one waits"], "role": "body", "color": "quiet"}
    some: Node = {"value": f"{name}.count", "above": 0}
    number: Node = {"when": some, "then": count, "else": {**calm, "lines": 2}}
    first: Node = {
        "when": some,
        "then": {
            "is": "text",
            "words": {"$": f"{name}.first", "before": "Zuerst: " if german else "First: "},
            "role": "small",
            "color": "quiet",
        },
    }
    wide: Node = {**count, "role": "title"}
    mark: Node = {"is": "icon", "name": "tray.fill", "role": "small", "say": _WORDS[german]["waiting"]}
    lock = _column(wide, {**_title(title), "role": "small", "lines": 1}, gap=0)
    home = {"root": _column(_title(title), number, first, gap=2), "opens": "waiting"}
    return {
        "small": home,
        "medium": home,
        "circular": {"root": _column(mark, wide, align="center", gap=1), "opens": "waiting"},
        "rectangular": {"root": lock, "opens": "waiting"},
    }


def counters(title: str, memory: Mapping[str, Memory], *, german: bool) -> dict[Face, object]:
    """Numbers that the person counts up with a button."""
    say, many = _WORDS[german], list(memory.items())

    def button(cell: str, by: float, icon: str, words: str) -> Node:
        return {
            "is": "button",
            "press": {"do": "add", "to": cell, "by": by},
            "say": words,
            "parts": [{"is": "icon", "name": icon, "role": "title", "color": "accent"}],
        }

    def goal(cell: str, held: Memory) -> Node | None:
        if held.goal is None:
            return None
        return {"is": "gauge", "form": "bar", "value": {"$": cell}, "low": 0, "high": held.goal, "color": "accent"}

    def one(cell: str, held: Memory, *, name: str, less: bool) -> Node:
        plus = button(cell, held.step, "plus", say["more"])
        minus = button(cell, -held.step, "minus", say["less"]) if less and held.start == held.low else None
        figure: Node = {"is": "number", "value": {"$": cell}, "role": "hero", "grow": True}
        presses: Node = {"is": "row", "gap": 12, "parts": [each for each in (figure, minus, plus) if each is not None]}
        words = f"{say['of']} {held.goal:g}" if held.goal is not None else ""
        aim: Node | None = {"is": "text", "words": words, "role": "small", "color": "quiet"} if words else None
        return _column({**_title(name), "lines": 1}, presses, goal(cell, held), aim, gap=5)

    cell, held = many[0]
    wide: Node = {
        "is": "row",
        "gap": 20,
        "parts": [
            {**one(name, each, name=each.label or name.replace("_", " "), less=False), "grow": True}
            for name, each in many[:2]
        ],
    }
    figure: Node = {"is": "number", "value": {"$": cell}, "role": "title"}
    ring: Node = {"is": "gauge", "form": "ring", "value": {"$": cell}, "low": 0, "high": held.goal or 1}
    round_: Node = {**figure, "role": "note" if (held.goal or 0) >= _THREE_DIGITS else "body"}
    large = _column(*(one(name, each, name=each.label or title, less=True) for name, each in many[:4]), gap=16)
    if len(many) == 1 and held.goal is not None:
        plus = button(cell, held.step, "plus", say["more"])
        minus = button(cell, -held.step, "minus", say["less"]) if held.start == held.low else None
        aim: Node = {"is": "text", "words": f"{say['of']} {held.goal:g}", "role": "note", "color": "quiet"}
        inside: Node = {
            "is": "layers",
            "align": "center",
            "parts": [
                {**ring, "wide": 170, "tall": 170, "color": "accent"},
                _column({**figure, "role": "hero"}, aim, align="center", gap=0),
            ],
        }
        middle: Node = {"is": "row", "parts": [{"is": "space"}, inside, {"is": "space"}]}
        presses: Node = {"is": "row", "gap": 12, "parts": [{"is": "space"}, *([minus] if minus else []), plus]}
        large = _column(_title(title), {"is": "space"}, middle, {"is": "space"}, presses, gap=8)
    words: Node = {"is": "row", "parts": [{**_title(title), "role": "small", "lines": 2, "grow": True}, figure]}
    return {
        "small": one(cell, held, name=title, less=False),
        "medium": wide if len(many) > 1 else one(cell, held, name=title, less=True),
        "large": large,
        "circular": _in_a_ring({"$": cell}, held.goal, round_, 56) if held.goal is not None else figure,
        "rectangular": _column(words, goal(cell, held), gap=2),
    }


__all__ = ["TICKED", "Faces", "countdown", "counters", "drawn", "long_text", "shape_of"]
