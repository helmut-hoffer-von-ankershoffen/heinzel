"""Static markup in an authorized alert. Rebuild only display elements, with no navigation or resource URLs."""

import base64
import re
from html import escape
from html.parser import HTMLParser
from typing import Final, override

MAX_HTML: Final = 64 * 1024
_MAX_ELEMENTS: Final = 600
_MAX_DEPTH: Final = 32
_MAX_IMAGE_DIMENSION: Final = 2048


def _names(words: str) -> frozenset[str]:
    return frozenset(words.split())


_HTML = _names(
    "html head body title section article header footer main aside div span p h1 h2 h3 h4 h5 h6 "
    "strong b i em s u small sup sub "
    "mark code pre blockquote br hr kbd ul ol li dl dt dd table thead tbody tfoot tr th td caption col "
    "colgroup figure figcaption img time abbr details summary meter progress style"
)
_SVG = _names("svg g rect circle ellipse line polyline polygon path text tspan title desc")
_VOID = frozenset({"br", "hr", "img", "col", "meta"})
# Both halves of a container come from this fixed vocabulary. Never echo a supplied closing tag.
_ELEMENTS = {tag: tag for tag in (_HTML | _SVG) - {"html", "head"}}
_ELEMENTS["body"] = "div"
_END = {tag: "</" + name + ">" for tag, name in _ELEMENTS.items() if tag not in _VOID}
_ATTRS = _names(
    "class id title lang dir alt role aria-label width height colspan rowspan scope value min max datetime "
    "viewbox d x y x1 y1 x2 y2 cx cy r rx ry dx dy points fill stroke stroke-width stroke-linecap "
    "stroke-linejoin stroke-dasharray fill-opacity stroke-opacity opacity text-anchor font-size font-weight "
    "preserveaspectratio"
)
_SPELLING = {"viewbox": "viewBox", "preserveaspectratio": "preserveAspectRatio"}
_DESCRIPTION = frozenset({"alt", "title", "aria-label"})
_CSS = _names(
    "display color background background-color border border-width border-style border-color border-radius "
    "border-bottom border-top border-left border-right border-collapse border-spacing text-align "
    "text-decoration font-family font-size font-weight font-style line-height letter-spacing padding "
    "padding-left padding-right padding-top padding-bottom margin margin-left margin-right margin-top "
    "margin-bottom gap row-gap column-gap width height min-width max-width min-height max-height flex "
    "flex-wrap flex-direction flex-grow flex-basis align-items justify-content grid-template-columns "
    "grid-template-rows grid-column grid-row vertical-align white-space overflow-wrap list-style-type opacity "
    "fill stroke stroke-width"
)
# Literal CSS values only. Functions, escapes, quotes, comments, at-rules and URLs have no spelling here.
_LITERAL = re.compile(r"[a-zA-Z0-9 _.,#%+\-]+")
_RULE = re.compile(r"([a-zA-Z0-9 .#_>,:\-]+)\{([^{}]*)\}\s*")
_ERROR = "Use static alert HTML with plain styles, inline SVG or embedded PNG/JPEG images."


def _declarations(css: str) -> str:
    fields: list[str] = []
    for declaration in css.split(";"):
        if declaration.strip():
            key, _, value = declaration.partition(":")
            if key.strip() not in _CSS or not _LITERAL.fullmatch(value.strip()):
                raise ValueError(_ERROR)
            fields.append(f"{key.strip()}:{value.strip()}")
    return ";".join(fields)


def _sheet(css: str) -> str:
    css = css.strip()
    rules: list[str] = []
    at = 0
    while at < len(css):
        match = _RULE.match(css, at)
        if not match:
            raise ValueError(_ERROR)
        rules.append(f"{match[1].strip()}{{{_declarations(match[2])}}}")
        at = match.end()
    return "".join(rules)


def _image(value: str) -> tuple[str, int]:
    from heinzel.modules.heinzel._thing_fence import plain_jpeg, plain_png  # noqa: PLC0415 - only for embedded images

    prefix, _, data = value.partition(",")
    formats = {"data:image/png;base64": plain_png, "data:image/jpeg;base64": plain_jpeg}
    if prefix not in formats:
        raise ValueError(_ERROR)
    plain, width, height = formats[prefix](base64.b64decode(data, validate=True))
    if not (0 < width <= _MAX_IMAGE_DIMENSION and 0 < height <= _MAX_IMAGE_DIMENSION):
        raise ValueError(_ERROR)
    return prefix + "," + base64.b64encode(plain).decode("ascii"), width * height


def _attribute(name: str, value: str) -> str:
    if name == "style":
        value = _declarations(value)
    elif name not in _ATTRS or (name not in _DESCRIPTION and not _LITERAL.fullmatch(value)):
        raise ValueError(_ERROR)
    return f' {_SPELLING.get(name, name)}="{escape(value, quote=True)}"'


class _Fragment(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.stack: list[str] = []
        self.count = 0
        self.pixels = 0

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.count += 1
        if self.count > _MAX_ELEMENTS or len(self.stack) >= _MAX_DEPTH:
            raise ValueError(_ERROR)
        if tag == "meta" and attrs == [("charset", "utf-8")]:
            return
        allowed = _SVG if "svg" in self.stack or tag == "svg" else _HTML
        if tag not in allowed:
            raise ValueError(_ERROR)
        fields = ""
        for name, value in attrs:
            if tag == "svg" and name == "xmlns" and value == "http://www.w3.org/2000/svg":
                continue
            if tag == "img" and name == "src":
                source, pixels = _image(value or "")
                self.pixels += pixels
                if self.pixels > _MAX_IMAGE_DIMENSION**2:
                    raise ValueError(_ERROR)
                fields += f' src="{source}"'
            else:
                fields += _attribute(name, value or "")
        if tag in _ELEMENTS:
            self.parts.append(f"<{_ELEMENTS[tag]}{fields}>")
        if tag not in _VOID:
            self.stack.append(tag)

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag not in _VOID:
            if not self.stack or self.stack.pop() != tag:
                raise ValueError(_ERROR)
            if tag in _END:
                self.parts.append(_END[tag])

    @override
    def handle_data(self, data: str) -> None:
        self.parts.append(_sheet(data) if self.stack[-1:] == ["style"] else escape(data, quote=False))


def alert_html(html: str) -> str:
    """Return bounded, canonical display markup, suitable for a separate, scriptless document.

    Raises:
        ValueError: If markup, style, a picture or its bounds are invalid.
    """
    if len(html.encode()) > MAX_HTML:
        raise ValueError(_ERROR)
    parser = _Fragment()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError, IndexError) as exc:
        raise ValueError(_ERROR) from exc
    result = "".join(parser.parts)
    if parser.stack or len(result.encode()) > MAX_HTML:
        raise ValueError(_ERROR)
    return result
