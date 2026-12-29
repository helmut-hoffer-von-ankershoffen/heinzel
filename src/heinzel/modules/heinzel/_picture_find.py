"""Finds pictures in the web and brings them as hz's own drawings (ADR 0257).

A picture is asked for by the name of what it shows, or by a page. Names go to Wikipedia, whose public interface names
the picture of each article, all in one question, and then to Wikimedia Commons. Where that is a flag, arms or a logo,
photos of the thing come first. Wikimedia counts how often hz asks, so one question is for as many things as it can be.
Of a page it is the picture the page names for itself, else its first large one. Everything goes out by the guarded way
of `_page_fetch` alone: nothing inside is reached, also not after a redirect, and nothing about the person goes along.

What comes back is a stranger's: hz tells its kind by the first bytes, never by its name, and draws it anew behind the
fence for files (`_thing_fence`), smaller, without any note in it. No SVG is opened, for that is a program.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._picture_signs",
]

import base64
import html
import json
import re
import sys
import time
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
from heinzel.modules.heinzel._picture_pause import ALL, UNSAID, Pauses
from heinzel.modules.heinzel._picture_signs import is_about, likely_first, looks_drawn, means_a_sign, roots
from heinzel.services.core._bounded_process import run_bounded_process
from heinzel.spec._unseen import without_unseen

type Get = Callable[[str, Room], Brought]
"""Brings what stands at an address, by the guarded way out."""

LONGER_SIDE: Final = 1_280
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
"""The widths Wikimedia keeps ready below `LONGER_SIDE`. For a narrower file it names the original, and the host of the
originals turns hz away after a few."""
_AGENT: Final = "Heinzel/1 (https://heinzel.team/)"
"""How hz names itself at Wikimedia, which lets a program that names its page ask far more often."""
_AT_ONCE_ASKED: Final = 50
"""How many files or articles one question to the interface may name."""
_ROUNDS: Final = 5
"""How many questions hz asks at most for what stands in the articles of one call; each brings 500 names."""
_LESS_OFTEN: Final = "it asks hz to come less often"
"""What `_page_fetch` says of a 429."""
_PHOTO: Final = 400
"""How wide a picture inside an article is at least, for one that is no sign."""
_WIKIPEDIA: Final = "wikipedia.org"
_COMMONS: Final = "commons.wikimedia.org"
_WIKIDATA: Final = "www.wikidata.org"
_INTERFACE: Final = "/w/api.php"
_ITEM: Final = re.compile(r"Q[1-9][0-9]{0,11}")
_ORIGINAL: Final = re.compile(r"https://upload\.wikimedia\.org/(wikipedia/[a-z-]+)/([0-9a-f]/[0-9a-f]{2}/)([^/]+)")
_SMALLER: Final = "https://thumb.wikimedia.org"
"""Where the smaller ones are, as the interface names them; the host of the originals refuses those hz asks for."""
_FILES: Final = re.compile(r"/wikipedia/(?:commons|[a-z]{2,3})/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/([^/]+)")
_TAG: Final = re.compile(r"<[^>]{0,2000}>")
_NOTHING: Final = "there is no picture of it on Wikipedia or Wikimedia Commons"
_LATE: Final = "it took too long"
_AWAY: Final = "Wikipedia does not answer right now, so hz does not know whether there is one"
_BUSY: Final = "Wikipedia asks hz to come back in a minute or so, so hz does not know whether there is one"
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
    drawing: bool = False
    """Whether it may be a flag, arms, a logo or a map, by its kind or its name."""
    file: str = ""
    """Its name at Wikimedia."""
    photo: bool = False
    """Whether it is one of Wikimedia's photos, and large enough for one."""
    guess: bool = False
    """Whether it stands for the thing only because the name of its file has the name in it."""


