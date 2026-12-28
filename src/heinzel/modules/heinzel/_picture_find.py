"""Finds pictures in the web and brings them as hz's own drawings (ADR 0257).

A picture is asked for by the name of what it shows, or by a page. Names go to Wikipedia, whose public interface names
the picture of each article, all in one question, and then to Wikimedia Commons. Of a page it is the picture the page
names for itself, else its first large one. Everything goes out by the guarded way of `_page_fetch` alone: nothing
inside is reached, also not after a redirect, and nothing about the person goes along.

What comes back is a stranger's: hz tells its kind by the first bytes, never by its name, and draws it anew behind the
fence for files (`_thing_fence`), smaller, without any note in it. No SVG is opened, for that is a program.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
]

import base64
import html
import json
import re
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Final, cast
from urllib.parse import quote, unquote, urlencode, urlsplit

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel import _page_text
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._page_fetch import Brought, Room
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.spec._unseen import without_unseen

type Get = Callable[[str, Room], Brought]
"""Brings what stands at an address, by the guarded way out."""

EDGE: Final = 1_280
"""The longer side of the picture hz keeps, in pixels: large enough for a tap, and about 200 KB."""
SECONDS: Final = 25.0
"""After so long hz begins no new look; the answer goes on with what came."""
AT_ONCE: Final = 6
_CODES: Final = (
    "ar bg bn ca cs da de el en eo es et eu fa fi fr gl he hi hr hu hy id is it ja ka ko lt lv ms nl no pl pt ro ru sk "
    "sl sq sr sv sw ta th tr uk ur vi zh"
)
LANGUAGES: Final = frozenset(_CODES.split())
"""The Wikipedias a name may go to. A fixed list, for a free word here would go out as the name of a host."""
_PAGE: Final = Room(3 * 1024 * 1024, 12.0)
_PICTURE: Final = Room(
    15 * 1024 * 1024, 15.0, cut=False, accept="image/avif, image/webp, image/jpeg, image/png, image/gif;q=0.8"
)
_ANSWER: Final = Room(2 * 1024 * 1024, 12.0, cut=False, accept="application/json")
_WIDE, _HIGH = 160, 100
_TRIES: Final = 4
"""How many pictures of one page or one search hz tries until one opens."""
_READING: Final = 15.0
_STEPS: Final = (960, 500, 330)
"""The widths Wikimedia keeps ready below `EDGE`. For a narrower file it names the original, and the host of the
originals turns hz away after a few."""
_LESS_OFTEN: Final = "it asks hz to come less often"
"""What `_page_fetch` says of a 429."""
_PAUSES: Final = (1.0, 2.0, 4.0)
"""After how many seconds hz asks such a host again."""
_PHOTO: Final = 400
"""How wide a picture inside an article is at least, for one that is no sign."""
_WIKIPEDIA: Final = "wikipedia.org"
_COMMONS: Final = "commons.wikimedia.org"
_FILES: Final = re.compile(r"/wikipedia/(?:commons|[a-z]{2,3})/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/([^/]+)")
_TAG: Final = re.compile(r"<[^>]{0,2000}>")
_EVERYWHERE: Final = frozenset({"list", "the", "and", "liste", "der", "die", "das", "und"})
_NOTHING: Final = "there is no picture of it on Wikipedia or Wikimedia Commons"
_LATE: Final = "it took too long"
_AWAY: Final = "Wikipedia does not answer right now, so hz does not know whether there is one"
_NO_SEARCH: Final = "the search of Wikipedia and Wikimedia Commons does not work right now"
_NO_MORE: Final = "hz found no more"


@dataclass(frozen=True, slots=True)
class Wanted:
    """One thing to show."""

    of: str
    """What the picture is to show, in a few words."""
    at: str = ""
    """The page or the picture it is taken from; empty: hz looks for it by its name."""
    many: int = 1


@dataclass(frozen=True, slots=True)
class Candidate:
    """A picture somewhere in the web that may be the one."""

    address: str
    source: str
    """The page to name under it."""
    words: str = ""
    """What its site says it shows."""
    by: str = ""
    licence: str = ""


@dataclass(frozen=True, slots=True)
class Picture:
    """A picture hz has drawn anew."""

    wanted: Wanted
    jpeg: bytes = field(repr=False)
    width: int
    height: int
    said: Candidate


@dataclass(frozen=True, slots=True)
class Missing:
    """One that could not be had."""

    wanted: Wanted
    why: str
    """The end of a sentence, in hz's words."""
    lacks: int = 0
    """How many are missing, where others of it came; 0 when none came."""


