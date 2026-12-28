"""Works on a picture, one step after the other (ADR 0236).

Every place in the steps is one in the first picture as it was shown, small, whatever was turned or cropped before:
`_now` follows it. The picture is always drawn anew on a sheet of its own, so what a step covers is gone, and no
note of the file, such as where a photo was taken, goes along.
"""

import base64
import ctypes
from collections.abc import Callable, Sequence
from ctypes import c_bool, c_double, c_int, c_size_t, c_uint32
from ctypes import c_void_p as Ref  # noqa: N812
from typing import Any, Final

from heinzel.modules.heinzel._making.letters import Colour, Letters, Look
from heinzel.modules.heinzel._making.places import Box, Dot, Turn, around, paper, slant_of_lines, turned, within
from heinzel.modules.heinzel._thing_reader import Mac, Point, Rect, Size, drawn, fitted, over

MOST: Final = 4_000
"""The longer side of a picture hz works on, in pixels."""
QUALITY: Final = 0.9
_SMALL: Final = 260
"""The longer side of the small grey copy in which hz looks for paper and lines."""
COLOURS: Final[dict[str, Colour]] = {
    "red": (0.90, 0.10, 0.12),
    "orange": (0.96, 0.52, 0.05),
    "yellow": (1.0, 0.83, 0.0),
    "green": (0.10, 0.62, 0.25),
    "blue": (0.08, 0.38, 0.88),
    "black": (0.0, 0.0, 0.0),
    "white": (1.0, 1.0, 1.0),
}
_LETTERS: Final = {"small": 0.028, "medium": 0.045, "large": 0.08}
_GREY: Final = 0
_SLIGHT: Final = 20.0
"""Up to so many degrees a straightened photo loses its slanted rims; turned further it keeps all, on white."""
_ABOUT: Final = 0.1
"""A box this close to the edges of a sheet of paper means the sheet: a share of its size."""


