"""Charts and drawings as SVG, and web pages, that show without scripts and load nothing from the internet (ADR 0236).

A drawing or page of a Heinzel is taken apart and written anew with what is on a list; everything else falls away, and
the Heinzel is told what. A web page also gets a rule for the browser that forbids scripts and loading.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._make_words",
]

import math
import re
import sys
from collections.abc import Callable, Sequence
from html import escape
from html.parser import HTMLParser
from typing import Final, Literal, override
from xml.etree import ElementTree as ET

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._make_words import clean
from heinzel.spec._model import BaseModel

_SVG: Final = "http://www.w3.org/2000/svg"
_COLOURS: Final = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
"""In this order: neighbours are told apart also by people who see few colours."""
_INK, _SOFT, _HAIR = "#191919", "#666666", "#e4e4e4"
_RIGHT: Final = 1140.0
_FONT: Final = "Helvetica Neue, Helvetica, Arial, sans-serif"
MOST_DRAWING: Final = 1_000_000
_DEEPEST: Final = 200
_LEAST, _MOST = 1e-6, 1e15
"""The numbers a chart can show."""


# A chart --------------------------------------------------------------------------------------------------------------


class Series(BaseModel):
    """One row of numbers."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=80)
    values: list[float | None] = Field(min_length=1, max_length=200)