class _NoAnswerError(Exception):
    """The public interface did not answer; the text says why, in hz's words."""


def kind_of(raw: bytes) -> fence.Opens | None:
    """What kind of picture it is, by its first bytes; None for what hz opens as none."""
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return "avif" if raw[4:12] in {b"ftypavif", b"ftypavis"} else None


def plain(text: object, most: int = 200) -> str:
    """A stranger's words on one line, without what an eye does not see and without marks of HTML."""
    said = html.unescape(_TAG.sub(" ", str(text))[:10_000])
    return " ".join(str(without_unseen(clean_text(said))).split())[:most]


class Finder:
    """Looks for the pictures of one call."""

    def __init__(
        self,
        get: Get,
        *,
        language: str = "en",
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], None] = time.sleep,
    ) -> None:
        """`get`: the guarded way out; `language`: which Wikipedia knows the names."""
        self._get, self._language, self._clock, self._wait = get, language, clock, wait
        self._until = clock() + SECONDS
        self._by_name = True
        self._articles_of = dict[Wanted, tuple[str, str]]()
        """The article that shows it, with the host it is on."""
        self._whys = dict[Wanted, str]()
        """Why hz could not look for it as it should."""
        self.searched = dict[Wanted, str]()
        """The words that went to a search for what has a page."""

    def find(self, wanted: Sequence[Wanted], *, by_name_too: bool = True) -> list[Picture | Missing]:
        """A picture or more for each, in their order.

        `by_name_too`: a page without one is looked for by its name. Without it nothing but the address goes out for
        what has a page: nobody has checked the words beside it.
        """
        self._by_name = by_name_too
        wikis = dict[Wanted, tuple[str, str]]()
        for each in wanted:
            if (article := _article(each, self._language)) is not None:
                wikis[each] = article
        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            known = dict[Wanted, list[Candidate]]()
            for language in dict.fromkeys(language for language, _ in wikis.values()):
                asked = {each: title for each, (its, title) in wikis.items() if its == language}
                known |= self._articles(language, asked)

            def one(each: Wanted) -> list[Picture | Missing]:
                return self._one(each, known.get(each, []), wiki=each in wikis)

            found = list(pool.map(one, wanted))
        return [each for some in found for each in some]

    def _one(self, wanted: Wanted, known: list[Candidate], *, wiki: bool) -> list[Picture | Missing]:
        if wiki:
            got, why = self._first(wanted, self._known_and_more(wanted, known))
            why = self._whys.get(wanted) or why or _NOTHING
        else:
            direct, candidates, why = self._page(wanted)
            if direct is not None:
                return [direct]
            got, failed = self._first(wanted, candidates)
            why = failed or why
            if not got and self._by_name and wanted.of:
                got, _ = self._first(wanted, self._named(wanted))
        if not got:
            return [Missing(wanted, why)]
        if (lacks := wanted.many - len(got)) > 0:
            return [*got, Missing(wanted, why if why and why != _NOTHING else _NO_MORE, lacks)]
        return [*got]

    def _known_and_more(self, wanted: Wanted, known: list[Candidate]) -> Iterator[Candidate]:
        """The picture of its article, then those of a search; without a search the others in its article.

        Yields:
            Each only when the one before it was not enough.
        """
        yield from known
        try:
            yield from self._commons(self._words(wanted), wanted.many + _TRIES)
        except _NoAnswerError as exc:
            self._whys[wanted] = str(exc)
            yield from self._in_article(wanted)

    def _words(self, wanted: Wanted) -> str:
        """What may go to a search for it; where only the address was let out, the title that stands there."""
        if not wanted.at:
            return wanted.of
        words = wanted.of if self._by_name else ""
        if not words and (article := _article(wanted, self._language)) is not None:
            file = article[1].removeprefix("File:")
            words = article[1] if file == article[1] else file.rpartition(".")[0]
        self.searched[wanted] = words
        return words

    def _first(self, wanted: Wanted, candidates: Iterable[Candidate]) -> tuple[list[Picture], str]:
        """As many of the `candidates` as are wanted, the first that open; and why the last one did not."""
        got, why, seen = list[Picture](), "", set[str]()
        for each in candidates:
            if each.address in seen:
                continue
            seen.add(each.address)
            if isinstance(opened := self._open(wanted, each), Picture):
                got.append(opened)
            else:
                why = opened
            if len(got) >= wanted.many or len(seen) >= wanted.many + _TRIES:
                break  # before the next one is looked for
        return got, why

    def _bring(self, address: str, room: Room) -> Brought:
        """What stands there; a host that wants hz to come less often is asked again after a short while."""
        for pause in (*_PAUSES, None):
            left = self._until - self._clock()
            if left <= 0:
                break
            brought = self._get(address, replace(room, seconds=min(room.seconds, max(left, 3.0))))
            if brought.why != _LESS_OFTEN or pause is None or self._until - self._clock() <= pause:
                return brought
            self._wait(pause)
        return Brought(address, _LATE)

    def _open(self, wanted: Wanted, candidate: Candidate) -> Picture | str:
        brought = self._bring(candidate.address, _PICTURE)
        return brought.why or _drawn(wanted, candidate, brought.body)

    # A page ---------------------------------------------------------------------------------------------------------

    def _page(self, wanted: Wanted) -> tuple[Picture | None, list[Candidate], str]:
        """What the address brings: a picture itself, or the pictures of a page; and why there is none."""
        brought = self._bring(wanted.at, _PAGE)
        if brought.why:
            return None, [], brought.why
        if kind_of(brought.body) is not None:
            itself = Candidate(brought.address, brought.address)
            if len(brought.body) >= _PAGE.most:
                return None, [itself], ""
            opened = _drawn(wanted, itself, brought.body)
            return (None, [], opened) if isinstance(opened, str) else (opened, [], "")
        found = _pictures_in(brought)
        return None, found, "" if found else "the page names no picture"

    # Wikipedia and Commons ------------------------------------------------------------------------------------------

    def _ask(self, host: str, **said: str | int) -> list[dict[str, Any]]:
        """The pages the public interface answers with.

        Raises:
            _NoAnswerError: If it does not answer.
        """
        return cast("list[dict[str, Any]]", self._query(host, **said).get("pages", []))

    def _query(self, host: str, **said: str | int) -> dict[str, Any]:
        """What the public interface answers.

        Raises:
            _NoAnswerError: If it does not, or only with an error of its own.
        """
        asked = {"action": "query", "format": "json", "formatversion": 2, "redirects": 1} | said
        brought = self._bring(f"https://{host}/w/api.php?{urlencode(asked, quote_via=quote)}", _ANSWER)
        if brought.why:
            raise _NoAnswerError(_LATE if brought.why == _LATE else _AWAY)
        try:
            answer = json.loads(brought.body)
        except (ValueError, RecursionError):
            raise _NoAnswerError(_AWAY) from None
        said_so = cast("dict[str, Any]", answer) if isinstance(answer, dict) else {"error": "no answer"}
        if said_so.get("error"):
            raise _NoAnswerError(_NO_SEARCH if "gsrsearch" in said else _AWAY)
        query = said_so.get("query")
        return cast("dict[str, Any]", query) if isinstance(query, dict) else {}

    def _articles(self, language: str, asked: dict[Wanted, str]) -> dict[Wanted, list[Candidate]]:
        """The picture of each article, by one question for all; an article that is not there is searched for."""
        host = f"{language}.{_WIKIPEDIA}"
        files = {each: title for each, title in asked.items() if title.startswith("File:")}
        articles = {each: title for each, title in asked.items() if each not in files}
        named = dict[Wanted, tuple[str, str]]()
        if articles:
            try:
                query = self._query(host, titles="|".join(dict.fromkeys(articles.values())), **_LOOKS)
            except _NoAnswerError as exc:
                query = {}
                self._whys |= dict.fromkeys(articles, str(exc))
            leads = {
                str(each.get("from")): str(each.get("to"))
                for step in ("normalized", "redirects")
                for each in cast("list[dict[str, Any]]", query.get(step, []))
            }
            pages = {str(each.get("title")): each for each in cast("list[dict[str, Any]]", query.get("pages", []))}
            for each, title in articles.items():
                there = title
                for _ in range(3):
                    there = leads.get(there, there)
                if (shown := _picture_of(pages.get(there, {}))) is not None:
                    named[each] = shown
            lost = [each for each in articles if each not in named and each not in self._whys]
            with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
                searched = pool.map(self._searched, [host] * len(lost), lost)
                named |= {each: its for each, its in zip(lost, searched, strict=True) if its is not None}
        titles = [f"File:{file}" for file, _ in named.values()] + list(files.values())
        self._articles_of |= {each: (host, article) for each, (_, article) in named.items()}
        try:
            about = self._files(host, titles)
        except _NoAnswerError as exc:
            about = dict[str, Candidate]()
            self._whys |= dict.fromkeys(asked, str(exc))
        found = dict[Wanted, list[Candidate]]()
        for each in asked:
            file, article = named.get(each, (files.get(each, "").removeprefix("File:"), ""))
            if (its := about.get(_same(file))) is not None:
                found[each] = [replace(its, words=f"{article}: {its.words}".strip(": ") if article else its.words)]
        return found

    def _searched(self, host: str, wanted: Wanted) -> tuple[str, str] | None:
        """The picture of the first article a search for the words finds, if its title has one of them.

        Else it is an article that only mentions it, such as a list, and shows something else.
        """
        if not (words := self._words(wanted)):
            return None
        try:
            pages = self._ask(host, generator="search", gsrsearch=words, gsrlimit=3, **_LOOKS)
        except _NoAnswerError as exc:
            self._whys[wanted] = str(exc)
            return None
        pages.sort(key=lambda each: each.get("index", 9))
        meant = _roots(words)
        found = (_picture_of(each) for each in pages if meant & _roots(str(each.get("title", ""))))
        return next((its for its in found if its is not None), None)

    def _named(self, wanted: Wanted) -> Iterator[Candidate]:
        """What there is by the name of something whose page has no picture.

        Yields:
            Each only when the one before it was not enough.
        """
        self.searched[wanted] = wanted.of
        by_name = replace(wanted, at="")
        yield from self._known_and_more(by_name, self._articles(self._language, {by_name: wanted.of}).get(by_name, []))

    def _in_article(self, wanted: Wanted) -> list[Candidate]:
        """The other photos in its article; no search is needed for them."""
        host, article = self._articles_of.get(wanted, ("", ""))
        if not article:
            return []
        with suppress(_NoAnswerError):
            pages = self._about(host, generator="images", titles=article, gimlimit=50)
            photos = [each for each in pages if _is_photo(each)]
            # Those named like the article first: a long one also shows its neighbours.
            photos.sort(key=lambda each: not _roots(article) & _roots(str(each.get("title", ""))))
            return [replace(its, words=f"{article}: {its.words}") for each in photos if (its := _file_of(each))]
        return []

    def _about(self, host: str, **said: str | int) -> list[dict[str, Any]]:
        """What the interface says of files, each with an address of a size that Wikimedia keeps ready.

        Raises:
            _NoAnswerError: If it does not answer.
        """
        pages = self._ask(host, **said, **_ABOUT)
        narrow = dict[int, list[str]]()
        for each in pages:
            if step := _narrower(each):
                narrow.setdefault(step, []).append(str(each.get("title", "")))
        smaller = dict[str, dict[str, Any]]()
        for step, titles in narrow.items():
            with suppress(_NoAnswerError):  # then the original is tried
                its = self._ask(host, titles="|".join(titles), **_ABOUT | {"iiurlwidth": step})
                smaller |= {str(each.get("title", "")): each for each in its if each.get("imageinfo")}
        return [each | {"imageinfo": smaller.get(str(each.get("title", "")), each).get("imageinfo")} for each in pages]

    def _files(self, host: str, titles: Sequence[str]) -> dict[str, Candidate]:
        if not titles:
            return {}
        pages = self._about(host, titles="|".join(dict.fromkeys(titles)))
        return {
            _same(str(each.get("title", "")).partition(":")[2]): its
            for each in pages
            if (its := _file_of(each)) is not None
        }

    def _commons(self, words: str, most: int) -> list[Candidate]:
        """What Wikimedia Commons has for these words.

        Raises:
            _NoAnswerError: If its search does not answer.
        """
        if not words:
            return []
        asked = f"{words} filetype:bitmap"
        pages = self._about(_COMMONS, generator="search", gsrsearch=asked, gsrnamespace=6, gsrlimit=most)
        pages.sort(key=lambda each: each.get("index", 99))
        return [its for each in pages if (its := _file_of(each)) is not None]