@dataclass(frozen=True, slots=True)
class _Lead:
    """What an article shows first."""

    file: str
    article: str
    item: str = ""
    """The number of the same thing on Wikidata."""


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
        pauses: Pauses = ALL,
    ) -> None:
        """`get`: the guarded way out; `language`: which Wikipedia knows the names; `pauses`: whom to leave alone."""
        self._get, self._language, self._clock, self._wait = get, language, clock, wait
        self._until = clock() + SECONDS
        self._by_name = True
        self._pauses = pauses
        self._rest = dict[Wanted, list[Candidate]]()
        """The other photos in its article, which may show something else: only for when the search does not work."""
        self._last = dict[Wanted, list[Candidate]]()
        """The flag, the arms or the logo its article shows first, for when there are not enough photos."""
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
        """What its article gives, then a search; without a search the other photos of the article, and a drawing last.

        Yields:
            Each only when the one before it was not enough.
        """
        yield from known
        try:
            yield from self._commons(self._words(wanted), wanted.many + _TRIES)
        except _NoAnswerError as exc:
            self._whys[wanted] = str(exc)
            yield from self._rest.get(wanted, [])
        yield from self._last.get(wanted, [])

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
        """What stands there. A host that wants hz to come less often has one pause for all, as long as it says.

        If that is longer than there is time, nobody asks it. Wikimedia counts the questions to all its interfaces
        together, so these have one pause, too.
        """
        parts = urlsplit(address)
        host = parts.hostname or ""
        if _is_wikimedia(host):
            room = replace(room, agent=_AGENT)
            host = _INTERFACE if parts.path == _INTERFACE else host
        again = iter(UNSAID)
        while (left := self._until - self._clock()) > 0:
            if (rest := self._pauses.left(host)) >= left:
                return Brought(address, _LESS_OFTEN, wait=rest)
            if rest > 0:
                self._wait(rest)
                continue  # another one may have been told to wait for longer since
            brought = self._get(address, replace(room, seconds=min(room.seconds, max(left, 3.0))))
            if not brought.wait and brought.why != _LESS_OFTEN:
                return brought
            pause = next(again, None)
            if brought.wait or pause is not None:
                self._pauses.rest(host, brought.wait or pause or 0.0)
            if pause is None:
                return brought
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
        """What the public interface answers to a question.

        Raises:
            _NoAnswerError: If it does not, or only with an error of its own.
        """
        query = self._answer(host, **said).get("query")
        return cast("dict[str, Any]", query) if isinstance(query, dict) else {}

    def _answer(self, host: str, **said: str | int) -> dict[str, Any]:
        """All that the public interface answers.

        Raises:
            _NoAnswerError: If it does not, or only with an error of its own.
        """
        asked = {"action": "query", "format": "json", "formatversion": 2, "redirects": 1} | said
        brought = self._bring(f"https://{host}{_INTERFACE}?{urlencode(asked, quote_via=quote)}", _ANSWER)
        if brought.why:
            raise _NoAnswerError({_LATE: _LATE, _LESS_OFTEN: _BUSY}.get(brought.why, _AWAY))
        try:
            answer = json.loads(brought.body)
        except (ValueError, RecursionError):
            raise _NoAnswerError(_AWAY) from None
        said_so = cast("dict[str, Any]", answer) if isinstance(answer, dict) else {"error": "no answer"}
        if said_so.get("error"):
            raise _NoAnswerError(_NO_SEARCH if "gsrsearch" in said else _AWAY)
        return said_so

    def _articles(self, language: str, asked: dict[Wanted, str]) -> dict[Wanted, list[Candidate]]:
        """What the articles give for each, the best first, by as few questions for all as there can be."""
        host = f"{language}.{_WIKIPEDIA}"
        files = {each: title.removeprefix("File:") for each, title in asked.items() if title.startswith("File:")}
        leads = self._leads(host, {each: title for each, title in asked.items() if each not in files})
        # Whoever asks for a flag gets the flag; else photos go first.
        signs = {
            each: lead
            for each, lead in leads.items()
            if looks_drawn(lead.file) and not means_a_sign(f"{each.of} {lead.article}")
        }
        items = self._of_items(signs)
        short = {
            each: lead.article
            for each, lead in leads.items()
            if each.many > 1 or (each in signs and looks_drawn(items.get(each, _NO_PHOTO)))
        }
        shown = [*files.values(), *(each.file for each in leads.values()), *items.values()]
        inside = self._inside(host, short, _AT_ONCE_ASKED - len(shown))
        about = self._about_all(host, asked, shown, [file for some in inside.values() for file in some])
        found = {each: [about[_same(file)]] for each, file in files.items() if _same(file) in about}
        for each, lead in leads.items():
            photos = [
                its for file in inside.get(each, []) if (its := about.get(file)) and its.photo and file != lead.file
            ]
            near = [its for its in photos if is_about(lead.article, f"{its.file} {its.words}")]
            self._rest[each] = [_in(lead, its) for its in photos if its not in near]
            own = [_in(lead, about[lead.file])] if lead.file in about else []
            if each in signs:
                item = [about[items[each]]] if items.get(each) in about else []
                near = [replace(its, guess=True) for its in near]  # what Wikidata names is none
                near = [its for its in item if not its.drawing] + near + [its for its in item if its.drawing]
                if near:
                    own, self._last[each] = [], own
            found[each] = [*own, *(_in(lead, its) for its in near)][: each.many + _TRIES - 1]
        return found

    def _leads(self, host: str, articles: dict[Wanted, str]) -> dict[Wanted, _Lead]:
        """What each article shows first, by one question for all; an article that is not there is searched for."""
        if not articles:
            return {}
        try:
            query = self._query(host, titles="|".join(dict.fromkeys(articles.values())), **_LOOKS)
        except _NoAnswerError as exc:
            self._whys |= dict.fromkeys(articles, str(exc))
            return {}
        led = {
            str(each.get("from")): str(each.get("to"))
            for step in ("normalized", "redirects")
            for each in cast("list[dict[str, Any]]", query.get(step, []))
        }
        pages = {str(each.get("title")): each for each in cast("list[dict[str, Any]]", query.get("pages", []))}
        found = dict[Wanted, _Lead]()
        for each, title in articles.items():
            there = title
            for _ in range(3):
                there = led.get(there, there)
            if (shown := _lead_of(pages.get(there, {}))) is not None:
                found[each] = shown
        lost = [each for each in articles if each not in found]
        with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
            searched = pool.map(self._searched, [host] * len(lost), lost)
            return found | {each: its for each, its in zip(lost, searched, strict=True) if its is not None}

    def _of_items(self, leads: dict[Wanted, _Lead]) -> dict[Wanted, str]:
        """The file Wikidata names for each thing, mostly a photo also where the article begins with a flag."""
        numbers = {each: lead.item for each, lead in leads.items() if lead.item}
        if not numbers:
            return {}
        with suppress(_NoAnswerError):  # then the photos in the article do
            pages = self._ask(_WIKIDATA, titles="|".join(dict.fromkeys(numbers.values())), **_LOOKS)
            named = {str(each.get("title")): _same(str(each["pageimage"])) for each in pages if each.get("pageimage")}
            return {each: named[number] for each, number in numbers.items() if number in named}
        return {}

    def _inside(self, host: str, articles: dict[Wanted, str], room: int) -> dict[Wanted, list[str]]:
        """The names of some photos in each article, the likely ones first; `room`: how many in all, if that does."""
        if not articles:
            return {}
        names = dict[str, list[str]]()
        asked: dict[str, str | int] = {"titles": "|".join(dict.fromkeys(articles.values())), **_INSIDE}
        most = {each: max(each.many + 2, room // len(articles)) for each in articles}
        with suppress(_NoAnswerError):  # then what came does
            for _ in range(_ROUNDS):
                answer = self._answer(host, **asked)
                query = cast("dict[str, Any]", answer.get("query") or {})
                for page in cast("list[dict[str, Any]]", query.get("pages", [])):
                    there = cast("list[dict[str, Any]]", page.get("images") or [])
                    its = [_same(str(each.get("title", "")).partition(":")[2]) for each in there]
                    names.setdefault(plain(page.get("title", "")), []).extend(its)
                more = cast("dict[str, Any]", answer.get("continue") or {}).get("imcontinue")
                if not more:
                    break
                asked["imcontinue"] = str(more)
        return {each: likely_first(title, names.get(title, []))[: most[each]] for each, title in articles.items()}

    def _about_all(
        self, host: str, asked: Iterable[Wanted], shown: Sequence[str], inside: Sequence[str]
    ) -> dict[str, Candidate]:
        """What the interface says of all these files, by their names; `shown`: those the answer needs first."""
        names = list(dict.fromkeys(_same(each) for each in (*shown, *inside)))
        found = dict[str, Candidate]()
        for start in range(0, len(names), _AT_ONCE_ASKED):
            some = names[start : start + _AT_ONCE_ASKED]
            try:
                pages = self._ask(host, titles="|".join(f"File:{each}" for each in some), **_ABOUT)
            except _NoAnswerError as exc:
                if not start:
                    self._whys |= dict.fromkeys(asked, str(exc))
                break
            found |= {its.file: its for each in pages if (its := _file_of(each)) is not None}
        return found

    def _searched(self, host: str, wanted: Wanted) -> _Lead | None:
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
        meant = roots(words)
        found = (_lead_of(each) for each in pages if meant & roots(str(each.get("title", ""))))
        return next((its for its in found if its is not None), None)

    def _named(self, wanted: Wanted) -> Iterator[Candidate]:
        """What there is by the name of something whose page has no picture.

        Yields:
            Each only when the one before it was not enough.
        """
        self.searched[wanted] = wanted.of
        by_name = replace(wanted, at="")
        yield from self._known_and_more(by_name, self._articles(self._language, {by_name: wanted.of}).get(by_name, []))

    def _commons(self, words: str, most: int) -> list[Candidate]:
        """What Wikimedia Commons has for these words.

        Raises:
            _NoAnswerError: If its search does not answer.
        """
        if not words:
            return []
        asked = f"{words} filetype:bitmap"
        pages = self._ask(_COMMONS, generator="search", gsrsearch=asked, gsrnamespace=6, gsrlimit=most, **_ABOUT)
        pages.sort(key=lambda each: each.get("index", 99))
        found = [its for each in pages if (its := _file_of(each)) is not None]
        return found if means_a_sign(words) else sorted(found, key=lambda each: each.drawing)


_LOOKS: Final[dict[str, str | int]] = {
    "prop": "pageimages|pageprops",
    "piprop": "name",
    "pilimit": 50,
    "ppprop": "disambiguation|wikibase_item",
}
_INSIDE: Final[dict[str, str | int]] = {"prop": "images", "imlimit": 500}
_NO_PHOTO: Final = "none.svg"
_SAME_KIND: Final = frozenset({"image/jpeg", "image/png"})
"""Of these a smaller one has the name of the original with its width before it."""
_ABOUT: Final[dict[str, str | int]] = {
    "prop": "imageinfo",
    "iiprop": "url|size|mime|extmetadata",
    "iiurlwidth": LONGER_SIDE,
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


def asked_at(wanted: Wanted, language: str) -> str:
    """The language of the Wikipedia that gets the words for it."""
    article = _article(wanted, language)
    return article[0] if article is not None else language


def _is_wikimedia(host: str) -> bool:
    return host == _WIKIDATA or host.endswith((".wikimedia.org", f".{_WIKIPEDIA}"))


def _same(file: str) -> str:
    return file.replace("_", " ").strip()


def _lead_of(page: dict[str, Any]) -> _Lead | None:
    """The file an article shows first, with the article; none for a list of articles of one name."""
    more = cast("dict[str, Any]", page.get("pageprops") or {})
    if page.get("missing") or not page.get("pageimage") or "disambiguation" in more:
        return None
    item = str(more.get("wikibase_item", ""))
    title = plain(page.get("title", ""))
    return _Lead(_same(str(page["pageimage"])), title, item if _ITEM.fullmatch(item) else "")


def _in(lead: _Lead, its: Candidate) -> Candidate:
    """The file with the article it is for, in what the model hears of it."""
    return replace(its, words=f"{lead.article}: {its.words}")


def _info(page: dict[str, Any]) -> dict[str, Any]:
    info = next(iter(page.get("imageinfo") or []), None)
    return cast("dict[str, Any]", info) if isinstance(info, dict) else {}


def _kept_size(info: dict[str, Any]) -> str:
    """The address of a size Wikimedia keeps ready, also where the interface names the original of a narrow file."""
    small, original = (str(info.get(each) or "").partition("?")[0] for each in ("thumburl", "url"))
    wide = int(info.get("width") or 0)
    step = next((step for step in _STEPS if step < wide), 0)
    if (small and small != original) or not step or info.get("mime") not in _SAME_KIND:
        return small or original
    if (parts := _ORIGINAL.fullmatch(original)) is None:
        return small or original
    return f"{_SMALLER}/{parts[1]}/thumb/{parts[2]}{parts[3]}/{step}px-{parts[3]}"


def _file_of(page: dict[str, Any]) -> Candidate | None:
    """What the interface says of one file; a drawing it can show as points counts, too."""
    info = _info(page)
    if not str(info.get("mime", "")).startswith("image/"):
        return None
    address = _kept_size(info)
    source = str(info.get("descriptionurl") or "")
    hosts = [urlsplit(each).hostname or "" for each in (address, source)]
    if not all(each.endswith((".wikimedia.org", f".{_WIKIPEDIA}")) for each in hosts):
        return None
    more = {name: plain(each.get("value", "")) for name, each in dict(info.get("extmetadata") or {}).items()}
    file = _same(str(page.get("title", "")).partition(":")[2])
    drawing = looks_drawn(file)
    return Candidate(
        address,
        source,
        plain(more.get("ImageDescription") or file.rpartition(".")[0]),
        plain(more.get("Artist", ""), 80),
        plain(more.get("LicenseShortName", ""), 40),
        drawing,
        file,
        info.get("mime") == "image/jpeg" and not drawing and int(info.get("width") or 0) >= _PHOTO,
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
        drawn = fence.picture(raw, kind, LONGER_SIDE)
    except HeinzelError as exc:
        return str(exc)
    if drawn.width < _WIDE or drawn.height < _HIGH:
        return "it is too small to show"
    return Picture(wanted, drawn.jpeg, drawn.width, drawn.height, candidate)


__all__ = [
    "LANGUAGES",
    "LONGER_SIDE",
    "Candidate",
    "Finder",
    "Get",
    "Missing",
    "Picture",
    "Wanted",
    "asked_at",
    "kind_of",
    "plain",
]
