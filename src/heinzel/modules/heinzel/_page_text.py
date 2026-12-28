"""Takes the words out of a web page, in a process of its own: `python -I -S _page_text.py < page` (ADR 0204).

A stranger wrote the page. So it is read where nothing of hz is: only Python's own library, no name of a file, no
network, a few seconds of time. What nobody sees on the page is left out, for it is written for machines: scripts,
styles, templates and what an element hides itself. The links of the page's own site get a number each; an address is
never told, so nobody can write one that carries a word away. Every address has one form (`plain_address`), so that
no sentence of a page passes for one.

The input is a JSON object with the page's address, media type and charset, and the page as it came, in base64. The
output is a JSON object with the title, the text, the links, and a print of all the words, also of those behind the
end of the text: by that hz knows whether anything is different.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import codecs
import hashlib
import json
import re
import sys
from encodings.idna import nameprep
from html.parser import HTMLParser
from typing import override
from urllib.parse import quote, urljoin, urlsplit

MOST_TEXT = 20_000
MOST_LINKS = 60
_WORD_ROOM = 200
_SILENT = frozenset(
    {"script", "style", "template", "svg", "math", "iframe", "object", "select", "canvas", "audio", "video"}
)
_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
)
_INLINE = frozenset(
    {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "font", "i", "ins", "kbd", "label",
     "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr", "img", "input"}
)  # fmt: skip
_CELLS = frozenset({"td", "th"})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_HIDES = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0(?![.\d])", re.IGNORECASE
)
_BLOCKS = frozenset(
    {"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset", "figure", "footer", "form",
     "header", "hr", "main", "menu", "nav", "ol", "p", "pre", "section", "table", "ul", *_HEADINGS}
)  # fmt: skip
_ROWS = frozenset({"td", "th", "tr"})
_ENDS: dict[str, frozenset[str]] = {
    **dict.fromkeys(_BLOCKS, frozenset({"p"})),
    "li": frozenset({"li", "p"}),
    "dt": frozenset({"dt", "dd", "p"}),
    "dd": frozenset({"dt", "dd", "p"}),
    "td": frozenset({"td", "th", "p"}),
    "th": frozenset({"td", "th", "p"}),
    "tr": _ROWS | {"p"},
    **dict.fromkeys(("thead", "tbody", "tfoot"), _ROWS | {"p", "thead", "tbody", "tfoot"}),
}
"""Which open elements an element ends by its beginning: their own end tag may be left out in HTML."""
_DEEP = 40
"""How far up hz looks for one of them."""
_SHOWN = re.compile(r"display\s*:\s*(?:block|flex|grid)", re.IGNORECASE)
_BLOCK = frozenset({"block", "d-block"})
"""What the two most used sets of styles call an element that begins on a line of its own."""
_LINK_MARK = re.compile(r" ?\[\d+\]")
_MARK = "\0"
"""Stands before a number hz gave, until the line is done; no page has it."""
_ITS_NUMBER = re.compile(rf"(?<!{_MARK})\[(\d+)\]")
"""A number the page itself wrote like one of hz: `Seats left [3]`."""
MOST_ADDRESS = 500
MOST_FETCHED = 2_000
"""How long an address may be that somebody asks for once; none of these is kept for a job."""
MOST_TOLD = 2_000
"""How many links of one page are told, over all its parts."""
_DATED = {
    "article:published_time": "published",
    "datepublished": "published",
    "date": "published",
    "dc.date": "published",
    "dcterms.date": "published",
    "dcterms.created": "published",
}
"""Where a page says from which day it is."""
_KEPT = "/%:@!$&'()*+,;=~-._?"
_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")
_SHARP = re.compile("([\u00df\u03c2])")
"""ß and the last sigma are letters of their own in a name (IDNA 2008); Python's codec still makes others of them."""


