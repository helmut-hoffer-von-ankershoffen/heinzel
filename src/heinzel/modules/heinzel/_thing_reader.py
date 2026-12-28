"""Opens one file from outside: the text of a PDF, one of its pages, or a picture, which it writes anew (ADR 0214).

It runs alone, as `python -I -S -B`, behind the fence of `_thing_fence`: no network, no folder of the person, nothing to
write to. So it imports nothing of hz and only what Python brings. What opens the file are macOS's own frameworks,
PDFKit and ImageIO, called by their C names. The file comes in on standard input as base64, the answer goes out as one
line of JSON; whoever reads that takes it for the word of a stranger, too.

A picture is always drawn: on white, upright, at the size asked for, as a new JPEG. So nothing of the file itself goes
on to a screen or an AI, and no note in it, such as where a photo was taken.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import ctypes
import json
import os
import resource
import sys
import threading
import time
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_bool, c_char_p, c_double, c_int, c_long, c_size_t, c_uint32
from ctypes import c_void_p as Ref  # noqa: N812
from typing import Any, Final, NoReturn

MOST_PAGES: Final = 500
MOST_TEXT: Final = 2_000_000
"""The most characters of one PDF; a novel has a quarter of that."""
MOST_PIXELS: Final = 100_000_000
MOST_MEMORY: Final = 1_500_000_000
"""What it may hold in memory, in bytes: a picture of `MOST_PIXELS` needs 400 million, and once more to be drawn."""
MOST_EDGE: Final = 3_000
"""The longer side of the picture hz keeps, in pixels: small print on a photographed page can still be read."""
QUALITY: Final = 0.75
UTF8: Final = 0x08000100
_LONG, _DOUBLE = 10, 13  # kCFNumberLongType, kCFNumberDoubleType
_CROP_BOX: Final = 1
_NO_ALPHA: Final = 5  # kCGImageAlphaNoneSkipLast
_FRAMEWORKS: Final = "/System/Library/Frameworks/"


class Point(Structure):
    _fields_ = (("x", c_double), ("y", c_double))


class Size(Structure):
    _fields_ = (("width", c_double), ("height", c_double))


class Rect(Structure):
    _fields_ = (("origin", Point), ("size", Size))


class Turn(Structure):
    """A `CGAffineTransform`."""

    _fields_ = tuple((name, c_double) for name in ("a", "b", "c", "d", "tx", "ty"))


def over(problem: str, **more: object) -> NoReturn:
    """End with one of hz's own words for what is wrong.

    Raises:
        SystemExit: Always.
    """
    # The answer goes to hz's pipe, never a terminal: hz started this child with captured output.
    with open(1, "w", encoding="utf-8", errors="replace", closefd=False) as pipe:
        pipe.write(json.dumps({"problem": problem, **more}))
    raise SystemExit(0)


def watch() -> None:
    """End this process when it takes too much memory: macOS holds no limit on it."""
    while resource.getrusage(resource.RUSAGE_SELF).ru_maxrss < MOST_MEMORY:
        time.sleep(0.02)
    os._exit(9)


class Mac:
    """The few functions of macOS that this needs."""

    def __init__(self) -> None:
        names = ("CoreFoundation", "CoreGraphics", "ImageIO")
        self._cf, self._cg, self._io = (ctypes.CDLL(f"{_FRAMEWORKS}{name}.framework/{name}") for name in names)
        self._keys, self._values = (
            ctypes.addressof(ctypes.c_char.in_dll(self._cf, f"kCFTypeDictionary{each}CallBacks"))
            for each in ("Key", "Value")
        )

    @staticmethod
    def _call(library: ctypes.CDLL, name: str, gives: Any, *types: Any) -> Any:  # noqa: ANN401 - a C function
        function = getattr(library, name)
        function.restype, function.argtypes = gives, types
        return function

    def cf(self, name: str, gives: Any, *types: Any) -> Any:  # noqa: ANN401 - a C function
        """A function of CoreFoundation."""
        return self._call(self._cf, name, gives, *types)

    def cg(self, name: str, gives: Any, *types: Any) -> Any:  # noqa: ANN401 - a C function
        """A function of CoreGraphics."""
        return self._call(self._cg, name, gives, *types)

    def io(self, name: str, gives: Any, *types: Any) -> Any:  # noqa: ANN401 - a C function
        """A function of ImageIO."""
        return self._call(self._io, name, gives, *types)

    def constant(self, name: str) -> int | None:
        """One of ImageIO's names, as it wants them in a dictionary."""
        return Ref.in_dll(self._io, name).value

    def data(self, raw: bytes) -> int:
        """`raw` as a `CFData`."""
        made: int | None = self.cf("CFDataCreate", Ref, Ref, c_char_p, c_long)(None, raw, len(raw))
        return made or over("broken")

    def word(self, text: str) -> int:
        """`text` as a `CFString`."""
        made: int | None = self.cf("CFStringCreateWithCString", Ref, Ref, c_char_p, c_uint32)(None, text.encode(), UTF8)
        return made or over("broken")

    def options(self, **said: bool | float) -> int:
        """A dictionary for ImageIO, by the names of its constants."""
        keys, values = list[int | None](), list[int | None]()
        number = self.cf("CFNumberCreate", Ref, Ref, c_int, Ref)
        for name, value in said.items():
            keys.append(self.constant(name))
            if isinstance(value, bool):
                values.append(Ref.in_dll(self._cf, "kCFBooleanTrue" if value else "kCFBooleanFalse").value)
            elif isinstance(value, int):
                values.append(number(None, _LONG, byref(c_long(value))))
            else:
                values.append(number(None, _DOUBLE, byref(c_double(value))))
        count, make = len(keys), self.cf("CFDictionaryCreate", Ref, Ref, POINTER(Ref), POINTER(Ref), c_long, Ref, Ref)
        made: int | None = make(None, (Ref * count)(*keys), (Ref * count)(*values), count, self._keys, self._values)
        return made or over("broken")

    def canvas(self, width: int, height: int) -> int:
        """A white sheet to draw on."""
        space = self.cg("CGColorSpaceCreateDeviceRGB", Ref)()
        sizes = (c_size_t, c_size_t, c_size_t, c_size_t)
        make = self.cg("CGBitmapContextCreate", Ref, Ref, *sizes, Ref, c_uint32)
        sheet: int | None = make(None, width, height, 8, 0, space, _NO_ALPHA)
        if not sheet:
            over("too-large")
        self.cg("CGContextSetRGBFillColor", None, Ref, c_double, c_double, c_double, c_double)(sheet, 1, 1, 1, 1)
        self.cg("CGContextFillRect", None, Ref, Rect)(sheet, Rect(Point(0, 0), Size(width, height)))
        self.cg("CGContextSetInterpolationQuality", None, Ref, c_int)(sheet, 3)
        return sheet

    def jpeg(self, sheet: int) -> str:
        """What is drawn on `sheet`, as a new JPEG in base64."""
        return self.written(sheet, "public.jpeg", QUALITY)

    def written(self, sheet: int, kind: str, quality: float) -> str:
        """What is drawn on `sheet`, as a new file in base64, `kind` by Apple's name for it."""
        picture = self.cg("CGBitmapContextCreateImage", Ref, Ref)(sheet)
        out = self.cf("CFDataCreateMutable", Ref, Ref, c_long)(None, 0)
        into = self.io("CGImageDestinationCreateWithData", Ref, Ref, Ref, c_size_t, Ref)(out, self.word(kind), 1, None)
        if not picture or not into:
            over("broken")
        self.io("CGImageDestinationAddImage", None, Ref, Ref, Ref)(
            into, picture, self.options(kCGImageDestinationLossyCompressionQuality=quality)
        )
        if not self.io("CGImageDestinationFinalize", c_bool, Ref)(into):
            over("broken")
        return base64.b64encode(self.bytes_of(out)).decode("ascii")

    def bytes_of(self, data: int) -> bytes:
        """What a `CFData` holds."""
        length: int = self.cf("CFDataGetLength", c_long, Ref)(data)
        return ctypes.string_at(self.cf("CFDataGetBytePtr", Ref, Ref)(data), length)