_LOOKS: Final[dict[str, str | int]] = {
    "prop": "pageimages|pageprops",
    "piprop": "name",
    "pilimit": 50,
    "ppprop": "disambiguation",
}
_ABOUT: Final[dict[str, str | int]] = {
    "prop": "imageinfo",
    "iiprop": "url|size|mime|extmetadata",
    "iiurlwidth": EDGE,
    "iiextmetadatafilter": "Artist|LicenseShortName|ImageDescription",
}


def _article(wanted: Wanted, language: str) -> tuple[str, str] | None:
    """The Wikipedia to ask and the title there, for a name, an article or a file; None for any other page."""
    if not wanted.at:
        return language, wanted.of
    parts = urlsplit(wanted.at)
    host = (parts.hostname or "").replace(".m.", ".")
    if (host in {_WIKIPEDIA, _COMMONS} or host.endswith(f".{_WIKIPEDIA}")) and parts.path.startswith("/wiki/"):
        title = unquote(parts.path.removeprefix("/wiki/")).replace("_", " ")
        own = host.partition(".")[0]
        return ("en" if host == _COMMONS or own in {"www", "wikipedia"} else own), title
    if host.endswith(".wikimedia.org") and (file := _FILES.search(parts.path)) is not None:
        return "en", f"File:{unquote(file[1]).replace('_', ' ')}"
    return None