def _label(label: str) -> str:
    if not _SHARP.search(label := label.lower()):
        return label.encode("idna").decode("ascii")
    ready = "".join(part if _SHARP.fullmatch(part) else nameprep(part) for part in _SHARP.split(label))
    return f"xn--{ready.encode('punycode').decode('ascii')}"


def host_name(host: str) -> str:
    """A name in the letters of the internet: `straße.de` is `xn--strae-oqa.de`.

    Raises:
        ValueError: If it is none.
    """
    name = ".".join(map(_label, re.split("[.\u3002\uff0e\uff61]", host.rstrip(".")))).lower()
    if not _HOST.fullmatch(name):
        msg = "no name of a site"
        raise ValueError(msg)
    return name


def plain_address(address: str, most: int = MOST_ADDRESS) -> str:
    """The address of a web page in its one form: no blank and no sign outside the letters of the internet.

    Raises:
        ValueError: If it is none, holds a name to sign in with, or is longer than hz keeps one.
    """
    parts = urlsplit(address.strip())
    scheme, port = parts.scheme.lower(), parts.port
    if scheme not in {"http", "https"} or parts.username is not None or parts.password is not None:
        msg = "no address of a web page"
        raise ValueError(msg)
    host, known = host_name(parts.hostname or ""), {"http": 80, "https": 443}[scheme]
    path = quote(parts.path or "/", safe=_KEPT) + (f"?{quote(parts.query, safe=_KEPT)}" if parts.query else "")
    plain = f"{scheme}://{host}{f':{port}' if port not in {None, known} else ''}{path}"
    if len(plain) > most:
        msg = f"longer than {most} characters"
        raise ValueError(msg)
    return plain


def host_of(address: str) -> str:
    """The site of an address, with or without `www.`."""
    return (urlsplit(address).hostname or "").lower().removeprefix("www.")


