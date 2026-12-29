"""Finds the pictures of a web page, in a process of its own: `python -I -S -B _page_pictures.py < page` (ADR 0257).

A stranger wrote the page, so it is read where nothing of hz is, as its words are (`_page_text`, which stands beside
this file). First comes the picture the page names for itself, as it does for whoever shares it, then the large ones
with the words under them. Which address each has is a stranger's word, too: hz checks it anew before it asks there.

The input is a JSON object with the page's address and charset, and the page as it came, in base64. The output is a
JSON object with the title and the pictures.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import importlib.util
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, override
from urllib.parse import urljoin

MOST = 24
"""How many pictures of one page are told."""
_MOST_SEEN = 400
_WORDS = 300
_WIDE, _HIGH = 200, 120
"""A picture the page draws smaller than this is a sign or a button."""
_NAMED = frozenset({"og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src"})
_TITLES = frozenset({"og:title", "twitter:title"})
_NO_PHOTO = re.compile(
    r"logo|sprite|icon|avatar|pixel|badge|button|spacer|blank|placeholder|\.svg(?:$|\?)", re.IGNORECASE
)
_LATER = ("data-src", "data-lazy-src", "data-original", "src")
"""Where the address stands of a picture that a page loads only when somebody comes near it."""


def _number(text: str | None) -> int:
    found = re.match(r"\s*(\d{1,5})(?:px|\.\d+)?\s*$", text or "")
    return int(found[1]) if found else 0


def _largest(srcset: str) -> str:
    """The address of the largest picture in a `srcset`."""
    best, size = "", -1.0
    for each in re.split(r",\s+", srcset.strip()):
        address, _, much = each.strip().partition(" ")
        found = re.match(r"(\d+(?:\.\d+)?)[wx]", much.strip())
        if address and (now := float(found[1]) if found else 0.0) > size:
            best, size = address, now
    return best


class Pictures(HTMLParser):
    """Collects what a page shows."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title, self.base = "", ""
        self.named, self.shown = list[dict[str, Any]](), list[dict[str, Any]]()
        self._in = ""
        """`title` or `figcaption`, while its words come."""
        self._figure: int | None = None
        """How many pictures there were when the figure began that is open."""
        self._caption = ""

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "meta":
            self._meta((values.get("property") or values.get("name", "")).lower(), values.get("content", ""))
        elif tag == "link" and values.get("rel", "").lower() == "image_src":
            self.named.append({"address": values.get("href", ""), "words": ""})
        elif tag == "base" and not self.base:
            self.base = values.get("href", "")
        elif tag == "figure":
            self._figure, self._caption = len(self.shown), ""
        elif tag == "figcaption" or (tag == "title" and not self.title):  # a drawing in the page may have a title, too
            self._in = tag
        elif tag == "img" and len(self.shown) < _MOST_SEEN:
            self._image(values)

    def _meta(self, name: str, content: str) -> None:
        if name in _NAMED:
            self.named.append({"address": content, "words": ""})
        elif name == "og:image:alt" and self.named:
            self.named[-1]["words"] = content
        elif name in _TITLES and content:
            self.title = content

    def _image(self, values: dict[str, str]) -> None:
        width, height = _number(values.get("width")), _number(values.get("height"))
        address = _largest(values.get("data-srcset") or values.get("srcset", ""))
        address = address or next((values[name] for name in _LATER if values.get(name)), "")
        small = 0 < width < _WIDE or 0 < height < _HIGH
        if small or "hidden" in values or _NO_PHOTO.search(address):
            return
        self.shown.append({"address": address, "words": values.get("alt", ""), "size": width * height})

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == self._in:
            self._in = ""
        if tag == "figure" and self._figure is not None:
            for each in self.shown[self._figure :] if self._caption.strip() else ():
                each["words"] = self._caption
            self._figure = None

    @override
    def handle_data(self, data: str) -> None:
        if self._in == "title":
            self.title += data
            self._in = "" if len(self.title) >= _WORDS else self._in
        elif self._in == "figcaption" and len(self._caption) < _WORDS:
            self._caption += data


def pictures_of(page: str, address: str, plain: Any) -> dict[str, object]:  # noqa: ANN401 - a function of the file beside
    """The title and the pictures of a page, the one it names for itself first; `plain`: the one form of an address."""
    found = Pictures()
    found.feed(page)
    found.close()
    base = urljoin(address, found.base) if found.base else address
    told = dict[str, dict[str, str]]()
    # A size the page names says more than its place; pictures without one keep their order behind.
    for each in [*found.named, *sorted(found.shown, key=lambda each: -each["size"])]:
        said = each["address"].strip()
        if not said or said.startswith("data:"):
            continue
        try:
            there = plain(urljoin(base, said), 2_000)
        except ValueError:
            continue
        words = " ".join(each["words"].split())[:_WORDS]
        told.setdefault(there, {"address": there, "words": words})
        told[there]["words"] = told[there]["words"] or words
    return {"title": " ".join(found.title.split())[:_WORDS], "pictures": list(told.values())[:MOST]}


def main() -> None:
    """Read the page from the input, and write what it shows.

    Raises:
        SystemExit: If the file beside this one is not there.
    """
    beside = importlib.util.spec_from_file_location("page_text", Path(__file__).with_name("_page_text.py"))
    if beside is None or beside.loader is None:
        raise SystemExit(1)
    text = importlib.util.module_from_spec(beside)
    beside.loader.exec_module(text)
    given = json.load(sys.stdin)
    page = text.text_of(base64.b64decode(given["page"]), given["charset"])
    said = pictures_of(page, given["address"], text.plain_address)
    # The answer goes to hz's pipe, never a terminal: hz started this child with captured output.
    with open(1, "w", encoding="utf-8", errors="replace", closefd=False) as pipe:
        pipe.write(json.dumps(said))


if __name__ == "__main__":
    main()
