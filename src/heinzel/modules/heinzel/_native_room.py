"""Whether a finished face can be read: its colours against their ground, and its words in the room there is (ADR 0249).

The room is an estimate: the widths of the system's letters, the points of a small iPhone, and nine tenths as the
smallest size a word may shrink to. A list may be longer than its room, for the app counts what is left. What may be
cut, such as the end of a long title, is no mistake; a number that doesn't fit is one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterator, Mapping
from typing import Any, Final, cast

from heinzel.modules.heinzel._native_models import LOCK, Face
from heinzel.modules.heinzel._native_tree import Node, TreeError, inside

ROOM: Final[dict[Face, tuple[float, float]]] = {
    "small": (116, 100),
    "medium": (289, 100),
    "large": (289, 276),
    "extraLarge": (640, 274),
    "circular": (56, 56),
    "rectangular": (150, 48),
    "inline": (230, 20),
}
"""Points inside the margins and above the line that says who made it, on the smallest iPhone and iPad."""
LETTERS: Final = {"hero": 40.0, "title": 20.0, "body": 15.0, "note": 13.0, "small": 11.0}
LOCK_LETTERS: Final = {"hero": 26.0, "title": 16.0, "body": 13.0, "note": 12.0, "small": 12.0}
_LINE: Final = 1.2
_LEAST: Final = 0.9
"""The app draws words this much smaller before it cuts them."""
_LEAST_TALL: Final = 0.84
"""The same for a whole face that is too tall."""
_NARROW: Final = frozenset("iljI.,:;'|!()[] ftr-1")
_WIDE: Final = frozenset("mwMW@%—…")
_GAP: Final = 6.0
_PALETTE: Final[dict[str, tuple[str, str]]] = {
    "ink": ("#1b1b1f", "#f2f2f5"),
    "quiet": ("#5f6068", "#a5a6ae"),
    "accent": ("#2f5fd0", "#8fb0ff"),
    "good": ("#1c7a3e", "#6fd08c"),
    "warn": ("#8a5a00", "#f0b849"),
    "bad": ("#c0271f", "#ff8a80"),
    "ground": ("#ffffff", "#1c1c1e"),
    "card": ("#f2f2f5", "#2c2c2e"),
}
"""About what the roles are; the app has the person's theme."""
_READ: Final = 4.5
_LARGE: Final = 3.0


def width_of(words: str, letters: float, *, bold: bool = False) -> float:
    """How wide these words are, about."""
    share = sum(
        0.31 if each in _NARROW else 0.88 if each in _WIDE else 0.66 if each.isupper() else 0.56 for each in words
    )
    wide = sum(0.44 for each in words if ord(each) > 0x2E80)  # noqa: PLR2004 - from there on letters are square
    return (share + wide) * letters * (1.06 if bold else 1.0)