class Words(HTMLParser):
    """The title, the lines and the links of a page."""

    def __init__(self, base: str, *, feed: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.base, self.site, self.feed_of_news = base, host_of(base), feed
        self.title = ""
        self.links: list[tuple[str, str]] = []
        self.lines: list[tuple[bool, str]] = []
        """Each line, and whether it belongs to the main part."""
        self._line = ""
        self._main = 0
        self._open: list[str] = []
        self._opened: dict[str, int] = {}
        """How many of each element are open, so that an end tag of none is seen at once."""
        self._hidden_at: int | None = None
        """Where in `_open` the element stands that hides itself and all in it."""
        self._in_title = False
        self._link: tuple[str, int] | None = None
        self._link_words = ""
        self._base_seen = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.feed_of_news:
            self._end_others(tag)
        values = {name.lower(): value or "" for name, value in attrs}
        if tag not in _VOID:
            self._open.append(tag)
            self._opened[tag] = self._opened.get(tag, 0) + 1
            if self._hidden_at is None and (tag in _SILENT or _hidden(values)):
                self._hidden_at = len(self._open) - 1
        if self._hidden_at is not None:
            return
        if tag == "title" and not self.feed_of_news:
            self._in_title = True
        elif tag == "base" and not self._base_seen and values.get("href"):
            self.base, self._base_seen = urljoin(self.base, values["href"]), True
        elif tag in {"main", "article"}:
            self._end_line()
            self._main += 1
        elif tag == "a" and values.get("href"):
            self._end_link()
            self._link, self._link_words = (values["href"].strip(), len(self.lines)), ""
        elif tag not in _INLINE and tag not in _CELLS:
            self._break(tag)

    def _break(self, tag: str) -> None:
        """What the beginning of an element that is no part of a sentence does to the line."""
        if self._goes_on(tag):
            self._blank()
        else:
            self._end_line()
            self._line = "# " if tag in _HEADINGS else "- " if tag in {"li", "item", "entry"} else ""

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.feed_of_news or tag in _VOID or tag in _SILENT:
            if self._hidden_at is None and self._goes_on(tag):
                self._blank()
            elif tag not in _SILENT and tag not in _INLINE:
                self._end_line()
            return
        self.handle_starttag(tag, attrs)  # a browser takes `<div/>` for `<div>`

    def handle_endtag(self, tag: str) -> None:
        hidden = self._hidden_at
        if self._opened.get(tag):
            at = next(at for at in range(len(self._open) - 1, -1, -1) if self._open[at] == tag)
            self._close_to(at)
            if at == hidden:
                return
        if self._hidden_at is not None:
            return
        if tag == "title":
            self._in_title = False
        elif tag == "a":
            self._end_link()
        elif tag in {"main", "article"}:
            self._end_line()
            self._main = max(0, self._main - 1)
        elif tag in _CELLS:
            self._line += " | "
        elif self._goes_on(tag):
            self._blank()
        elif tag not in _INLINE:
            self._end_line()

    def handle_data(self, data: str) -> None:
        if self._hidden_at is not None:
            return
        if self._in_title:
            self.title += data
        else:
            words = re.sub(r"\s+", " ", data)
            self._line += words
            self._link_words += words

    def unknown_decl(self, data: str) -> None:
        """The words of a news feed often stand in CDATA."""
        if self.feed_of_news and data.startswith("CDATA["):
            inner = Words(self.base)
            inner.feed(data.removeprefix("CDATA["))
            inner.close()
            self._line += " ".join(line for _, line in inner.done())

    def done(self) -> list[tuple[bool, str]]:
        """The lines, once the page is over."""
        self._end_link()
        self._end_line()
        return self.lines

    def _goes_on(self, tag: str) -> bool:  # noqa: ARG002 - `Linked` knows better
        """Whether the line goes on after `tag`, which else ends it; never here: a print is kept of these lines."""
        return False

    def _blank(self) -> None:
        self._line += " "
        self._link_words += " "

    def _end_others(self, tag: str) -> None:
        """End what `tag` ends by its beginning, as every browser does: `<li hidden>x<li>` hides only the first."""
        if not (ends := _ENDS.get(tag)):
            return
        for at in range(len(self._open) - 1, max(-1, len(self._open) - 1 - _DEEP), -1):
            if self._open[at] in ends:
                self._close_to(at)
            elif self._open[at] not in _INLINE:
                return

    def _close_to(self, at: int) -> None:
        for tag in self._open[at:]:
            self._opened[tag] -= 1
        del self._open[at:]
        if self._hidden_at is not None and self._hidden_at >= at:
            self._hidden_at = None

    @staticmethod
    def plain(line: str) -> str:
        """The line as it is told."""
        return _numbers(line)

    def _end_line(self) -> None:
        line = self.plain(" ".join(self._line.split()).removesuffix(" |"))
        self._link_words += " "
        if line.strip(" -#|"):
            self.lines.append((self._main > 0, line))
        self._line = ""

    def _end_link(self) -> None:
        if self._link is None:
            return
        (href, began), words = self._link, _numbers(" ".join(self._link_words.split()))
        self._link = None
        try:
            target, here = plain_address(urljoin(self.base, href)), plain_address(self.base)
        except ValueError:
            return
        safe = urlsplit(target).scheme in {"https", urlsplit(here).scheme}
        if not safe or host_of(target) != self.site or not words or target == here:
            return
        known = [address for _, address in self.links]
        if target not in known:
            if len(known) >= MOST_LINKS:
                return
            self.links.append((words[:_WORD_ROOM], target))
            known.append(target)
        mark = f"[{known.index(target) + 1}]"
        if self._line.strip(" -#") or len(self.lines) == began:
            self._line = f"{self._line.rstrip()}{_MARK}{mark} "
        else:  # the link went around whole lines, like the title of a piece of news
            self.lines[-1] = (self.lines[-1][0], f"{self.lines[-1][1]} {mark}")


class Linked(Words):
    """The same of a page somebody wants to go on from: every link with its whole address, also to other sites."""

    def __init__(self, base: str, *, feed: bool = False) -> None:
        super().__init__(base, feed=feed)
        self.dates: dict[str, str] = {}
        self.scripts = 0
        self._told: set[str] = set()
        self._card = False
        """Whether the open link holds nothing but whole elements so far: a card, each of them a line of its own."""

    @override
    def _goes_on(self, tag: str) -> bool:
        """A title over two lines is one title: in a heading nothing ends the line, in a link or a cell no `<br>`."""
        if tag in _HEADINGS or tag in _CELLS:
            return False
        if any(self._opened.get(each) for each in _HEADINGS):
            return tag not in _INLINE
        if tag != "br":
            return False
        near = self._open[: -_DEEP - 1 : -1]
        return next((each for each in near if each == "a" or each not in _INLINE), "") in {"a", *_CELLS}

    def _part(self, tag: str, values: dict[str, str]) -> None:
        """Keep an element apart that the page shows as a block, or as one line of a card."""
        if self._hidden_at is not None or tag not in _INLINE or tag in _VOID or tag == "a":
            return
        block = bool(_SHOWN.search(values.get("style", ""))) or bool(_BLOCK & set(values.get("class", "").split()))
        line = self._card and self._open[-1:] == ["a"] and bool(self._link_words.strip())
        if (block or line) and any(self._opened.get(each) for each in _HEADINGS):
            self._blank()
        elif block or line:
            self._end_line()

    @override
    def handle_data(self, data: str) -> None:
        if self._open[-1:] == ["a"] and data.strip():
            self._card = False
        super().handle_data(data)

    @staticmethod
    def plain(line: str) -> str:
        """The line as the page has it: hz gives no numbers here."""
        return line

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name.lower(): value or "" for name, value in attrs}
        if tag == "meta":
            named = (values.get("property") or values.get("name") or values.get("itemprop") or "").lower()
            if named in _DATED:
                self.dates.setdefault(_DATED[named], values.get("content", ""))
        elif tag == "time" and values.get("datetime"):
            self.dates.setdefault("time", values["datetime"])
        elif tag == "script":
            self.scripts += 1
        self._part(tag, values)
        super().handle_starttag(tag, attrs)
        if tag == "a":
            self._card = True
        if tag == "link" and self.feed_of_news and values.get("href"):  # an entry of an Atom feed
            self._line += f"{self._address(values['href'])} "

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.feed_of_news and tag == "link":
            self.handle_starttag(tag, attrs)
        else:
            super().handle_startendtag(tag, attrs)

    def _address(self, href: str) -> str:
        """The address of a link as it is told, once on a page; empty for one that leads nowhere else."""
        try:
            target = plain_address(urljoin(self.base, href), MOST_FETCHED)
            here = plain_address(self.base, MOST_FETCHED)
        except ValueError:
            return ""
        if target == here or target in self._told or len(self._told) >= MOST_TOLD:
            return ""
        self._told.add(target)
        self.links.append(("", target))
        return f" <{target}>"

    def _end_link(self) -> None:
        if self._link is None:
            return
        (href, began), words = self._link, self._link_words.strip()
        self._link = None
        if not words or not (told := self._address(href)):
            return
        if self._line.strip(" -#") or len(self.lines) == began:
            self._line = f"{self._line.rstrip()}{told}"
            if len(self.lines) > began and not any(self._opened.get(each) for each in _HEADINGS):
                self._end_line()  # the link was a card, and what comes behind it is none of it
        else:  # the link went around whole lines
            self.lines[-1] = (self.lines[-1][0], f"{self.lines[-1][1]}{told}")