class Chart(BaseModel):
    """What a chart shows."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["bar", "line", "pie"] = "bar"
    title: str = Field(default="", max_length=120)
    unit: str = Field(default="", max_length=20)
    labels: list[str | float] = Field(min_length=1, max_length=200)
    series: list[Series] = Field(min_length=1, max_length=len(_COLOURS))


def _wide(text: str, size: float) -> float:
    """About how wide words are."""
    return sum(0.3 if letter in "iljt.,:;' |" else 0.68 if letter.isupper() else 0.57 for letter in text) * size


def _cut(text: str, size: float, room: float) -> str:
    if _wide(text, size) <= room:
        return text
    while text and _wide(text + "…", size) > room:
        text = text[:-1]
    return text.rstrip() + "…"


def _said(value: float) -> str:
    if 0 < abs(value) < 1:
        return f"{value:.3f}".rstrip("0") if abs(value) >= 0.01 else f"{value:.3g}"  # noqa: PLR2004 - 0.004 is not 0
    return f"{value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"


def _text(  # noqa: PLR0913, PLR0917 - words and how they look
    x: float, y: float, said: str, size: int = 22, colour: str = _INK, anchor: str = "start", more: str = ""
) -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{colour}" text-anchor="{anchor}"{more}>'
        f"{escape(said)}</text>"
    )


def chart_svg(chart: Chart) -> str:
    """The chart as a drawing of 1200 x 750.

    Raises:
        HeinzelError: If the numbers don't fit together.
    """
    labels = [clean(each if isinstance(each, str) else f"{each:.10g}") for each in chart.labels]
    for each in chart.series:
        if len(each.values) != len(labels):
            msg = f"The chart has {len(labels)} labels, but “{each.name}” has {len(each.values)} values"
            raise HeinzelError(msg)
    if any(value and not _LEAST <= abs(value) <= _MOST for each in chart.series for value in each.values):
        msg = "A value of a chart is 0 or between 0.000001 and 1,000,000,000,000,000: take another unit"
        raise HeinzelError(msg)
    top, out = 40.0, list[str]()
    if chart.title:
        out.append(_text(60, 62, _cut(clean(chart.title), 32, 1080), 32, more=' font-weight="600"'))
        top = 90
    if chart.kind == "pie":
        out += _pie(chart, labels, top)
    else:
        if chart.unit:
            out.append(_text(60, top + 14, clean(chart.unit), 20, _SOFT))
            top += 30
        if len(chart.series) > 1:
            x = 60.0
            for number, each in enumerate(chart.series):
                name = _cut(clean(each.name) or f"Row {number + 1}", 20, 260)
                if x + 40 + _wide(name, 20) > _RIGHT:
                    x, top = 60.0, top + 32
                out.append(
                    f'<rect x="{x:.1f}" y="{top + 2:.1f}" width="16" height="16" rx="4" fill="{_COLOURS[number]}"/>'
                )
                out.append(_text(x + 24, top + 17, name, 20, _SOFT))
                x += 56 + _wide(name, 20)
            top += 36
        out += _plot(chart, labels, top + 16)
    return (
        f'<svg xmlns="{_SVG}" viewBox="0 0 1200 750" width="1200" height="750" font-family="{_FONT}">'
        f'<rect width="1200" height="750" fill="#ffffff"/>{"".join(out)}</svg>'
    )


def _steps(low: float, high: float) -> list[float]:
    """Round numbers for the axis, with 0 among them."""
    low, high = min(0.0, low), max(0.0, high)
    if low == high:
        high = 1.0
    raw = (high - low) / 5
    size = 10 ** math.floor(math.log10(raw))
    step = next(size * each for each in (1, 2, 2.5, 5, 10) if size * each >= raw * 0.999)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [round(step * each, 10) for each in range(first, last + 1)]


def _plot(chart: Chart, labels: Sequence[str], top: float) -> list[str]:
    values = [value for each in chart.series for value in each.values if value is not None]
    if not values:
        msg = "A chart needs a number"
        raise HeinzelError(msg)
    marks = _steps(min(values), max(values))
    left = 60 + max(_wide(_said(each), 20) for each in marks) + 14
    right = _RIGHT
    slot = (right - left) / len(labels)
    leaning = any(_wide(label, 20) > slot - 8 for label in labels)
    bottom = 750 - (140.0 if leaning else 70.0)

    def y(value: float) -> float:
        return bottom - (value - marks[0]) / (marks[-1] - marks[0]) * (bottom - top)

    out = [
        f'<line x1="{left:.1f}" x2="{right}" y1="{y(each):.1f}" y2="{y(each):.1f}" '
        f'stroke="{_SOFT if not each else _HAIR}"'
        f' stroke-width="{1.5 if not each else 1}"/>' + _text(left - 12, y(each) + 7, _said(each), 20, _SOFT, "end")
        for each in marks
    ]
    every = max(1, math.ceil(len(labels) * 26 / (right - left))) if leaning else 1
    for at, label in enumerate(labels):
        if at % every:
            continue
        x = left + slot * (at + 0.5)
        if leaning:
            turned = f' transform="rotate(-40 {x:.1f} {bottom + 26:.1f})"'
            out.append(_text(x + 6, bottom + 26, _cut(label, 20, 165), 20, _SOFT, "end", turned))
        else:
            out.append(_text(x, bottom + 34, label, 20, _SOFT, "middle"))
    return out + (_bars if chart.kind == "bar" else _lines)(chart, left, slot, y)


def _bars(chart: Chart, left: float, slot: float, y: Callable[[float], float]) -> list[str]:
    many, out = len(chart.series), list[str]()
    wide = max(1.5, min(56.0, slot * 0.68 / many - 3))
    room = slot * 0.9 if many == 1 else wide + 2
    named = all(_wide(_said(value), 18) <= room for each in chart.series for value in each.values if value is not None)
    for number, each in enumerate(chart.series):
        for at, value in enumerate(each.values):
            if value is None:
                continue
            x = left + slot * (at + 0.5) + (number - many / 2) * (wide + 3) + 1.5
            tip, foot = y(value), y(0)
            round_ = min(5.0, wide / 2, abs(tip - foot))
            turn = 1 if value >= 0 else -1
            out.append(
                f'<path d="M{x:.1f} {foot:.1f}V{tip + turn * round_:.1f}Q{x:.1f} {tip:.1f} {x + round_:.1f} {tip:.1f}'
                f"H{x + wide - round_:.1f}Q{x + wide:.1f} {tip:.1f} {x + wide:.1f} {tip + turn * round_:.1f}"
                f'V{foot:.1f}Z" fill="{_COLOURS[number]}"/>'
            )
            if named:
                out.append(_text(x + wide / 2, tip - 9 if value >= 0 else tip + 24, _said(value), 18, _INK, "middle"))
    return out


def _lines(chart: Chart, left: float, slot: float, y: Callable[[float], float]) -> list[str]:
    out = list[str]()
    for number, each in enumerate(chart.series):
        way, dots, pen = "", list[str](), "M"
        for at, value in enumerate(each.values):
            if value is None:
                pen = "M"
                continue
            x = left + slot * (at + 0.5)
            way += f"{pen}{x:.1f} {y(value):.1f}"
            pen = "L"
            if len(each.values) <= 40:  # noqa: PLR2004 - more dots would hide the line
                dots.append(
                    f'<circle cx="{x:.1f}" cy="{y(value):.1f}" r="6" fill="{_COLOURS[number]}" stroke="#ffffff" '
                    'stroke-width="2"/>'
                )
            if len(chart.series) == 1 and len(each.values) <= 16:  # noqa: PLR2004 - as many as have room
                dots.append(_text(x, y(value) - 16, _said(value), 18, _INK, "middle"))
        out.append(
            f'<path d="{way}" fill="none" stroke="{_COLOURS[number]}" stroke-width="3.5" stroke-linejoin="round" '
            'stroke-linecap="round"/>'
        )
        out += dots
    return out


def _pie(chart: Chart, labels: Sequence[str], top: float) -> list[str]:
    values = [value or 0.0 for value in chart.series[0].values]
    if len(chart.series) > 1 or len(values) > len(_COLOURS) or min(values) < 0 or not sum(values):
        msg = f"A pie takes one row of 1 to {len(_COLOURS)} values above 0; take kind bar"
        raise HeinzelError(msg)
    middle, radius, whole, angle = (370.0, (top + 710) / 2), min(280.0, (710 - top) / 2), sum(values), -math.pi / 2
    out = list[str]()
    line = min(56.0, 520 / len(values))
    for number, (label, value) in enumerate(zip(labels, values, strict=True)):
        end = angle + 2 * math.pi * value / whole
        dots = [(middle[0] + radius * math.cos(each), middle[1] + radius * math.sin(each)) for each in (angle, end)]
        if value == whole:
            out.append(f'<circle cx="{middle[0]}" cy="{middle[1]:.1f}" r="{radius:.1f}" fill="{_COLOURS[number]}"/>')
        elif value:
            out.append(
                f'<path d="M{middle[0]} {middle[1]:.1f}L{dots[0][0]:.1f} {dots[0][1]:.1f}A{radius:.1f} {radius:.1f} 0 '
                f'{int(end - angle > math.pi)} 1 {dots[1][0]:.1f} {dots[1][1]:.1f}Z" fill="{_COLOURS[number]}" '
                'stroke="#ffffff" stroke-width="3" stroke-linejoin="round"/>'
            )
        y = middle[1] + (number - (len(values) - 1) / 2) * line
        unit = f" {clean(chart.unit)}" if chart.unit else ""
        out.append(f'<rect x="740" y="{y - 10:.1f}" width="20" height="20" rx="5" fill="{_COLOURS[number]}"/>')
        out.append(_text(774, y + 8, _cut(f"{label}: {_said(value)}{unit} ({value / whole:.0%})", 22, 390), 22))
        angle = end
    return out


# A drawing ------------------------------------------------------------------------------------------------------------

_DRAWS: Final = frozenset({
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan", "defs",
    "linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern", "marker", "title", "desc",
    "use", "symbol", "style",
})  # fmt: skip
_FETCHES: Final = r"(?<![\w-])(?:-webkit-)?(?:image-set|image|src|cross-fade)\s*\("
_REACHES: Final = re.compile(
    rf"(?i)url\((?!\s*(?:['\"]\s*)?#)|{_FETCHES}|@import|@namespace|//|https?:|expression\s*\(|javascript:|-moz-binding"
)
"""What makes a style fetch or run something. An address has no other use in a style, so it is enough by itself."""
_TAKEN_OUT: Final = re.compile(
    r"(?i)@(?:import|namespace)\s*(?:url\([^)]*\)|\"[^\"]*\"|'[^']*')?[^;]*;?|url\((?!\s*(?:['\"]\s*)?#)[^)]*\)?"
    rf"|{_FETCHES}[^;}}]*|(?:https?:|//)[^\s'\");}}]*|expression\s*\(|javascript:|-moz-binding"
)
_REMARK: Final = re.compile(r"(?s)/\*.*?(?:\*/|\Z)")
_BY_NUMBER: Final = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")
_WORDS: Final = frozenset({"title", "alt", "content", "cite", "aria-label", "aria-description"})
"""Attributes for people: no browser loads what stands in them."""
_LOADS: Final = "style that loads something"


def _letter(number: re.Match[str]) -> str:
    """A letter a style writes by number, such as a bullet; never one that could spell a word of the style itself."""
    code = int(number[1], 16)
    return chr(code) if 0xA0 <= code <= sys.maxunicode and not 0xD800 <= code <= 0xDFFF else " "  # noqa: PLR2004


def _harmless(style: str, gone: set[str]) -> str:
    """A style without what fetches or runs something; empty when that can't be taken out in one go.

    What could hide a word goes first, and leaves a gap: "<", which the page can't hold in a style; "&", which a browser
    reads as a letter inside a drawing; a backslash and a remark.
    """
    if "&" in _TAKEN_OUT.sub(" ", style):  # one in an address goes with it
        gone.add("& in a style")
    said = _BY_NUMBER.sub(_letter, _REMARK.sub(" ", style))
    said = said.replace("<", " ").replace("&", " ").replace("\\", " ")
    if _REACHES.search(said):
        gone.add(_LOADS)
    said = _TAKEN_OUT.sub(" ", said)
    return "" if _REACHES.search(said) else said.strip()


def _reaches_out(name: str, value: str) -> bool:
    """Whether an attribute fetches or runs something."""
    return name.startswith("on") or (name not in _WORDS and ("\\" in value or bool(_REACHES.search(value))))


def drawing_svg(said: str) -> tuple[str, list[str], tuple[float, float]]:
    """A drawing with only what draws, what fell away, and its width and height.

    Raises:
        HeinzelError: If it is no SVG.
    """
    said = clean(said).strip()
    if said.startswith("```"):
        said = said.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    if len(said) > MOST_DRAWING or re.search(r"<!(DOCTYPE|ENTITY)", said, re.IGNORECASE):
        msg = "The drawing is too large" if len(said) > MOST_DRAWING else "Write the SVG without a DOCTYPE"
        raise HeinzelError(msg)
    if (begins := re.search(r"<svg[^>]*", said)) and "xmlns=" not in begins[0]:
        said = said.replace("<svg", f'<svg xmlns="{_SVG}"', 1)
    try:
        root = ET.fromstring(said)  # noqa: S314 - no DOCTYPE, so no entities
    except ET.ParseError as exc:
        msg = f"This SVG can't be read: {exc}"
        raise HeinzelError(msg) from None
    if root.tag != f"{{{_SVG}}}svg":
        msg = "`content` is no SVG: it begins with <svg"
        raise HeinzelError(msg)
    gone = set[str]()
    _only_drawn(root, gone)
    size = _size(root)
    root.set("font-family", root.get("font-family") or _FONT)
    root.set("viewBox", root.get("viewBox") or f"0 0 {size[0]:g} {size[1]:g}")
    root.set("width", f"{size[0]:g}")
    root.set("height", f"{size[1]:g}")
    ET.register_namespace("", _SVG)
    return ET.tostring(root, encoding="unicode"), sorted(gone), size


def _only_drawn(root: ET.Element, gone: set[str]) -> None:
    open_ = [(root, 0)]
    while open_:
        each, deep = open_.pop()
        if deep > _DEEPEST:
            msg = f"The drawing is nested too deep: at most {_DEEPEST} parts in one another"
            raise HeinzelError(msg)
        for name, value in list(each.attrib.items()):
            short = name.rpartition("}")[2]
            link = short.casefold() == "href"
            if (link and not value.startswith("#")) or _reaches_out(short.casefold(), value):
                gone.add(short)
                del each.attrib[name]
            elif name.startswith("{") and not link:
                del each.attrib[name]
        kept = list[ET.Element]()
        for child in each:
            space, _, tag = str(child.tag).rpartition("}")
            if space != f"{{{_SVG}" or tag not in _DRAWS:
                gone.add(tag or "comment")
                continue
            if tag == "style":
                said = _harmless("".join(child.itertext()), gone)
                child[:] = []
                child.text = said
            kept.append(child)
            open_.append((child, deep + 1))
        each[:] = kept


def _size(root: ET.Element) -> tuple[float, float]:
    sides = [re.fullmatch(r"\s*(\d+(?:\.\d+)?)(?:px)?\s*", root.get(name, "")) for name in ("width", "height")]
    box = re.findall(r"-?\d+(?:\.\d+)?", root.get("viewBox", ""))
    if len(box) == 4 and float(box[2]) > 0 and float(box[3]) > 0:  # noqa: PLR2004 - x, y, width, height
        wide, high = float(box[2]), float(box[3])
    elif sides[0] and sides[1]:
        wide, high = float(sides[0][1]), float(sides[1][1])
    else:
        wide, high = 800.0, 600.0
    if min(wide, high) < 0.01 or max(wide, high) > 1e6 or max(wide / high, high / wide) > 20:  # noqa: PLR2004 - no drawing
        msg = "Give the drawing a `viewBox` such as 0 0 800 600"
        raise HeinzelError(msg)
    return wide, high


# A web page -----------------------------------------------------------------------------------------------------------

_SHOWS_OF_HTML: Final = frozenset({
    "title", "style", "meta", "main", "header", "footer", "nav", "section",
    "article", "aside", "div", "span", "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol",
    "li", "dl", "dt", "dd", "table", "caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "th",
    "td", "a", "b", "strong", "i", "em", "u", "s", "small", "sub", "sup", "mark", "abbr", "cite", "q",
    "blockquote", "pre", "code", "kbd", "samp", "var", "time", "figure", "figcaption", "img", "details",
    "summary", "address", "del", "ins", "wbr", "center",
})  # fmt: skip
_SHOWS: Final = _SHOWS_OF_HTML | frozenset(each.casefold() for each in _DRAWS)
_WITH_ALL: Final = frozenset(
    {"script", "iframe", "object", "noscript", "template", "video", "audio", "canvas", "applet"}
)
"""What falls away with everything in it."""
_ALONE: Final = frozenset({"meta", "br", "hr", "img", "col", "wbr", "link", "base", "input", "embed", "source", "area"})
_CASED: Final = {each.casefold(): each for each in _DRAWS} | {
    "viewbox": "viewBox",
    "preserveaspectratio": "preserveAspectRatio",
}
_GOES_TO: Final = re.compile(r"(?i)^(https?://|mailto:|tel:|#)")
_PICTURE: Final = re.compile(r"(?i)^data:image/(png|jpeg|gif|webp);base64,[a-z0-9+/=\s]+$")
_RULE: Final = (
    "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
    "img-src data:; form-action 'none'; base-uri 'none'\">"
)


class _Page(HTMLParser):
    """Takes a page apart. hz writes html, head and body itself: their tags in the page only say how it looks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.head, self.out, self.gone, self._deep = list[str](), list[str](), set[str](), 0
        self.around = {"html": "", "body": ""}
        self.title, self._drawings = "", 0
        self._open: Literal["", "style", "title"] = ""
        self._begins, self._said = "", list[str]()

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._written()
        if tag in _WITH_ALL:
            self.gone.add(tag)
            self._deep += 1
            return
        if self._deep or tag == "head":
            return
        if tag in self.around:
            only = [each for each in attrs if tag == "body" or each[0] in {"lang", "dir", "class"}]
            self.around[tag] = self.around[tag] or self._kept(tag, only)
            return
        if tag not in _SHOWS or (tag == "meta" and "http-equiv" in dict(attrs)):
            self.gone.add(tag if tag != "meta" else "meta http-equiv")
            return
        if tag == "meta":
            if dict(attrs).get("name") in {"viewport", "description"}:
                self.head.append(f"<meta{self._kept(tag, attrs)}>")
            return
        begins = f"<{_CASED.get(tag, tag)}{self._kept(tag, attrs)}>"
        if tag == "style" or (tag == "title" and not self._drawings):
            self._open, self._begins = "style" if tag == "style" else "title", begins
            return
        self._drawings += tag == "svg"
        self.out.append(begins)

    def _kept(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        return "".join(
            f' {_CASED.get(name, name)}="{escape(value or "")}"'
            for name, value in attrs
            if self._stays(tag, name, value or "")
        )

    def _stays(self, tag: str, name: str, value: str) -> bool:
        if name.startswith("xmlns"):
            return False
        good = bool(re.fullmatch(r"[a-z][a-z0-9-]*", name)) and not name.startswith("on")
        if name == "href":
            good = good and bool(_GOES_TO.match(value.strip()) if tag == "a" else value.strip().startswith("#"))
        elif name == "src":
            good = good and tag == "img" and bool(_PICTURE.match(value.strip()))
        elif name in {"srcset", "action", "formaction", "background", "poster", "ping", "data"}:
            good = False
        else:
            good = good and not _reaches_out(name, value)
        if not good:
            self.gone.add(name)
        return good

    def _written(self) -> None:
        """The style or the title that is open ends here: its words can come in pieces, and are looked at as one."""
        said, kind = "".join(self._said), self._open
        self._said, self._open = list[str](), ""
        if kind == "title":
            self.title = self.title or said.strip()
        elif kind == "style" and (style := _harmless(said, self.gone)):
            (self.out if self._drawings else self.head).append(f"{self._begins}{style}</style>")

    @override
    def handle_endtag(self, tag: str) -> None:
        self._written()
        if tag in _WITH_ALL:
            self._deep = max(0, self._deep - 1)
        elif not self._deep and tag in _SHOWS and tag not in _ALONE | {"style"} and (tag != "title" or self._drawings):
            self._drawings = max(0, self._drawings - (tag == "svg"))
            self.out.append(f"</{_CASED.get(tag, tag)}>")

    @override
    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    @override
    def handle_data(self, data: str) -> None:
        if self._deep:
            return
        if self._open:
            self._said.append(data)
        else:
            self.out.append(escape(data, quote=False))

    @override
    def close(self) -> None:
        super().close()
        self._written()


def web_page(said: str, title: str) -> tuple[str, list[str]]:
    """A whole web page in one file with only what shows, and what fell away.

    hz writes the frame itself, so that the rule for the browser always stands first in the head, where it counts.
    """
    said = clean(said).strip()
    if said.startswith("```"):
        said = said.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    page = _Page()
    page.feed(said)
    page.close()
    return (
        f'<!DOCTYPE html>\n<html{page.around["html"]}><head><meta charset="utf-8">{_RULE}'
        f"<title>{escape(page.title or title, quote=False)}</title>{''.join(page.head)}</head>"
        f"<body{page.around['body']}>{''.join(page.out).strip()}</body></html>\n"
    ), sorted(page.gone)


__all__ = ["Chart", "chart_svg", "drawing_svg", "web_page"]