def _luminance(colour: str) -> float:
    def part(at: int) -> float:
        value = int(colour[at : at + 2], 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4  # noqa: PLR2004 - as WCAG says

    return 0.2126 * part(1) + 0.7152 * part(3) + 0.0722 * part(5)


def contrast(one: str, other: str) -> float:
    """How well one colour is seen on another: 1 to 21."""
    light, dark = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _pair(colour: object) -> tuple[str, str]:
    if isinstance(colour, Mapping):
        said = cast("Mapping[str, object]", colour)
        if "from" in said:
            return _pair(said["from"])
        return str(said["light"]), str(said["dark"])
    return _PALETTE.get(str(colour), _PALETTE["ink"])


def _spelled(node: Node) -> str:
    """The words a part shows, as wide as they get."""
    kind = node["is"]
    if kind == "number":
        value = node.get("value")
        digits = cast("int | None", node.get("digits"))
        said = "–" if value is None else f"{value:,.{digits}f}" if digits is not None else f"{value:,}"  # noqa: RUF001
        return " ".join(filter(None, (said, str(node.get("unit") or "")))) + (" ↑" if node.get("change") else "")
    if kind == "clock":
        return {"time": "00:00", "date": "Mon 30 Sep"}.get(str(node.get("shows")), "00:00:00")
    return str(node.get("words", ""))


def _role(node: Node) -> str:
    return str(node.get("role") or ("title" if node["is"] == "number" else "body"))


_NARROW_PARTS: Final = {"gauge": 44.0, "progress": 44.0}
_FLAT: Final = {
    "chart": 34.0,
    "days": 30.0,
    "gauge": 40.0,
    "picture": 30.0,
    "wave": 20.0,
    "shape": 8.0,
}
"""The least height at which such a part still says something."""


class _Room:
    """A rough layout of one face: how tall each part is in the width it gets."""

    def __init__(self, face: Face) -> None:
        self._face, self._letters = face, LOCK_LETTERS if face in LOCK else LETTERS

    def _least(self, node: Node) -> float:
        """The width a part needs in a row before the free room is shared."""
        if isinstance(node.get("wide"), int | float):
            return float(cast("float", node["wide"]))
        kind, letters = node["is"], self._letters[_role(node)]
        children = [self._least(each) for each in inside(node)]
        if kind in {"number", "clock"}:
            least = width_of(_spelled(node), letters, bold=True)
        elif kind == "text":
            least = min(width_of(_spelled(node), letters), 60.0)
        elif kind in {"row", "link", "button"} and children:
            least = sum(children) + self._gap(node) * (len(children) - 1)
        else:
            least = max(children, default=_NARROW_PARTS.get(str(kind), letters * 1.25 if kind == "icon" else 8.0))
        return least + self._pad(node)

    @staticmethod
    def _pad(node: Node) -> float:
        return 2 * float(cast("float", node.get("pad") or 0))

    @staticmethod
    def _gap(node: Node) -> float:
        gap = node.get("gap")
        return float(cast("float", gap)) if gap is not None else _GAP

    def _greedy(self, node: Node) -> bool:
        return (
            node.get("grow") is True
            or node["is"] in {"text", "chart", "list", "days", "wave", "grid", "picture"}
            or (node["is"] in {"progress", "gauge"} and node.get("form", "bar") == "bar")
            or any(self._greedy(each) for each in inside(node))
        )

    def tall(self, node: Node, wide: float, at: str) -> float:
        """How tall it is in this width.

        Raises:
            TreeError: If a number or a clock is wider than its room.
        """
        inner = wide - self._pad(node)
        if isinstance(node.get("wide"), int | float):
            inner = min(inner, float(cast("float", node["wide"])))
        needs = self._needs(node, inner, at)
        fixed = node.get("tall")
        return float(cast("float", fixed)) if isinstance(fixed, int | float) else needs + self._pad(node)

    @staticmethod
    def _flat(node: Node) -> float:
        kind = str(node["is"])
        return 8.0 if kind == "gauge" and node.get("form") == "bar" else _FLAT.get(kind, 6.0)

    def _needs(self, node: Node, inner: float, at: str) -> float:
        kind = node["is"]
        if kind in {"text", "number", "clock"}:
            return self._words(node, inner, at)
        if kind == "row":
            return self._row(node, inner, at)
        width = self._column(node, inner)
        parts = [self.tall(each, width, f"{at}[{place}]") for place, each in enumerate(inside(node))]
        if kind in {"layers", "list"}:  # of a list the app shows what fits, one row at least
            return max(parts, default=0)
        if kind == "grid":
            columns = int(cast("int", node["columns"]))
            parts = [max(parts[first : first + columns]) for first in range(0, len(parts), columns)]
        if parts:
            return sum(parts) + self._gap(node) * (len(parts) - 1)
        return self._letters[_role(node)] * _LINE if kind == "icon" else self._flat(node)

    def _column(self, node: Node, wide: float) -> float:
        if node["is"] != "grid":
            return wide
        columns = int(cast("int", node["columns"]))
        return (wide - self._gap(node) * (columns - 1)) / columns

    def _row(self, node: Node, wide: float, at: str) -> float:
        many = inside(node)
        least = [self._least(each) for each in many]
        free = wide - sum(least) - self._gap(node) * max(0, len(many) - 1)
        greedy = [self._greedy(each) for each in many]
        share = free / sum(greedy) if free > 0 and any(greedy) else 0.0
        squeeze = max(_LEAST, wide / (wide - free)) if free < 0 else 1.0
        return max(
            (
                self.tall(each, (width + (share if grows else 0.0)) * squeeze, f"{at}[{place}]")
                for place, (each, width, grows) in enumerate(zip(many, least, greedy, strict=True))
            ),
            default=0,
        )

    def _words(self, node: Node, wide: float, at: str) -> float:
        role, words = _role(node), _spelled(node)
        letters = self._letters[role]
        needs = width_of(words, letters, bold=role in {"hero", "title"})
        if node["is"] != "text" or role == "hero":
            if needs * _LEAST > wide + 1:
                smaller = {"hero": "title", "title": "body", "body": "note"}.get(role, "small")
                msg = (
                    f"{at}: “{words[:30]}” is too wide for {self._face} there: give it role {smaller}, fewer words "
                    "or a line of its own"
                )
                raise TreeError(msg)
            return letters * _LINE
        lines = min(int(cast("int", node.get("lines") or 1)), max(1, -int(-needs * _LEAST // max(wide, 1))))
        return lines * letters * _LINE


def _grounds(node: Node, ground: object) -> Iterator[tuple[Node, object]]:
    here = node.get("ground") or ground
    yield node, here
    for each in inside(node):
        yield from _grounds(each, here)


def readable(face: Face, made: Mapping[str, object]) -> None:
    """Hold a finished face against its room and its colours.

    Raises:
        TreeError: If a number is cut, it is too tall, or words can't be read on their ground.
    """
    root = cast("Node", made["root"])
    wide, tall = ROOM[face]
    needs = _Room(face).tall(root, wide, f"{face}.root")
    if needs * _LEAST_TALL > tall + 2:
        over = max(1, round((needs * _LEAST_TALL - tall) / (LETTERS["note"] * _LINE)))
        msg = (
            f"{face} is too full: about {over} line{'s' if over > 1 else ''} too tall. Leave something out, or put "
            "rows into a list, which shows what fits"
        )
        raise TreeError(msg)
    if face in LOCK:  # the system draws those in one colour
        return
    for node, ground in _grounds(root, made.get("ground") or "ground"):
        if node["is"] not in {"text", "number", "clock", "icon"}:
            continue
        colour, least = node.get("color") or "ink", _LARGE if _role(node) in {"hero", "title"} else _READ
        if isinstance(colour, str) and not isinstance(ground, Mapping):
            continue  # both by role: the theme sees to it
        for one, other, when in zip(_pair(colour), _pair(cast("Any", ground)), ("light", "dark"), strict=True):
            if contrast(one, other) < least:
                msg = (
                    f"{face}: “{_spelled(node)[:30] or node.get('name')}” can't be read in {when} mode: {one} on "
                    f"{other}. Take a role such as ink, or another pair of colours"
                )
                raise TreeError(msg)


__all__ = ["LETTERS", "LOCK_LETTERS", "ROOM", "contrast", "readable", "width_of"]