def _day_of(found: Words, text: str) -> str:
    """The day the page itself names as the one it is from: `2026-12-24`, or nothing."""
    dates = getattr(found, "dates", {})
    written = re.search(r'"datePublished"\s*:\s*"([^"]{8,40})"', text)
    for said in (dates.get("published", ""), written[1] if written else "", dates.get("time", "")):
        if day := re.match(r"\s*(\d{4}-\d{2}-\d{2})(?!\d)", said):
            return day[1]
    return ""


def whole_of(page: bytes, address: str, media: str, charset: str) -> dict[str, object]:
    """Title, day, all the words and every link of one page or feed, for somebody who asked for this very address."""
    text = text_of(page, charset)
    found = Linked(address, feed=media.endswith("xml") and not media.endswith("xhtml+xml"))
    found.feed(text)
    found.close()
    lines = sorted(found.done(), key=lambda line: not line[0])  # the main part first, as above
    return {
        "title": " ".join(found.title.split())[:_WORD_ROOM],
        "day": _day_of(found, text),
        "text": "\n".join(line for _, line in lines),
        "links": [there for _, there in found.links],
        "scripts": found.scripts,
    }


def _hidden(values: dict[str, str]) -> bool:
    return (
        "hidden" in values
        or values.get("aria-hidden", "").lower() == "true"
        or bool(_HIDES.search(values.get("style", "")))
    )


