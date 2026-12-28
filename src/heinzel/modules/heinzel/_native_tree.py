"""The finished tree of one face: which parts there are, what each takes, and its bounds (ADR 0249).

Everything is checked here, on the tree as it goes to a device, never on a template: a value may have come from a
stranger. What is wrong is one line that says where and what to do.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import math
import re
from collections.abc import Callable, Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any, Final, cast
from urllib.parse import urlsplit

import heinzel.spec
from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._native_models import LOCK, Face
from heinzel.spec._unseen import without_unseen

type Node = dict[str, object]

MAX_NODES: Final = 100
MAX_DEPTH: Final = 5
"""With more, a widget can take the memory iOS gives it, and then stays empty. The app holds the same two."""
MAX_TEXT: Final = 200
MAX_POINTS: Final = 200
MAX_DAYS: Final = 371
MAX_MORE: Final = 99_999
MAX_PICTURES: Final = 4
MOST: Final = 1e12
ROLES: Final = frozenset({"ink", "quiet", "accent", "good", "warn", "bad", "ground", "card"})
_SAID_COLOURS: Final = {
    "red": "bad",
    "green": "good",
    "orange": "warn",
    "yellow": "warn",
    "blue": "accent",
    "gray": "quiet",
    "grey": "quiet",
    "secondary": "quiet",
    "muted": "quiet",
    "black": "ink",
    "white": "ink",
    "primary": "ink",
    "text": "ink",
    "background": "ground",
}
"""What a model writes for a role when it doesn't remember them."""
_SAID_ROLES: Final = {"headline": "title", "label": "note", "caption": "small", "subtitle": "note", "big": "hero"}
_HEX: Final = re.compile(r"#[0-9a-fA-F]{6}\Z")
_ID: Final = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_HOST: Final = re.compile(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]\Z")
_MOMENT: Final = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)\Z")

type Check = Callable[[object], object]


class TreeError(HeinzelError):
    """Something in a tree doesn't fit; the text says where and what to do, for the Heinzel."""


@cache
def icons() -> frozenset[str]:
    """The names of the icons that hz and the app both know."""
    listed = json.loads((Path(heinzel.spec.__file__).parent / "heinzel_card_icons.json").read_text(encoding="utf-8"))
    return frozenset(listed["icons"])


def safe_address(value: object) -> str:
    """An address a card may open: https, a host name, nothing hidden in it.

    Raises:
        ValueError: If it is anything else.
    """
    said = value if isinstance(value, str) else ""
    msg = "needs https://, a host name, and no user, port or IP address"
    try:
        parts = urlsplit(said)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise ValueError(msg) from None
    plain = said.isascii() and said.isprintable() and not set(said) & set(" \\\"'<>`")
    if not plain or len(said) > MAX_TEXT or parts.scheme != "https" or "@" in parts.netloc or port is not None:
        raise ValueError(msg)
    if not _HOST.match(host) or parts.netloc.casefold() != host:
        raise ValueError(msg)
    return said


