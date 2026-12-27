"""Letters: a font of this Mac, and words set with it by CoreText, also emoji and other scripts (ADR 0236)."""

import ctypes
from collections.abc import Sequence
from ctypes import POINTER, byref, c_double, c_long
from ctypes import c_void_p as Ref  # noqa: N812
from typing import Any, Final, NamedTuple

from heinzel.modules.heinzel._thing_reader import Mac, over

type Colour = tuple[float, float, float]
BLACK: Final[Colour] = (0.0, 0.0, 0.0)
_BOLD, _ITALIC = 1 << 1, 1 << 0


class Range(ctypes.Structure):
    """A `CFRange`."""

    _fields_ = (("location", c_long), ("length", c_long))


class Look(NamedTuple):
    """How a run of letters looks."""

    size: float
    bold: bool = False
    italic: bool = False
    fixed: bool = False
    """Every letter as wide as the others, for code."""
    colour: Colour = BLACK


class Letters:
    """The part of CoreText that this needs."""

    def __init__(self, mac: Mac) -> None:
        self.mac = mac
        self._ct = ctypes.CDLL("/System/Library/Frameworks/CoreText.framework/CoreText")
        self._fonts = dict[tuple[float, bool, bool, bool], int]()

    def ct(self, name: str, gives: Any, *types: Any) -> Any:  # noqa: ANN401 - a C function
        """A function of CoreText."""
        function = getattr(self._ct, name)
        function.restype, function.argtypes = gives, types
        return function

    def constant(self, name: str) -> int | None:
        """One of CoreText's names."""
        return Ref.in_dll(self._ct, name).value

    def font(self, look: Look) -> int:
        """The font for it; letters it lacks CoreText takes from another one."""
        key = (look.size, look.bold, look.italic, look.fixed)
        if key not in self._fonts:
            name = self.mac.word("Menlo" if look.fixed else "Helvetica Neue")
            plain = self.ct("CTFontCreateWithName", Ref, Ref, c_double, Ref)(name, look.size, None)
            want = (_BOLD if look.bold else 0) | (_ITALIC if look.italic else 0)
            copy = self.ct(
                "CTFontCreateCopyWithSymbolicTraits", Ref, Ref, c_double, Ref, ctypes.c_uint32, ctypes.c_uint32
            )
            self._fonts[key] = (copy(plain, look.size, None, want, want) if want else plain) or plain or over("broken")
        return self._fonts[key]

    def colour(self, colour: Colour) -> int:
        """A colour as CoreText wants it."""
        space = self.mac.cg("CGColorSpaceCreateDeviceRGB", Ref)()
        made: int | None = self.mac.cg("CGColorCreate", Ref, Ref, POINTER(c_double))(
            space, (c_double * 4)(*colour, 1.0)
        )
        return made or over("broken")

    def said(self, parts: Sequence[tuple[str, Look]], more: Sequence[tuple[str, int]] = ()) -> int:
        """Words with their looks as one attributed string; `more`: what holds for all of it, by CoreText's names."""
        cf = self.mac.cf
        whole: int | None = cf("CFAttributedStringCreateMutable", Ref, Ref, c_long)(None, 0)
        put = cf("CFAttributedStringReplaceString", None, Ref, Range, Ref)
        sets = cf("CFAttributedStringSetAttribute", None, Ref, Range, Ref, Ref)
        length = cf("CFAttributedStringGetLength", c_long, Ref)
        for text, look in parts:
            at = length(whole)
            put(whole, Range(at, 0), self.mac.word(text))
            here = Range(at, length(whole) - at)
            sets(whole, here, self.constant("kCTFontAttributeName"), self.font(look))
            sets(whole, here, self.constant("kCTForegroundColorAttributeName"), self.colour(look.colour))
        for name, value in more:
            sets(whole, Range(0, length(whole)), self.constant(name), value)
        return whole or over("broken")

    def line(self, text: str, look: Look) -> tuple[int, float, float, float]:
        """One line of words, with its width, and how far it goes above and below where it stands."""
        line = self.ct("CTLineCreateWithAttributedString", Ref, Ref)(self.said([(text, look)]))
        up, down, lead = c_double(), c_double(), c_double()
        measure = self.ct("CTLineGetTypographicBounds", c_double, Ref, *[POINTER(c_double)] * 3)
        width: float = measure(line, byref(up), byref(down), byref(lead))
        return line, width, up.value, down.value

    def draw(self, sheet: int, line: int, x: float, y: float) -> None:
        """Draw a line with its foot at `x`, `y`, counted from below as macOS does."""
        self.mac.cg("CGContextSetTextPosition", None, Ref, c_double, c_double)(sheet, x, y)
        self.ct("CTLineDraw", None, Ref, Ref)(line, sheet)


__all__ = ["BLACK", "Colour", "Letters", "Look", "Range"]