def fitted(width: float, height: float, edge: int) -> tuple[int, int]:
    """The size of a picture whose longer side is `edge` at most; it never grows."""
    scale = min(1.0, edge / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def drawn(mac: Mac, raw: bytes, kinds: list[str], edge: int) -> tuple[int, int, int, int, int]:
    """A picture on a white sheet, upright: the sheet, its width and height, and those of the file."""
    source = mac.io("CGImageSourceCreateWithData", Ref, Ref, Ref)(mac.data(raw), None)
    if not source or not mac.io("CGImageSourceGetCount", c_size_t, Ref)(source):
        over("broken")
    name = ctypes.create_string_buffer(200)
    kind = mac.io("CGImageSourceGetType", Ref, Ref)(source)
    if not kind or not mac.cf("CFStringGetCString", c_bool, Ref, c_char_p, c_long, c_uint32)(kind, name, 200, UTF8):
        over("broken")
    if name.value.decode() not in kinds:
        over("other-kind")
    facts = mac.io("CGImageSourceCopyPropertiesAtIndex", Ref, Ref, c_size_t, Ref)(source, 0, None)
    width, height = (_number(mac, facts, f"kCGImagePropertyPixel{side}") for side in ("Width", "Height"))
    if width < 1 or height < 1:
        over("broken")
    if width * height > MOST_PIXELS:
        over("too-large")
    made = mac.io("CGImageSourceCreateThumbnailAtIndex", Ref, Ref, c_size_t, Ref)(
        source,
        0,
        mac.options(
            kCGImageSourceCreateThumbnailFromImageAlways=True,
            kCGImageSourceCreateThumbnailWithTransform=True,
            kCGImageSourceThumbnailMaxPixelSize=min(edge, max(width, height)),
        ),
    )
    if not made:
        over("broken")
    across, down = (mac.cg(f"CGImageGet{side}", c_size_t, Ref)(made) for side in ("Width", "Height"))
    wide, high = fitted(across, down, edge)
    sheet = mac.canvas(wide, high)
    mac.cg("CGContextDrawImage", None, Ref, Rect, Ref)(sheet, Rect(Point(0, 0), Size(wide, high)), made)
    return sheet, wide, high, width, height


def _picture(mac: Mac, raw: bytes, kinds: list[str], edge: int) -> dict[str, object]:
    sheet, _, _, width, height = drawn(mac, raw, kinds, edge)
    return {"pages": 1, "width": width, "height": height, "jpeg": mac.jpeg(sheet)}


def _number(mac: Mac, facts: int | None, name: str) -> int:
    if not facts:
        return 0
    found = mac.cf("CFDictionaryGetValue", Ref, Ref, Ref)(facts, mac.constant(name))
    value = c_long()
    return (
        value.value if found and mac.cf("CFNumberGetValue", c_bool, Ref, c_int, Ref)(found, _LONG, byref(value)) else 0
    )


def _page(mac: Mac, raw: bytes, number: int, edge: int) -> dict[str, object]:
    paper = _paper(mac, raw)
    count: int = mac.cg("CGPDFDocumentGetNumberOfPages", c_size_t, Ref)(paper)
    page = mac.cg("CGPDFDocumentGetPage", Ref, Ref, c_size_t)(paper, number) if 0 < number <= count else None
    if not page:
        over("no-such-page")
    box = mac.cg("CGPDFPageGetBoxRect", Rect, Ref, c_int)(page, _CROP_BOX).size
    turned = mac.cg("CGPDFPageGetRotationAngle", c_int, Ref)(page) % 180 != 0
    across, down = (box.height, box.width) if turned else (box.width, box.height)
    if across <= 0 or down <= 0:
        over("broken")
    scale = edge / max(across, down)
    wide, high = max(1, round(across * scale)), max(1, round(down * scale))
    sheet = mac.canvas(wide, high)
    # Apple's own transform never makes a page larger, so it only turns the page; the scale is hz's.
    mac.cg("CGContextScaleCTM", None, Ref, c_double, c_double)(sheet, scale, scale)
    turn = mac.cg("CGPDFPageGetDrawingTransform", Turn, Ref, c_int, Rect, c_int, c_bool)(
        page,
        _CROP_BOX,
        Rect(Point(0, 0), Size(across, down)),
        0,
        c_bool(True),  # noqa: FBT003 - a C function
    )
    mac.cg("CGContextConcatCTM", None, Ref, Turn)(sheet, turn)
    mac.cg("CGContextDrawPDFPage", None, Ref, Ref)(sheet, page)
    return {"pages": count, "width": wide, "height": high, "jpeg": mac.jpeg(sheet)}


def _paper(mac: Mac, raw: bytes) -> int:
    source = mac.cg("CGDataProviderCreateWithCFData", Ref, Ref)(mac.data(raw))
    paper: int | None = mac.cg("CGPDFDocumentCreateWithProvider", Ref, Ref)(source)
    if not paper:
        over("broken")
    if not mac.cg("CGPDFDocumentIsUnlocked", c_bool, Ref)(paper):
        over("locked")
    return paper


def _text(mac: Mac, raw: bytes) -> dict[str, object]:
    count: int = mac.cg("CGPDFDocumentGetNumberOfPages", c_size_t, Ref)(_paper(mac, raw))
    objc = ctypes.CDLL("/usr/lib/libobjc.dylib")
    ctypes.CDLL(f"{_FRAMEWORKS}PDFKit.framework/PDFKit")
    objc.objc_getClass.restype = objc.sel_registerName.restype = Ref
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = (c_char_p,)

    def told(whom: int | None, what: str, *given: Any, gives: Any = Ref, types: tuple[Any, ...] = ()) -> Any:  # noqa: ANN401 - a message to an object
        send = ctypes.cast(objc.objc_msgSend, CFUNCTYPE(gives, Ref, Ref, *types))
        return send(whom, objc.sel_registerName(what.encode()), *given)

    kit = told(told(objc.objc_getClass(b"PDFDocument"), "alloc"), "initWithData:", mac.data(raw), types=(Ref,))
    if not kit:
        over("broken")
    pages, left = list[str](), MOST_TEXT
    for number in range(min(count, MOST_PAGES)):
        page = told(kit, "pageAtIndex:", number, types=(c_size_t,))
        words = told(page, "string") if page else None
        found: bytes | None = told(words, "UTF8String", gives=c_char_p) if words else None
        text = (found or b"").decode("utf-8", "replace")
        if len(text) > left:
            break
        left -= len(text)
        pages.append(text)
    return {"pages": count, "text": pages}


def main(arguments: list[str]) -> None:
    """Answer one question about the file on standard input."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    threading.Thread(target=watch, daemon=True).start()
    what, kinds, edge, number = arguments[0], arguments[1].split(","), min(int(arguments[2]), MOST_EDGE), arguments[3]
    raw, mac = base64.b64decode(sys.stdin.buffer.read()), Mac()
    if what == "picture":
        said = _picture(mac, raw, kinds, edge)
    elif what == "page":
        said = _page(mac, raw, int(number), edge)
    else:
        said = _text(mac, raw)
    # The answer goes to hz's pipe, never a terminal: hz started this child with captured output.
    with open(1, "w", encoding="utf-8", errors="replace", closefd=False) as pipe:
        pipe.write(json.dumps(said))


if __name__ == "__main__":
    main(sys.argv[1:])
