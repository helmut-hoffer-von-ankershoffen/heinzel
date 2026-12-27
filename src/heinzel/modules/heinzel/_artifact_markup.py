"""The HTML of a page with real tags, also when a model sent it escaped (ADR 0238).

A small model writes `&lt;hz-chart …&gt;` for `<hz-chart …>` now and then. Its person would read code where a chart
should be. When nothing but such tags came, hz makes them real, once; what is still no page after that is refused. Code
that stands in a real element is shown on purpose and stays. What comes out is trusted no more than what came: it goes
through every check of a page, and into the same shut frame.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from html import unescape
from html.parser import HTMLParser
from typing import Final, override

_LESS: Final = r"&(?:amp;)*(?:lt|#0*60|#x0*3c);"
"""The sign that begins a tag as text, however often it was escaped."""
_KIT: Final = re.compile(rf"(?:{_LESS}|<)/?hz-[a-z]", re.IGNORECASE)
_BEGINS: Final = re.compile(rf"\s*{_LESS}(?:!--|!doctype\b|[a-z])", re.IGNORECASE)
_ENDS: Final = re.compile(r"&(?:amp;)*(?:gt|#0*62|#x0*3e);\s*\Z", re.IGNORECASE)
_SIGN: Final = re.compile(r"&(?:lt|gt|quot|apos|amp|#0*(?:34|38|39|60|62)|#x0*(?:22|26|27|3c|3e));", re.IGNORECASE)
"""What escaping writes for the five signs of HTML; any other name of a sign is the page's own."""
_VOID: Final = frozenset({"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})
_UNSEEN: Final = frozenset({"script", "style", "link", "meta"})


class _Tags(HTMLParser):
    """Which real elements a page has, and whether a part of hz stands beside them as text."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.any = self.seen = self.text = self.code = False
        self._open: list[str] = []
        self.feed(html)
        self.close()

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.any = True
        self.seen = self.seen or tag not in _UNSEEN
        self.code = self.code or (tag.startswith("hz-") and any("</hz-" in (value or "") for _, value in attrs))
        if tag not in _VOID:
            self._open.append(tag)

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag in self._open:
            while self._open.pop() != tag:
                pass

    @override
    def handle_data(self, data: str) -> None:
        self.text = self.text or (bool(data.strip()) and not _UNSEEN & {*self._open})
        self.code = self.code or (not self._open and "<hz-" in data.lower())


def _is_escaped(html: str) -> bool:
    return bool(_KIT.search(html) or (_BEGINS.match(html) and _ENDS.search(html)))


def real(html: str) -> str:
    """The HTML with its tags real: unescaped once if it has no element of its own, else as it is."""
    if not _SIGN.search(html) or not _is_escaped(html) or _Tags(html).any:
        return html
    return _SIGN.sub(lambda sign: unescape(sign[0].lower()), html)


def is_code(html: str) -> bool:
    """Whether a person would read code here that was meant as a page. `html`: as `real` gives it."""
    if "&" not in html and "<" not in html:
        return False
    tags = _Tags(html)
    return tags.code or (not tags.seen and _is_escaped(html))


def is_empty(html: str) -> bool:
    """Whether nobody would see anything of it: no element and no word, also when a script stands in it."""
    tags = _Tags(html)
    return not tags.seen and not tags.text


__all__ = ["is_code", "is_empty", "real"]
