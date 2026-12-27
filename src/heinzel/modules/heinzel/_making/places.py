"""Where things are in a picture: turns, the sheet of paper on a photo, and the slant of its lines (ADR 0236).

Only numbers. A place is counted from the top left, `x` to the right and `y` down, as people and models do.
"""

import math
from collections.abc import Iterable, Sequence
from typing import Final, NamedTuple

type Dot = tuple[float, float]

_SMALLEST, _LARGEST = 0.12, 0.97
"""How much of a photo a sheet of paper covers, at least and at most, to be taken for one."""
_FULL: Final = 0.8
"""How much of the rectangle around it a sheet fills; anything less has another form."""
_SLANTS: Final = 15.0
_DOTS: Final = 5_000


class Turn(NamedTuple):
    """How a place of the first picture moves to where it is now: scaled, turned and pushed."""

    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    x: float = 0.0
    y: float = 0.0

    def at(self, dot: Dot) -> Dot:
        """Where a place is now."""
        x, y = dot
        return self.a * x + self.c * y + self.x, self.b * x + self.d * y + self.y

    def then(self, after: "Turn") -> "Turn":
        """This one, and `after` it."""
        x, y = after.at((self.x, self.y))
        return Turn(
            after.a * self.a + after.c * self.b,
            after.b * self.a + after.d * self.b,
            after.a * self.c + after.c * self.d,
            after.b * self.c + after.d * self.d,
            x,
            y,
        )


class Box(NamedTuple):
    """A rectangle that stands straight."""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def wide(self) -> float:
        """How wide it is."""
        return self.right - self.left

    @property
    def high(self) -> float:
        """How high it is."""
        return self.bottom - self.top

    @property
    def corners(self) -> tuple[Dot, Dot, Dot, Dot]:
        """Its four corners."""
        return (self.left, self.top), (self.right, self.top), (self.right, self.bottom), (self.left, self.bottom)

    def meets(self, other: "Box") -> bool:
        """Whether they lie on each other anywhere."""
        across = self.left < other.right and other.left < self.right
        return across and self.top < other.bottom and other.top < self.bottom

    def is_about(self, other: "Box", share: float) -> bool:
        """Whether each side is where that of `other` is, but for a share of its size."""
        across, down = share * other.wide, share * other.high
        return max(abs(self.left - other.left), abs(self.right - other.right)) <= across and (
            max(abs(self.top - other.top), abs(self.bottom - other.bottom)) <= down
        )

    def inside(self, wide: float, high: float) -> "Box":
        """The part of it on a sheet of this size."""
        left, right = (min(max(0.0, each), wide) for each in (self.left, self.right))
        top, bottom = (min(max(0.0, each), high) for each in (self.top, self.bottom))
        return Box(left, top, right, bottom)

    def larger(self, by: float) -> "Box":
        """The same with `by` more on each side."""
        return Box(self.left - by, self.top - by, self.right + by, self.bottom + by)


def around(dots: Iterable[Dot]) -> Box:
    """The rectangle around some places."""
    across, down = zip(*dots, strict=True)
    return Box(min(across), min(down), max(across), max(down))


def turned(degrees: float, wide: float, high: float) -> tuple[Turn, float, float]:
    """A turn to the right by `degrees`, and the size of the sheet that then holds all of it."""
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    across, down = abs(wide * cos) + abs(high * sin), abs(wide * sin) + abs(high * cos)
    x, y = across / 2 - (cos * wide - sin * high) / 2, down / 2 - (sin * wide + cos * high) / 2
    return Turn(cos, sin, -sin, cos, x, y), across, down


def within(degrees: float, wide: float, high: float) -> tuple[float, float]:
    """The largest upright rectangle without a corner of the background, once a picture was turned by `degrees`."""
    sin, cos = abs(math.sin(math.radians(degrees))), abs(math.cos(math.radians(degrees)))
    long, short = max(wide, high), min(wide, high)
    if short <= 2 * sin * cos * long or abs(sin - cos) < 1e-9:  # noqa: PLR2004 - two corners touch the long side
        half = short / 2
        across, down = half / max(sin, 1e-9), half / max(cos, 1e-9)
        return (across, down) if wide >= high else (down, across)
    twice = cos * cos - sin * sin
    return (wide * cos - high * sin) / twice, (high * cos - wide * sin) / twice