def _text(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        msg = "needs words"
        raise ValueError(msg)  # noqa: TRY004 - all checks of a tree raise the same
    said = value if isinstance(value, str) else f"{value:g}"
    said = " ".join(str(without_unseen(clean_text(said))).split())
    if len(said) > MAX_TEXT:
        msg = f"has more than {MAX_TEXT} characters"
        raise ValueError(msg)
    return said


def _number(low: float = -MOST, high: float = MOST, *, empty: bool = False) -> Check:
    def check(value: object) -> object:
        if value is None and empty:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            msg = "needs a number" + (" or null" if empty else "")
            raise ValueError(msg)
        if not low <= value <= high:
            msg = f"needs a number from {low:g} to {high:g}"
            raise ValueError(msg)
        return int(value) if isinstance(value, float) and value.is_integer() else value

    return check


def _whole(low: int, high: int) -> Check:
    within = _number(low, high)

    def check(value: object) -> object:
        number = cast("float", within(value))
        if number != int(number):
            msg = "needs a whole number"
            raise ValueError(msg)
        return int(number)

    return check


def _one_of(*words: str, said: Mapping[str, str] | None = None) -> Check:
    def check(value: object) -> object:
        word = (said or {}).get(str(value), value)
        if word not in words:
            msg = f"is one of {', '.join(words)}"
            raise ValueError(msg)
        return word

    return check


def _yes(value: object) -> object:
    if not isinstance(value, bool):
        msg = "is true or false"
        raise ValueError(msg)  # noqa: TRY004 - all checks of a tree raise the same
    return value


def colour(value: object) -> object:
    """A role, or a pair for light and dark.

    Raises:
        ValueError: If it is neither.
    """
    if isinstance(value, str):
        role = _SAID_COLOURS.get(value.casefold(), value.casefold())
        if role in ROLES:
            return role
        if _HEX.match(value):
            return {"light": value.lower(), "dark": value.lower()}
    if isinstance(value, Mapping):
        pair = cast("Mapping[str, object]", value)
        if set(pair) == {"light", "dark"} and all(_HEX.match(str(each)) for each in pair.values()):
            return {name: str(each).lower() for name, each in pair.items()}
    msg = f'is one of {", ".join(sorted(ROLES))}, or {{"light": "#rrggbb", "dark": "#rrggbb"}}'
    raise ValueError(msg)


def _ground(value: object) -> object:
    if isinstance(value, Mapping) and "from" in value:
        shade = cast("Mapping[str, object]", value)
        angle = _number(0, 360)(shade.get("angle", 0))
        return {"from": colour(shade["from"]), "to": colour(shade.get("to")), "angle": angle}
    return colour(cast("Any", value))


def _moment(value: object) -> object:
    if not isinstance(value, str) or not _MOMENT.match(value):
        msg = "needs a moment with its zone, like 2027-01-31T18:00:00+01:00"
        raise ValueError(msg)
    return value


def _icon(value: object) -> object:
    if value not in icons():
        near = sorted(each for each in icons() if str(value).split(".")[0] in each.split("."))[:4]
        msg = f"has no icon {str(value)[:40]}" + (f"; there are {', '.join(near)}" if near else "; take circle.fill")
        raise ValueError(msg)
    return value


def _id(value: object) -> object:
    if not isinstance(value, str) or not _ID.match(value):
        msg = "is no name of hz"
        raise ValueError(msg)
    return value


def _to(value: object) -> object:
    return value if isinstance(value, str) and value in {"chat", "waiting"} else safe_address(value)


def _series(value: object) -> object:
    rows = cast("list[object]", value) if isinstance(value, list) else []
    if not 1 <= len(rows) <= 6:  # noqa: PLR2004 - more lines nobody can tell apart
        msg = "needs one to six series"
        raise ValueError(msg)
    found, many = list[object](), 0
    for each in rows:
        one: Mapping[str, object] = cast("Mapping[str, object]", each) if isinstance(each, Mapping) else {}
        points = one.get("points")
        if not isinstance(points, list) or not set(one) <= {"name", "color", "points"}:
            msg = "needs name, color and points, or name, color, data, x and y"
            raise ValueError(msg)
        pairs = list[object]()
        for point in cast("list[object]", points):
            pair = cast("list[object]", point) if isinstance(point, list | tuple) else []
            if len(pair) != 2:  # noqa: PLR2004 - a label and a number
                msg = 'has points like ["Mon", 3]'
                raise ValueError(msg)
            pairs.append([_text(pair[0]), _number(empty=True)(pair[1])])
        many += len(pairs)
        made: Node = {"name": _text(one.get("name", "")), "points": pairs}
        found.append(made | ({"color": colour(one["color"])} if one.get("color") is not None else {}))
    if many > MAX_POINTS:
        msg = f"has more than {MAX_POINTS} points"
        raise ValueError(msg)
    return found


def _days(value: object) -> object:
    many = cast("list[object]", value) if isinstance(value, list) else []
    if not 1 <= len(many) <= MAX_DAYS:
        msg = f"needs one to {MAX_DAYS} numbers from 0 to 1"
        raise ValueError(msg)
    return [_number(0, 1, empty=True)(each) for each in many]


_ANY: Final[dict[str, Check]] = {
    "color": colour,
    "ground": _ground,
    "corner": _number(0, 60),
    "pad": _number(0, 60),
    "wide": _number(1, 800),
    "tall": _number(1, 800),
    "grow": _yes,
    "weight": _one_of("regular", "medium", "bold", said={"semibold": "bold", "heavy": "bold", "normal": "regular"}),
    "say": _text,
    "private": _yes,
    "dim": _number(0, 1),
    "else": _text,
    "key": _id,
}
_GAP: Final = _number(0, 60)
_PARTS: Final = "parts"
_ALIGN: Final = {"left": "start", "leading": "start", "right": "end", "trailing": "end", "middle": "center"}
_LINE: Final = _one_of("start", "center", "end", said=_ALIGN | {"top": "start", "bottom": "end"})
_CORNERS: Final = ("start", "center", "end", "top", "bottom", "topStart", "topEnd", "bottomStart", "bottomEnd")
_ROLE: Final = _one_of("hero", "title", "body", "note", "small", said=_SAID_ROLES)

KINDS: Final[dict[str, tuple[dict[str, Check], frozenset[str]]]] = {
    "column": ({"gap": _GAP, "align": _LINE}, frozenset({_PARTS})),
    "row": ({"gap": _GAP, "align": _LINE}, frozenset({_PARTS})),
    "layers": ({"align": _one_of(*_CORNERS, said=_ALIGN)}, frozenset({_PARTS})),
    "grid": ({"columns": _whole(1, 12), "gap": _GAP}, frozenset({_PARTS, "columns"})),
    "space": ({"size": _number(0, 400)}, frozenset()),
    "rule": ({}, frozenset()),
    "text": ({"words": _text, "role": _ROLE, "lines": _whole(1, 4), "mono": _yes}, frozenset({"words"})),
    "clock": (
        {"at": _moment, "shows": _one_of("timer", "until", "since", "time", "date"), "role": _ROLE},
        frozenset({"at", "shows"}),
    ),
    "number": (
        {
            "value": _number(empty=True),
            "unit": _text,
            "digits": _whole(0, 3),
            "change": _one_of("up", "down", "same"),
            "role": _ROLE,
        },
        frozenset({"value"}),
    ),
    "icon": ({"name": _icon, "role": _ROLE}, frozenset({"name"})),
    "gauge": (
        {
            "value": _number(empty=True),
            "low": _number(),
            "high": _number(),
            "form": _one_of("ring", "arc", "bar"),
            "label": _text,
        },
        frozenset({"value", "high"}),
    ),
    "progress": ({"from": _moment, "until": _moment, "form": _one_of("bar", "ring")}, frozenset({"from", "until"})),
    "chart": (
        {
            "form": _one_of("bars", "line", "area", "dots", said={"bar": "bars", "lines": "line"}),
            "series": _series,
            "low": _number(),
            "high": _number(),
            "goal": _number(),
            "mark": _whole(0, MAX_POINTS),
            "axes": _one_of("none", "x", "xy"),
        },
        frozenset({"series"}),
    ),
    "days": (
        {"values": _days, "columns": _whole(1, 60), "rows": _whole(1, 60)},
        frozenset({"values"}),
    ),
    "list": ({"more": _whole(0, MAX_MORE), "gap": _GAP}, frozenset({"rows"})),
    "picture": ({"id": _id, "fit": _one_of("fill", "whole"), "words": _text}, frozenset({"id", "words"})),
    "shape": ({"form": _one_of("box", "round", "circle", "capsule")}, frozenset({"form"})),
    "wave": ({"level": _number(0, 1, empty=True)}, frozenset({"level"})),
    "button": ({"key": _id, "expect": lambda value: value}, frozenset({"key", _PARTS})),
    "link": ({"to": _to}, frozenset({"to", _PARTS})),
}
"""Each kind of part: what it takes, and what it can't do without."""
_INSIDE: Final = {"list": "rows"}
_PRESSED: Final = frozenset({"button", "link"})
_MANY: Final = frozenset({"list", "grid"})
_NOT_PRESSED: Final = frozenset({"list", "grid", "layers", "chart", "days"})
"""What stands in no button and no link: each of them is drawn a second time there, and these are large."""


def inside(node: Mapping[str, object]) -> list[Node]:
    """The parts or rows of a node."""
    return cast("list[Node]", node.get(_INSIDE.get(str(node.get("is")), _PARTS)) or [])


def walk(node: Node) -> Iterator[Node]:
    """A node and all that is in it.

    Yields:
        Each node, the outer one first.
    """
    yield node
    for each in inside(node):
        yield from walk(each)


class _Walker:
    def __init__(self, face: Face) -> None:
        self._face, self._many, self._pictures = face, 0, set[object]()

    def node(self, value: object, at: str, around: tuple[str, ...] = ()) -> Node:  # noqa: C901 - one node
        """The node as it goes out; `around`: the kinds it stands in, the outer one first.

        Raises:
            TreeError: If something of it doesn't fit.
        """
        if isinstance(value, str):
            value = {"is": "text", "words": value}
        if not isinstance(value, Mapping):
            msg = f'{at}: a part is an object like {{"is": "text", "words": "…"}}'
            raise TreeError(msg)
        said = {str(name): each for name, each in cast("Mapping[str, object]", value).items() if each is not None}
        said |= {
            name: None
            for name, each in cast("Mapping[str, object]", value).items()
            if each is None and name in {"value", "level"}
        }
        kind = said.pop("is", None)
        if not isinstance(kind, str) or kind not in KINDS:
            msg = f"{at}: there is no part {str(kind)[:30]}; there are {', '.join(KINDS)}"
            raise TreeError(msg)
        self._many += 1
        if self._many > MAX_NODES or len(around) >= MAX_DEPTH:
            msg = f"{at}: too much in one face: {MAX_NODES} parts and {MAX_DEPTH} deep at most"
            raise TreeError(msg)
        takes, needs = KINDS[kind]
        within = _INSIDE.get(kind, _PARTS)
        if missing := sorted(needs - set(said)):
            msg = f"{at} ({kind}) needs {', '.join(missing)}"
            raise TreeError(msg)
        made: Node = {"is": kind}
        for name, each in said.items():
            if name == within and within in needs:
                continue
            if (check := takes.get(name) or _ANY.get(name)) is None:
                msg = f"{at} ({kind}) has no {name[:30]}; it takes {', '.join([*takes, *(needs & {within})])}"
                raise TreeError(msg)
            try:
                made[name] = check(each)
            except ValueError as exc:
                msg = f"{at} ({kind}): {name} {exc}"
                raise TreeError(msg) from None
        self._check_place(made, at, around)
        if within in needs:
            many = said[within]
            if not isinstance(many, list):
                msg = f"{at} ({kind}): {within} is a list of parts"
                raise TreeError(msg)
            made[within] = [
                self.node(each, f"{at}.{within}[{place}]", (*around, kind))
                for place, each in enumerate(cast("list[object]", many))
            ]
        self._makes_sense(made, at)
        return made

    def _check_place(self, node: Node, at: str, around: tuple[str, ...]) -> None:
        kind = node["is"]
        if not _PRESSED.isdisjoint(around) and kind in _PRESSED | _NOT_PRESSED:
            msg = f"{at}: a {kind} can't stand inside a button or link; use words, icons and numbers there"
            raise TreeError(msg)
        if kind in _MANY and not _MANY.isdisjoint(around):
            msg = f"{at}: a {kind} can't stand inside a list or grid; use rows and columns there"
            raise TreeError(msg)
        if kind in _PRESSED and (self._face in LOCK or (kind == "link" and self._face == "small")):
            msg = f"{at}: {self._face} takes no {kind}; leave it out there"
            raise TreeError(msg)
        if kind == "picture":
            self._pictures.add(node["id"])
            if len(self._pictures) > MAX_PICTURES:
                msg = f"{at}: {MAX_PICTURES} pictures in one face at most"
                raise TreeError(msg)

    @staticmethod
    def _makes_sense(node: Node, at: str) -> None:
        kind = node["is"]
        low, high = node.get("low", 0 if kind == "gauge" else None), node.get("high")
        if isinstance(low, int | float) and isinstance(high, int | float) and low >= high:
            msg = f"{at} ({kind}): low must be smaller than high"
            raise TreeError(msg)
        if kind in _PRESSED and not any(
            (each["is"] in {"text", "clock"} and each.get("words", "clock")) or each["is"] in {"icon", "number"}
            for each in walk(node)
        ):
            msg = f"{at}: a {kind} needs words or an icon to be seen"
            raise TreeError(msg)


def finished(face: Face, value: object) -> Node:
    """One face as it goes to a device: `root`, `ground`, `tint`, `opens`, and `private` for the ground and the tint.

    Raises:
        TreeError: If something of it doesn't fit; the text says where.
    """
    said: dict[str, object] = dict(cast("Mapping[str, object]", value)) if isinstance(value, Mapping) else {}
    if "root" not in said:
        said = {"root": value}
    if more := sorted(set(said) - {"root", "ground", "tint", "opens", "private"}):
        msg = f"{face} has no {', '.join(more)}; it takes root, ground, tint and opens"
        raise TreeError(msg)
    made: Node = {"root": _Walker(face).node(said["root"], face)}
    for name, check in (("ground", _ground), ("tint", colour), ("opens", _opens)):
        try:
            made[name] = check(said[name]) if said.get(name) is not None else None
        except ValueError as exc:
            msg = f"{face}: {name} {exc}"
            raise TreeError(msg) from None
    if said.get("private") is True:  # its ground and tint follow a private value: a locked device takes its usual ones
        made["private"] = True
    return made


def _opens(value: object) -> object:
    return value if isinstance(value, str) and value in {"card", "chat", "waiting"} else safe_address(value)


__all__ = [
    "KINDS",
    "MAX_MORE",
    "MAX_PICTURES",
    "MAX_TEXT",
    "Node",
    "TreeError",
    "finished",
    "icons",
    "inside",
    "safe_address",
    "walk",
]
