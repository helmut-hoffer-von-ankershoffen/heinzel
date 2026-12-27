"""Pages of A4 with words on them, as a PDF; and a drawing (SVG) as a picture (ADR 0236)."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._making.letters",
]

import ctypes
from collections.abc import Sequence
from ctypes import CFUNCTYPE, byref, c_char_p, c_double, c_long
from ctypes import c_void_p as Ref  # noqa: N812
from typing import Any, Final, NamedTuple

from heinzel.modules.heinzel._making.letters import BLACK, Letters, Look, Range
from heinzel.modules.heinzel._thing_reader import Mac, Point, Rect, Size, over

WIDE, HIGH, EDGE = 595.28, 841.89, 71.0
ROOM: Final = WIDE - 2 * EDGE
MOST_PAGES: Final = 300
_GREY, _LINK, _HAIR = (0.35, 0.35, 0.35), (0.09, 0.34, 0.67), (0.78, 0.78, 0.78)
_SIZES: Final = {1: 18.0, 2: 14.0, 3: 12.0}
_BODY: Final = 11.0
_CELL: Final = 5.0


class _Line(NamedTuple):
    line: int
    width: float
    up: float
    down: float


class Pages:
    """A PDF that grows from top to bottom."""

    def __init__(self, mac: Mac) -> None:
        self._mac, self._letters = mac, Letters(mac)
        self._data = mac.cf("CFDataCreateMutable", Ref, Ref, c_long)(None, 0)
        to = mac.cg("CGDataConsumerCreateWithCFData", Ref, Ref)(self._data)
        box = Rect(Point(0, 0), Size(WIDE, HIGH))
        self._sheet: int = mac.cg("CGPDFContextCreate", Ref, Ref, ctypes.POINTER(Rect), Ref)(
            to, byref(box), None
        ) or over("broken")
        self._count, self._y = 0, 0.0
        self._turn_over()

    def _turn_over(self) -> None:
        if self._count:
            self._mac.cg("CGPDFContextEndPage", None, Ref)(self._sheet)
        if self._count >= MOST_PAGES:
            over("too-long")
        self._count += 1
        self._mac.cg("CGPDFContextBeginPage", None, Ref, Ref)(self._sheet, None)
        self._y = HIGH - EDGE

    def _fill(self, colour: tuple[float, float, float], x: float, y: float, wide: float, high: float) -> None:
        self._mac.cg("CGContextSetRGBFillColor", None, Ref, *[c_double] * 4)(self._sheet, *colour, 1.0)
        self._mac.cg("CGContextFillRect", None, Ref, Rect)(self._sheet, Rect(Point(x, y), Size(wide, high)))

    def _lines(self, runs: Sequence[dict[str, Any]], size: float, room: float, *, bold: bool = False) -> list[_Line]:
        """Words broken into lines that are no wider than `room`."""
        letters, ct = self._letters, self._letters.ct
        parts = [
            (
                run["text"].replace("\n", "\u2028"),
                Look(
                    size * 0.88 if run["fixed"] else size,
                    bold or run["bold"],
                    run["italic"],
                    run["fixed"],
                    _LINK if run["link"] else BLACK,
                ),
            )
            for run in runs
            if run["text"]
        ]
        if not parts:
            return []
        said = letters.said(parts)
        length: int = self._mac.cf("CFAttributedStringGetLength", c_long, Ref)(said)
        sets = ct("CTTypesetterCreateWithAttributedString", Ref, Ref)(said)
        breaks = ct("CTTypesetterSuggestLineBreak", c_long, Ref, c_long, c_double)
        makes = ct("CTTypesetterCreateLine", Ref, Ref, Range)
        found, at = list[_Line](), 0
        while at < length:
            many = max(1, breaks(sets, at, room))
            line = makes(sets, Range(at, many))
            up, down, lead = c_double(), c_double(), c_double()
            pointer = ctypes.POINTER(c_double)
            width = ct("CTLineGetTypographicBounds", c_double, Ref, pointer, pointer, pointer)(
                line, byref(up), byref(down), byref(lead)
            )
            width -= ct("CTLineGetTrailingWhitespaceWidth", c_double, Ref)(line)
            found.append(_Line(line, width, max(up.value, size * 0.95), max(down.value, size * 0.25)))
            at += many
        return found

    def _put(self, lines: Sequence[_Line], left: float, *, spread: float = 1.18, stays: float = 0.0) -> None:
        """Write lines below each other; `stays`: how much room must be left below them on the page."""
        for number, each in enumerate(lines):
            high = (each.up + each.down) * spread
            if self._y - high - (0 if number else stays) < EDGE:
                self._turn_over()
            self._letters.draw(self._sheet, each.line, left, self._y - each.up)
            self._y -= high

    def add(self, part: dict[str, Any]) -> None:
        """Write one part."""
        kind = part["kind"]
        if kind == "table":
            self._table(part)
        elif kind == "rule":
            self._y -= 6
            self._fill(_HAIR, EDGE, self._y, ROOM, 0.8)
            self._y -= 12
        elif kind == "heading":
            size = _SIZES[part["level"]]
            self._y -= 0 if self._y > HIGH - EDGE - 1 else size * 0.6
            self._put(self._lines(part["runs"], size, ROOM, bold=True), EDGE, stays=40)
            self._y -= size * 0.4
        elif kind == "item":
            left = EDGE + 18.0 * (part["level"] + 1)
            lines = self._lines(part["runs"], _BODY, WIDE - EDGE - left)
            mark = self._lines([_plain(part["mark"])], _BODY, 60) if part["mark"] else []
            if lines and self._y - (lines[0].up + lines[0].down) * 1.18 < EDGE:
                self._turn_over()
            if mark and lines:
                self._letters.draw(self._sheet, mark[0].line, left - 6 - max(mark[0].width, 8), self._y - lines[0].up)
            self._put(lines, left)
            self._y -= 3
        elif kind == "code":
            self._put(self._lines(part["runs"], _BODY, ROOM - 20), EDGE + 10)
            self._y -= 8
        elif kind == "quote":
            self._put(self._lines([run | {"italic": True} for run in part["runs"]], _BODY, ROOM - 30), EDGE + 20)
            self._y -= 8
        else:
            self._put(self._lines(part["runs"], _BODY, ROOM), EDGE)
            self._y -= 8

    def _table(self, part: dict[str, Any]) -> None:
        rows, size = part["rows"], _BODY - 1
        self._y -= 4
        many = max(map(len, rows))
        needs = [
            max(
                [
                    max((each.width for each in self._lines(row[at], size, 4000, bold=not number)), default=0)
                    for number, row in enumerate(rows)
                    if at < len(row)
                ]
                or [0]
            )
            + 2 * _CELL
            + 2
            for at in range(many)
        ]
        wide = self._shared(needs)
        for number, row in enumerate(rows):
            cells = [
                self._lines(row[at] if at < len(row) else [], size, wide[at] - 2 * _CELL, bold=not number)
                for at in range(many)
            ]
            high = max((sum(each.up + each.down for each in cell) * 1.12 for cell in cells), default=0) or size
            high += 2 * _CELL
            if self._y - high < EDGE:
                self._turn_over()
            if not number:
                self._fill((0.945, 0.945, 0.945), EDGE, self._y - high, sum(wide), high)
            left = EDGE
            for at, cell in enumerate(cells):
                y = self._y - _CELL
                for each in cell:
                    right = at < len(part["right"]) and part["right"][at]
                    x = left + wide[at] - _CELL - each.width if right else left + _CELL
                    self._letters.draw(self._sheet, each.line, x, y - each.up)
                    y -= (each.up + each.down) * 1.12
                left += wide[at]
            self._y -= high
            self._fill(_HAIR, EDGE, self._y, sum(wide), 0.6)
        self._y -= 14

    @staticmethod
    def _shared(needs: Sequence[float]) -> list[float]:
        """The room of a page shared among columns: a narrow one gets what it needs, wide ones what is left."""
        if sum(needs) <= ROOM:
            more = min(ROOM - sum(needs), 24.0 * len(needs)) / len(needs)
            return [each + more for each in needs]
        wide, left, open_ = [0.0] * len(needs), ROOM, sorted(range(len(needs)), key=lambda at: needs[at])
        while open_:
            at = open_.pop(0)
            wide[at] = min(needs[at], left / (len(open_) + 1))
            left -= wide[at]
        return wide

    def done(self) -> tuple[bytes, int]:
        """The PDF, and how many pages it has."""
        self._mac.cg("CGPDFContextEndPage", None, Ref)(self._sheet)
        self._mac.cg("CGPDFContextClose", None, Ref)(self._sheet)
        length = self._mac.cf("CFDataGetLength", c_long, Ref)(self._data)
        return ctypes.string_at(self._mac.cf("CFDataGetBytePtr", Ref, Ref)(self._data), length), self._count


def _plain(text: str) -> dict[str, Any]:
    return {"text": text, "bold": False, "italic": False, "fixed": False, "link": ""}


def pdf(parts: Sequence[dict[str, Any]]) -> tuple[bytes, int]:
    """The PDF with these parts, and its number of pages."""
    pages = Pages(Mac())
    for part in parts:
        pages.add(part)
    return pages.done()


def drawing(svg: str, wide: float, high: float, edge: int) -> str:
    """A drawing as a PNG with `edge` pixels on its longer side, in base64."""
    mac = Mac()
    objc = ctypes.CDLL("/usr/lib/libobjc.dylib")
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = objc.sel_registerName.restype = Ref
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = (c_char_p,)

    def told(to: int | None, what: str, *given: Any, gives: Any = Ref, types: tuple[Any, ...] = ()) -> Any:  # noqa: ANN401 - a method of macOS
        send = ctypes.cast(objc.objc_msgSend, CFUNCTYPE(gives, Ref, Ref, *types))
        return send(to, objc.sel_registerName(what.encode()), *given)

    scale = edge / max(wide, high)
    across, down = max(1, round(wide * scale)), max(1, round(high * scale))
    image = told(told(objc.objc_getClass(b"NSImage"), "alloc"), "initWithData:", mac.data(svg.encode()), types=(Ref,))
    if not image:
        over("broken")
    box = Rect(Point(0, 0), Size(across, down))
    told(image, "setSize:", box.size, gives=None, types=(Size,))
    drawn = told(
        image, "CGImageForProposedRect:context:hints:", ctypes.addressof(box), None, None, types=(Ref, Ref, Ref)
    )
    if not drawn:
        over("broken")
    sheet = mac.canvas(across, down)
    mac.cg("CGContextDrawImage", None, Ref, Rect, Ref)(sheet, Rect(Point(0, 0), Size(across, down)), drawn)
    return mac.written(sheet, "public.png", 1.0)


__all__ = ["drawing", "pdf"]