def between(grey: bytes) -> int:
    """The grey that best parts the light from the dark (Otsu)."""
    counts = [0] * 256
    for value in grey:
        counts[value] += 1
    whole, total = sum(value * count for value, count in enumerate(counts)), len(grey)
    dark = summed = 0
    best, found = -1.0, 127
    for value, count in enumerate(counts):
        dark, summed = dark + count, summed + value * count
        if not dark or dark == total:
            continue
        apart = dark * (total - dark) * (summed / dark - (whole - summed) / (total - dark)) ** 2
        if apart > best:
            best, found = apart, value
    return found


def paper(grey: bytes, wide: int, high: int) -> tuple[float, list[Dot]] | None:
    """The light sheet on a darker ground: how far it is turned to the right, and its corners. None without one."""
    limit = between(grey)
    light = bytearray(value > limit for value in grey)
    most = _largest(light, wide, high)
    if not _SMALLEST * wide * high <= len(most) <= _LARGEST * wide * high:
        return None
    edge = _hull([(at % wide, at // wide) for at in _rims(most, wide)])
    if len(edge) < 3:  # noqa: PLR2004 - a line is no sheet
        return None
    slant, corners, area = min((_boxed(edge, angle) for angle in _angles(edge)), key=lambda each: each[2])
    if len(most) < _FULL * area:
        return None
    return slant, corners


def _largest(light: bytearray, wide: int, high: int) -> list[int]:
    """The largest patch of light that hangs together."""
    best = list[int]()
    for start in range(wide * high):
        if not light[start]:
            continue
        light[start], patch = 0, [start]
        for at in patch:
            x = at % wide
            for to, there in ((at - 1, x > 0), (at + 1, x < wide - 1), (at - wide, True), (at + wide, True)):
                if there and 0 <= to < len(light) and light[to]:
                    light[to] = 0
                    patch.append(to)
        if len(patch) > len(best):
            best = patch
    return best


def _rims(patch: Sequence[int], wide: int) -> list[int]:
    """The first and the last of each row: no other can be a corner."""
    rows = dict[int, tuple[int, int]]()
    for at in patch:
        first, last = rows.get(at // wide, (at, at))
        rows[at // wide] = (min(first, at), max(last, at))
    return [at for row in rows.values() for at in row]


def _hull(dots: Sequence[Dot]) -> list[Dot]:
    """The places at the outside of them all."""
    ordered = sorted(set(dots))

    def side(run: Iterable[Dot]) -> list[Dot]:
        made = list[Dot]()
        for dot in run:
            while len(made) > 1 and _left_of(made[-2], made[-1], dot) <= 0:
                made.pop()
            made.append(dot)
        return made[:-1]

    return side(ordered) + side(reversed(ordered))


def _left_of(a: Dot, b: Dot, c: Dot) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _angles(edge: Sequence[Dot]) -> list[float]:
    """The slant of each side, between -45 and 45 degrees; the smallest box around has one of them."""
    found = list[float]()
    for a, b in zip(edge, [*edge[1:], edge[0]], strict=True):
        found.append((math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) + 45) % 90 - 45)
    return found


def _boxed(edge: Sequence[Dot], angle: float) -> tuple[float, list[Dot], float]:
    back, _, _ = turned(-angle, 0, 0)
    box = around(back.at(dot) for dot in edge)
    out, _, _ = turned(angle, 0, 0)
    corners = [(box.left, box.top), (box.right, box.top), (box.right, box.bottom), (box.left, box.bottom)]
    return angle, [out.at(dot) for dot in corners], max(1.0, box.wide * box.high)


def slant_of_lines(grey: bytes, wide: int, high: int) -> float | None:
    """How far lines of print are turned to the right, by how sharply rows of ink and rows of paper part."""
    limit = between(grey) * 0.9
    dark = [(at % wide, at // wide) for at, value in enumerate(grey) if value < limit]
    if not 200 < len(dark) < 0.5 * wide * high:  # noqa: PLR2004 - too little ink to tell, or no paper
        return None
    dark = dark[:: max(1, len(dark) // _DOTS)]

    def sharp(angle: float) -> float:
        sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        rows = [0] * (wide + 2 * high)
        for x, y in dark:
            rows[int(y * cos - x * sin) + wide] += 1
        return float(sum(count * count for count in rows))

    rough = [step * 1.0 for step in range(-int(_SLANTS), int(_SLANTS) + 1)]
    said = {angle: sharp(angle) for angle in rough}
    best = max(said, key=lambda angle: said[angle])
    fine = max((best + step / 10 for step in range(-9, 10)), key=sharp)
    usual = sorted(said.values())[len(said) // 2]
    return fine if sharp(fine) > 1.15 * usual and abs(fine) < _SLANTS else None


__all__ = ["Box", "Dot", "Turn", "around", "paper", "slant_of_lines", "turned", "within"]