def _roots(words: str) -> set[str]:
    """The words of three letters and more, without accents; what every list begins with is none of them."""
    bare = "".join(each for each in unicodedata.normalize("NFKD", words.casefold()) if not unicodedata.combining(each))
    return {each for each in re.findall(r"[^\W_]{3,}", bare) if each not in _EVERYWHERE}


def _same(file: str) -> str:
    return file.replace("_", " ").strip()


def _picture_of(page: dict[str, Any]) -> tuple[str, str] | None:
    """The file an article shows first, and the title of the article; none for a list of articles of one name."""
    if page.get("missing") or not page.get("pageimage") or "disambiguation" in page.get("pageprops", {}):
        return None
    return str(page["pageimage"]), plain(page.get("title", ""))


def _info(page: dict[str, Any]) -> dict[str, Any]:
    info = next(iter(page.get("imageinfo") or []), None)
    return cast("dict[str, Any]", info) if isinstance(info, dict) else {}


def _is_photo(page: dict[str, Any]) -> bool:
    """Whether it is no sign, no map and no plan, as far as its kind tells."""
    info = _info(page)
    return info.get("mime") == "image/jpeg" and int(info.get("width") or 0) >= _PHOTO


def _narrower(page: dict[str, Any]) -> int:
    """The size to ask for where the interface names the original, for that is no wider than `EDGE`; else 0."""
    info = _info(page)
    small, original = (str(info.get(each) or "").partition("?")[0] for each in ("thumburl", "url"))
    wide = int(info.get("width") or 0)
    return next((step for step in _STEPS if step < wide), 0) if small and small == original else 0