class Picture:
    """A picture while it is worked on."""

    def __init__(self, mac: Mac, raws: Sequence[tuple[bytes, list[str]]], seen: int) -> None:
        """`raws`: the picture, and those that may be put beside it, each with what it may be by Apple's name.

        `seen`: the longer side of the picture in which the places are.
        """
        self._mac, self._letters, self._raws = mac, Letters(mac), raws
        raw, kinds = raws[0]
        first = drawn(mac, raw, kinds, MOST)
        self.sheet: int = first[0]
        self.wide: int = first[1]
        self.high: int = first[2]
        self.before = first[3:]
        self._shown = fitted(self.wide, self.high, seen)
        self._now = Turn(self.wide / self._shown[0], 0.0, 0.0, self.high / self._shown[1])
        self._paper = list[Dot]()
        """The corners of the sheet of paper that was straightened, where they are now."""
        self._marks = list[Box]()
        """Where circles are now, so that words do not lie on them."""
        self.said = list[str]()
        """What hz found out itself on the way, for the one who asked."""

    def do(self, steps: Sequence[dict[str, Any]]) -> None:
        """Do all of them, in that order."""
        ways: dict[str, Callable[[dict[str, Any], bool], None]] = {
            "turn": self._turn,
            "mirror": self._mirror,
            "straighten": self._straighten,
            "crop": self._crop,
            "size": self._size,
            "light": self._light,
            "contrast": self._contrast,
            "gray": self._gray,
            "circle": self._circle,
            "arrow": self._arrow,
            "words": self._words,
            "black_out": self._black_out,
            "together": self._together,
        }
        self._hold(steps)
        for number, step in enumerate(steps):
            crops = any(each["do"] == "crop" for each in steps[number + 1 :])
            ways[step["do"]](step, crops)

    def _hold(self, steps: Sequence[dict[str, Any]]) -> None:
        """End if a place is not in the picture: then it was counted in another one."""
        for step in steps:
            dots = [step[name] for name in ("from", "to", "at") if step.get(name)]
            dots += [step["box"][:2], step["box"][2:]] if step.get("box") else []
            if any(
                not -0.1 * most <= value <= 1.1 * most
                for dot in dots
                for value, most in zip(dot, self._shown, strict=True)
            ):
                over("outside", before=self._shown)

    # What it is moved to ----------------------------------------------------------------------------------------------

    def _turn(self, step: dict[str, Any], _crops: bool) -> None:
        self._turn_by(float(step.get("degrees") or 90), whole=True)

    def _mirror(self, _step: dict[str, Any], _crops: bool) -> None:
        self._anew(self.wide, self.high, Turn(-1.0, 0.0, 0.0, 1.0, self.wide, 0.0))

    def _straighten(self, step: dict[str, Any], crops: bool) -> None:
        degrees = step.get("degrees")
        if degrees is None:
            grey, wide, high = self._grey()
            sheet = paper(grey, wide, high)
            slant = sheet[0] if sheet is not None else slant_of_lines(grey, wide, high)
            if slant is None:
                self.said.append(
                    "hz could not tell how far it is slanted and left it; say `degrees` if you see that it is"
                )
                return
            if sheet is not None:
                self._paper = [(x * self.wide / wide, y * self.wide / wide) for x, y in sheet[1]]
            degrees = -slant
            self.said.append(f"hz turned it by {degrees:.1f} degrees to make it straight")
        if abs(degrees) > 0.05:  # noqa: PLR2004 - less nobody sees
            self._turn_by(float(degrees), whole=crops or abs(degrees) > _SLIGHT)

    def _turn_by(self, degrees: float, *, whole: bool) -> None:
        turn, wide, high = turned(degrees, self.wide, self.high)
        if not whole:
            across, down = within(degrees, self.wide, self.high)
            turn = turn.then(Turn(x=(across - wide) / 2, y=(down - high) / 2))
            wide, high = across, down
        self._anew(round(wide), round(high), turn)

    def _crop(self, step: dict[str, Any], _crops: bool) -> None:
        sheet = self._sheet_of_paper()
        box = self._place(step["box"]) if step.get("box") else None
        if sheet is not None and (box is None or box.is_about(sheet, _ABOUT)):
            box = sheet
            self.said.append("hz cropped it to the sheet of paper it found")
        if box is None:
            self.said.append("hz found no sheet of paper to crop to and left the size; say a `box`")
            return
        box = box.inside(self.wide, self.high)
        if box.wide < 8 or box.high < 8:  # noqa: PLR2004 - nothing to see
            over("crop-empty")
        self._anew(round(box.wide), round(box.high), Turn(x=-box.left, y=-box.top))
        self._paper = []

    def _sheet_of_paper(self) -> Box | None:
        """Where the paper is, without a rim of the table; as it was found before the picture was turned, if it was."""
        corners = self._paper
        if not corners:
            grey, wide, high = self._grey()
            found = paper(grey, wide, high)
            if found is None:
                return None
            corners = [(x * self.wide / wide, y * self.wide / wide) for x, y in found[1]]
        box = around(corners)
        return box.larger(-0.008 * min(box.wide, box.high))

    def _size(self, step: dict[str, Any], _crops: bool) -> None:
        edge = min(int(step.get("pixels") or 1_200), MOST)
        scale = edge / max(self.wide, self.high)
        if scale > 1:
            self.said.append(f"it had only {max(self.wide, self.high)} pixels, so larger means softer")
        self._anew(max(1, round(self.wide * scale)), max(1, round(self.high * scale)), Turn(scale, 0.0, 0.0, scale))

    def _anew(self, wide: int, high: int, turn: Turn) -> None:
        """Draw the picture on a new sheet, moved by `turn`."""
        scale = min(1.0, MOST / max(wide, high))
        if scale < 1:
            turn, wide, high = turn.then(Turn(scale, 0.0, 0.0, scale)), round(wide * scale), round(high * scale)
        sheet = self._mac.canvas(max(1, wide), max(1, high))
        self._onto(sheet, high, self._image(), self.wide, self.high, turn)
        self._let_go()
        self.sheet, self.wide, self.high = sheet, max(1, wide), max(1, high)
        self._now = self._now.then(turn)
        self._paper = [turn.at(dot) for dot in self._paper]
        self._marks = [around([turn.at(dot) for dot in each.corners]) for each in self._marks]

    def _onto(self, sheet: int, high: float, image: int, wide: float, tall: float, turn: Turn) -> None:  # noqa: PLR0913, PLR0917 - a picture, its size, and where to
        """Draw `image` onto `sheet` as `turn` says; macOS counts from below, so both ends are turned over."""
        cg = self._mac.cg
        cg("CGContextSaveGState", None, Ref)(sheet)
        # top-left places p -> turn(p) -> below: (x, high - y); a picture is drawn from its own foot: (x, tall - y).
        whole = Turn(1, 0, 0, -1, 0, tall).then(turn).then(Turn(1, 0, 0, -1, 0, high))
        cg("CGContextConcatCTM", None, Ref, _Affine)(sheet, _Affine(*whole))
        cg("CGContextDrawImage", None, Ref, Rect, Ref)(sheet, Rect(Point(0, 0), Size(wide, tall)), image)
        cg("CGContextRestoreGState", None, Ref)(sheet)

    def _image(self) -> int:
        made: int | None = self._mac.cg("CGBitmapContextCreateImage", Ref, Ref)(self.sheet)
        return made or over("too-large")

    def _let_go(self) -> None:
        self._mac.cg("CGContextRelease", None, Ref)(self.sheet)

    def _grey(self) -> tuple[bytes, int, int]:
        """The picture small and grey, row after row from the top."""
        wide, high = fitted(self.wide, self.high, _SMALL)
        space = self._mac.cg("CGColorSpaceCreateDeviceGray", Ref)()
        sizes = (c_size_t, c_size_t, c_size_t, c_size_t)
        made = self._mac.cg("CGBitmapContextCreate", Ref, Ref, *sizes, Ref, c_uint32)
        small: int = made(None, wide, high, 8, wide, space, _GREY) or over("broken")
        self._mac.cg("CGContextSetInterpolationQuality", None, Ref, c_int)(small, 3)
        everything = Rect(Point(0, 0), Size(wide, high))
        self._mac.cg("CGContextDrawImage", None, Ref, Rect, Ref)(small, everything, self._image())
        data = self._mac.cg("CGBitmapContextGetData", Ref, Ref)(small)
        return ctypes.string_at(data, wide * high), wide, high

    # Its light --------------------------------------------------------------------------------------------------------

    def _light(self, step: dict[str, Any], _crops: bool) -> None:
        amount = max(-100.0, min(100.0, float(step.get("amount") or 30)))
        power = 2.0 ** (-amount / 60)
        self._each(bytes(round(255 * (value / 255) ** power) for value in range(256)))

    def _contrast(self, step: dict[str, Any], _crops: bool) -> None:
        amount = max(-100.0, min(100.0, float(step.get("amount") or 30)))
        by = 2.0 ** (amount / 60)
        self._each(bytes(min(255, max(0, round((value - 128) * by + 128))) for value in range(256)))

    def _each(self, table: bytes) -> None:
        """Change every value of the picture by a table."""
        data = self._mac.cg("CGBitmapContextGetData", Ref, Ref)(self.sheet)
        row: int = self._mac.cg("CGBitmapContextGetBytesPerRow", c_size_t, Ref)(self.sheet)
        for number in range(self.high):
            ctypes.memmove(data + number * row, ctypes.string_at(data + number * row, row).translate(table), row)

    def _gray(self, _step: dict[str, Any], _crops: bool) -> None:
        space = self._mac.cg("CGColorSpaceCreateDeviceGray", Ref)()
        sizes = (c_size_t, c_size_t, c_size_t, c_size_t)
        made = self._mac.cg("CGBitmapContextCreate", Ref, Ref, *sizes, Ref, c_uint32)
        grey: int = made(None, self.wide, self.high, 8, 0, space, _GREY) or over("too-large")
        everything = Rect(Point(0, 0), Size(self.wide, self.high))
        draw = self._mac.cg("CGContextDrawImage", None, Ref, Rect, Ref)
        draw(grey, everything, self._image())
        draw(self.sheet, everything, self._mac.cg("CGBitmapContextCreateImage", Ref, Ref)(grey))

    # What is drawn on it ----------------------------------------------------------------------------------------------

    def _place(self, box: Sequence[float]) -> Box:
        """Where a rectangle of the first picture is now: the upright one around it, if the picture was turned."""
        left, right = sorted((float(box[0]), float(box[2])))
        top, bottom = sorted((float(box[1]), float(box[3])))
        return around(self._now.at(dot) for dot in ((left, top), (right, top), (right, bottom), (left, bottom)))

    @property
    def _thick(self) -> float:
        return max(3.0, 0.007 * max(self.wide, self.high))

    def _pen(self, colour: Colour, wide: float) -> None:
        cg = self._mac.cg
        cg("CGContextSetRGBStrokeColor", None, Ref, *[c_double] * 4)(self.sheet, *colour, 1)
        cg("CGContextSetRGBFillColor", None, Ref, *[c_double] * 4)(self.sheet, *colour, 1)
        cg("CGContextSetLineWidth", None, Ref, c_double)(self.sheet, wide)
        cg("CGContextSetLineCap", None, Ref, c_int)(self.sheet, 1)
        cg("CGContextSetLineJoin", None, Ref, c_int)(self.sheet, 1)

    def _from_below(self, box: Box) -> Rect:
        return Rect(Point(box.left, self.high - box.bottom), Size(box.wide, box.high))

    def _circle(self, step: dict[str, Any], _crops: bool) -> None:
        box, colour = self._place(step["box"]), COLOURS[step.get("color") or "red"]
        least = 4 * self._thick
        box = box.larger(0.06 * max(box.wide, box.high) + max(0.0, least - min(box.wide, box.high)) / 2)
        rim = self._thick
        box = Box(
            max(rim, box.left), max(rim, box.top), min(self.wide - rim, box.right), min(self.high - rim, box.bottom)
        )
        draw = self._mac.cg("CGContextStrokeEllipseInRect", None, Ref, Rect)
        for ink, thick in ((_other(colour), 1.8 * self._thick), (colour, self._thick)):
            self._pen(ink, thick)
            draw(self.sheet, self._from_below(box))
        self._marks.append(box.larger(1.5 * self._thick))

    def _arrow(self, step: dict[str, Any], _crops: bool) -> None:
        begin, end = (self._now.at((float(dot[0]), float(dot[1]))) for dot in (step["from"], step["to"]))
        colour = COLOURS[step.get("color") or "red"]
        across, down = end[0] - begin[0], end[1] - begin[1]
        length = max(1.0, (across**2 + down**2) ** 0.5)
        across, down = across / length, down / length
        head = min(6 * self._thick, 0.6 * length)
        neck = (end[0] - across * head * 0.8, end[1] - down * head * 0.8)
        barbs = [
            (end[0] - across * head - side * down * head * 0.55, end[1] - down * head + side * across * head * 0.55)
            for side in (1, -1)
        ]
        cg = self._mac.cg
        for ink, more in ((_other(colour), 0.8 * self._thick), (colour, 0.0)):
            self._pen(ink, 1.2 * self._thick + more)
            self._path([begin, neck])
            cg("CGContextStrokePath", None, Ref)(self.sheet)
            cg("CGContextSetLineWidth", None, Ref, c_double)(self.sheet, max(1.0, more))
            self._path([end, *barbs, end])
            cg("CGContextDrawPath", None, Ref, c_int)(self.sheet, 3)  # filled, with its rim

    def _path(self, dots: Sequence[tuple[float, float]]) -> None:
        for number, (x, y) in enumerate(dots):
            name = "CGContextAddLineToPoint" if number else "CGContextMoveToPoint"
            self._mac.cg(name, None, Ref, c_double, c_double)(self.sheet, x, self.high - y)

    def _words(self, step: dict[str, Any], _crops: bool) -> None:
        x, y = self._now.at((float(step["at"][0]), float(step["at"][1])))
        colour = COLOURS[step.get("color") or "red"]
        size = max(12.0, _LETTERS[step.get("letters") or "medium"] * max(self.wide, self.high))
        self._write(str(step["text"]), x, y, size, colour)

    def _write(self, text: str, x: float, y: float, size: float, colour: Colour) -> None:
        """Words on a light or dark plate, their middle at `x`, `y`; always whole on the picture."""
        rows = [each for each in text.splitlines() if each.strip()][:12] or [" "]
        look = Look(size, bold=True, colour=colour)
        lines = [self._letters.line(row, look) for row in rows]
        most = max(width for _, width, _, _ in lines)
        room = 0.94 * self.wide
        if most > room:
            look = look._replace(size=size * room / most)
            lines = [self._letters.line(row, look) for row in rows]
            most = max(width for _, width, _, _ in lines)
        step = 1.2 * look.size
        rim = 0.35 * look.size
        wide, high = most + 2 * rim, step * len(lines) + rim
        left = min(max(0.0, x - wide / 2), max(0.0, self.wide - wide))
        top = min(max(0.0, y - high / 2), max(0.0, self.high - high))
        left, top = self._beside_marks(Box(left, top, left + wide, top + high))
        self._pen(_other(colour), 1)
        self._mac.cg("CGContextFillRect", None, Ref, Rect)(
            self.sheet, self._from_below(Box(left, top, left + wide, top + high))
        )
        for number, (line, width, up, down) in enumerate(lines):
            foot = top + rim / 2 + step * number + (step + up - down) / 2
            self._letters.draw(self.sheet, line, left + (wide - width) / 2, self.high - foot)

    def _beside_marks(self, plate: Box) -> tuple[float, float]:
        """Where a plate with words goes, so that it covers no circle: as near as there is room for it."""
        free = list[tuple[float, float, float]]()
        ways = [(plate.left, plate.top)]
        for mark in self._marks:
            ways += [
                (mark.left - plate.wide, plate.top),
                (mark.right, plate.top),
                (plate.left, mark.top - plate.high),
                (plate.left, mark.bottom),
            ]
        for left, top in ways:
            at = Box(left, top, left + plate.wide, top + plate.high)
            if at.inside(self.wide, self.high) == at and not any(at.meets(mark) for mark in self._marks):
                free.append((abs(left - plate.left) + abs(top - plate.top), left, top))
        return min(free)[1:] if free else (plate.left, plate.top)

    def _black_out(self, step: dict[str, Any], _crops: bool) -> None:
        box = self._place(step["box"])
        box = box.larger(0.04 * min(box.wide, box.high) + 2).inside(self.wide, self.high)
        box = Box(float(int(box.left)), float(int(box.top)), float(-int(-box.right)), float(-int(-box.bottom)))
        self._pen((0.0, 0.0, 0.0), 1)
        self._mac.cg("CGContextSetShouldAntialias", None, Ref, c_bool)(self.sheet, c_bool(False))  # noqa: FBT003 - a C function
        self._mac.cg("CGContextFillRect", None, Ref, Rect)(self.sheet, self._from_below(box))
        self._mac.cg("CGContextSetShouldAntialias", None, Ref, c_bool)(self.sheet, c_bool(True))  # noqa: FBT003 - a C function

    # Others beside it -------------------------------------------------------------------------------------------------

    def _together(self, step: dict[str, Any], _crops: bool) -> None:
        others = [drawn(self._mac, raw, kinds, MOST // 2) for raw, kinds in self._raws[1:]]
        image = self._mac.cg("CGBitmapContextCreateImage", Ref, Ref)
        parts = [(image(each[0]), each[1], each[2]) for each in others]
        own = min(int(step.get("first") or 0), len(parts))
        parts.insert(own, (self._image(), self.wide, self.high))
        captions: list[str] = step.get("captions") or []
        cells, wide, high, size = _laid_out(
            [(across, down) for _, across, down in parts], step.get("layout") or "row", bool(captions)
        )
        sheet, before = self._mac.canvas(wide, high), self.sheet
        for number, ((picture, across, down), box) in enumerate(zip(parts, cells, strict=True)):
            scale = box.wide / across
            turn = Turn(scale, 0.0, 0.0, scale, box.left, box.top)
            self._onto(sheet, high, picture, across, down, turn)
            if number == own:
                self._now = self._now.then(turn)
        self.sheet, self.wide, self.high = sheet, wide, high
        self._mac.cg("CGContextRelease", None, Ref)(before)
        self._captions(captions, cells, size)

    def _captions(self, captions: Sequence[str], cells: Sequence[Box], size: float) -> None:
        """A line below each picture, all as large as the longest of them allows."""
        rows = [(" ".join(text.split()), box) for text, box in zip(captions, cells, strict=False)]
        look = Look(size, colour=(0.12, 0.12, 0.14))
        room = min((box.wide / max(1.0, self._letters.line(text, look)[1]) for text, box in rows), default=1.0)
        look = look._replace(size=size * max(0.5, min(1.0, room)))
        for text, box in rows:
            line, width, up, _ = self._letters.line(text, look)
            self._letters.draw(
                self.sheet, line, box.left + (box.wide - width) / 2, self.high - box.bottom - 0.35 * size - up
            )

    # What comes out ---------------------------------------------------------------------------------------------------

    def out(self, kind: str) -> str:
        """The picture as a new file in base64: `jpeg` or `png`."""
        return self._mac.written(self.sheet, f"public.{kind}", QUALITY)

    def small(self, edge: int) -> str:
        """The same small, as a JPEG, to look at."""
        wide, high = fitted(self.wide, self.high, edge)
        sheet = self._mac.canvas(wide, high)
        everything = Rect(Point(0, 0), Size(wide, high))
        self._mac.cg("CGContextDrawImage", None, Ref, Rect, Ref)(sheet, everything, self._image())
        return self._mac.jpeg(sheet)


class _Affine(ctypes.Structure):
    """A `CGAffineTransform`."""

    _fields_ = tuple((name, c_double) for name in ("a", "b", "c", "d", "tx", "ty"))


def _other(colour: Colour) -> Colour:
    """White around dark and strong colours, black around light ones: so it is seen on any ground."""
    light = 0.3 * colour[0] + 0.59 * colour[1] + 0.11 * colour[2]
    return (0.08, 0.08, 0.08) if light > 0.62 else (1.0, 1.0, 1.0)  # noqa: PLR2004 - where the eye turns


def _laid_out(sizes: Sequence[tuple[float, float]], layout: str, captions: bool) -> tuple[list[Box], int, int, float]:
    """Where each picture stands, how large the sheet is, and how large the words below a picture are."""
    many = len(sizes)
    columns = many if layout == "row" else 1 if layout == "column" else 2 if many <= 4 else 3  # noqa: PLR2004 - two by two
    gap = 24.0
    rows = [sizes[start : start + columns] for start in range(0, many, columns)]
    across_all = max(sum((900 / d if layout == "row" else 1_000 / a) * a for a, d in row) for row in rows)
    letters = max(36.0, 0.03 * across_all)  # still read when the whole sheet is as wide as a screen
    below = 1.9 * letters if captions else 0.0
    cells, top, widest = list[Box](), gap, 0.0
    for row in rows:
        # In a row all are as high, in a column all as wide.
        scales = [900 / down for _, down in row] if layout == "row" else [1_000 / across for across, _ in row]
        shown = [(across * scale, down * scale) for (across, down), scale in zip(row, scales, strict=True)]
        left, high = gap, max(down for _, down in shown)
        for across, down in shown:
            cells.append(Box(left, top + (high - down) / 2, left + across, top + (high + down) / 2))
            left += across + gap
        widest, top = max(widest, left), top + high + below + gap
    scale = min(1.0, MOST / max(widest, top))
    return (
        [Box(*(each * scale for each in cell)) for cell in cells],
        round(widest * scale),
        round(top * scale),
        letters * scale,
    )


def work_on(asked: dict[str, Any], files: Sequence[bytes]) -> dict[str, object]:
    """Do the steps with a picture, and give it back whole and small."""
    if sum(map(len, files)) > 120 * 1024 * 1024:
        over("too-large")
    made = Picture(Mac(), list(zip(files, asked["kinds"], strict=True)), int(asked["seen"]))
    made.do(asked["steps"])
    return {
        "file": made.out(asked["form"]),
        "small": made.small(int(asked["edge"])),
        "width": made.wide,
        "height": made.high,
        "before": made.before,
        "said": made.said,
    }


def decoded(files: Sequence[str]) -> list[bytes]:
    """The files that came in."""
    return [base64.b64decode(each) for each in files]


__all__ = ["COLOURS", "MOST", "decoded", "work_on"]