def _numbers(line: str) -> str:
    """The line with the numbers of hz alone in square brackets: `Seats left (3)`, but `Next [2]`."""
    return _ITS_NUMBER.sub(r"(\1)", line).replace(_MARK, " ")


def bare(text: str) -> str:
    """The text without the numbers of its links, which are others when one link more stands on the page."""
    return _LINK_MARK.sub("", text)


def print_of(title: str, text: str) -> str:
    """A print of all the words of a page: another one means that something is different."""
    return hashlib.sha256(f"{title}\n{bare(text)}".encode(errors="replace")).hexdigest()


def text_of(page: bytes, charset: str) -> str:
    """The page as text: by the charset it came with, the one it names itself, or UTF-8."""
    for mark, name in ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if page.startswith(mark):
            charset = name
    if not charset:
        found = re.search(rb"""(?:charset|encoding)\s*=\s*["']?\s*([A-Za-z0-9_-]{2,40})""", page[:4096])
        charset = found[1].decode("ascii") if found else "utf-8"
    try:
        known = codecs.lookup(charset)
    except LookupError:
        known = codecs.lookup("utf-8")
    text = page.decode(known.name if known._is_text_encoding else "utf-8", errors="replace")  # noqa: SLF001 - `hex` and `zip` are none
    return text.removeprefix("\ufeff").replace(_MARK, "")


def words_of(page: bytes, address: str, media: str, charset: str) -> dict[str, object]:
    """Title, text and links of one page."""
    text = text_of(page, charset)
    if media.endswith("html") or not media:
        found = Words(address)
    elif media.endswith("xml"):
        found = Words(address, feed=True)
    else:  # plain text, JSON
        plain = "\n".join(filter(None, (_numbers(" ".join(line.split())) for line in text.splitlines())))
        return {"title": "", "text": plain[:MOST_TEXT], "links": [], "whole": print_of("", plain)}
    found.feed(text)
    found.close()
    # The main part first, for a long page is cut; but every line counts: "sold out" may stand beside a long review.
    lines = sorted(found.done(), key=lambda line: not line[0])
    title, all_words = " ".join(found.title.split()), "\n".join(line for _, line in lines)
    return {
        "title": title[:_WORD_ROOM],
        "text": all_words[:MOST_TEXT],
        "links": found.links,
        "whole": print_of(title, all_words),
    }


def main() -> None:
    """Read the page from the input, and write its words."""
    given = json.load(sys.stdin)
    read = whole_of if given.get("whole") else words_of
    said = read(base64.b64decode(given["page"]), given["address"], given["media"], given["charset"])
    # The answer goes to hz's pipe, never a terminal: hz started this child with captured output.
    with open(1, "w", encoding="utf-8", errors="replace", closefd=False) as pipe:
        pipe.write(json.dumps(said))


if __name__ == "__main__":
    main()