def _file_of(page: dict[str, Any]) -> Candidate | None:
    """What the interface says of one file; a drawing it can show as points counts, too."""
    info = _info(page)
    if not str(info.get("mime", "")).startswith("image/"):
        return None
    address = str(info.get("thumburl") or info.get("url") or "").partition("?")[0]
    source = str(info.get("descriptionurl") or "")
    hosts = [urlsplit(each).hostname or "" for each in (address, source)]
    if not all(each.endswith((".wikimedia.org", f".{_WIKIPEDIA}")) for each in hosts):
        return None
    more = {name: plain(each.get("value", "")) for name, each in dict(info.get("extmetadata") or {}).items()}
    words = more.get("ImageDescription") or _same(str(page.get("title", "")).partition(":")[2]).rpartition(".")[0]
    return Candidate(
        address, source, plain(words), plain(more.get("Artist", ""), 80), plain(more.get("LicenseShortName", ""), 40)
    )


def _pictures_in(brought: Brought) -> list[Candidate]:
    """The pictures of a page, read in a process of its own."""
    given = {
        "address": brought.address,
        "charset": brought.charset,
        "page": base64.b64encode(brought.body).decode("ascii"),
    }
    done = run_bounded_process(
        [sys.executable, "-I", "-S", "-B", str(Path(_page_text.__file__).with_name("_page_pictures.py"))],
        input=json.dumps(given),
        cwd=Path("/"),
        env={"PYTHONIOENCODING": "utf-8", "LANG": "C.UTF-8"},
        timeout=_READING,
    )
    if done.returncode != 0 or done.truncated:
        return []
    said = cast("dict[str, Any]", json.loads(done.stdout))
    title = plain(said["title"])
    return [
        Candidate(str(each["address"]), brought.address, plain(each["words"]) or title) for each in said["pictures"]
    ]


def _drawn(wanted: Wanted, candidate: Candidate, raw: bytes) -> Picture | str:
    """The picture as hz draws it, or why it can't."""
    if (kind := kind_of(raw)) is None:
        return "it is no picture hz opens"
    try:
        drawn = fence.picture(raw, kind, EDGE)
    except HeinzelError as exc:
        return str(exc)
    if drawn.width < _WIDE or drawn.height < _HIGH:
        return "it is too small to show"
    return Picture(wanted, drawn.jpeg, drawn.width, drawn.height, candidate)


__all__ = ["EDGE", "LANGUAGES", "Candidate", "Finder", "Get", "Missing", "Picture", "Wanted", "kind_of", "plain"]
