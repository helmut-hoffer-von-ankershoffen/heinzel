"""A bundle of the Open Knowledge Format in a folder: which files are its concepts, and what they say (ADR 0218).

A folder counts as one by its `index.md` with a head at the top, or at the top of a folder in it; without such a list by
its first concepts. Then hz reads the files below that root and nothing else: `GivenFolder` opens each one part by part,
follows no link and lets no hidden name in. A list that is missing, a link that leads nowhere, a key or a version nobody
knows never make a bundle unreadable.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_text",
]

import contextlib
import unicodedata
from dataclasses import dataclass, field
from functools import cached_property
from typing import Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_text import flat, plain, root_of, words_of
from heinzel.modules.heinzel._okf_head import ENDING, INDEX, LOG, RESERVED, Facts, Taken, facts_of, taken_apart
from heinzel.modules.heinzel._okf_links import Link, Way, leads, links_in
from heinzel.modules.heinzel._thing_folder import File, GivenFolder

MOST_FILES: Final = 5_000
"""So many Markdown files of one bundle are read."""
MOST_LARGE: Final = 2 * 1024 * 1024
"""Bytes of a file; a larger one is no text somebody reads."""
_FOLDERS: Final = 40
"""In so many folders below the top hz looks for a list, and at so many files for a type, when there is no list."""
_FILES: Final = 12
_BODY: Final = 1.0
_TAG: Final = 2.0
_TITLE: Final = 4.0


@dataclass(frozen=True, slots=True)
class About:
    """What a bundle says about itself, in the head of its first `index.md`."""

    version: str = ""
    title: str = ""
    description: str = ""
    license: str = ""


@dataclass(frozen=True, slots=True)
class Page:
    """A Markdown file of a bundle."""

    path: str
    """From the root of the bundle, as it is written there."""
    file: File
    taken: Taken
    facts: Facts
    problem: str = ""
    """Why it can't be read."""

    @property
    def name(self) -> str:
        """What the file is called."""
        return self.path.rpartition("/")[2]

    @property
    def folder(self) -> str:
        """The folder it is in, from the root on."""
        return self.path.rpartition("/")[0]

    @property
    def is_concept(self) -> bool:
        """Whether it is one unit of knowledge: it has a type and none of the two names that are kept."""
        return bool(self.facts.kind) and self.name not in RESERVED

    @property
    def title(self) -> str:
        """Its title, else the name of its file."""
        return self.facts.title or self.name[: -len(ENDING)]


@dataclass(frozen=True, slots=True)
class Leads:
    """A link or a path field of a concept, and where it leads."""

    said: str
    """The words of the link, or the key of the field."""
    way: Way
    page: Page | None = None
    """The Markdown file, if it leads to one."""
    there: bool = True
    """Whether something is at that place in the bundle."""


@dataclass(slots=True)
class Hit:
    """A concept that fits a search."""

    page: Page
    score: float = 0.0
    words: set[str] = field(default_factory=set[str])


def same(path: str) -> str:
    """A path for a comparison: two ways to write an accent are one, large and small letters are not."""
    return unicodedata.normalize("NFC", path)


class Bundle:
    """One bundle, as its files are now."""

    def __init__(self, folder: GivenFolder, root: str = "") -> None:
        """`root`: the folder in `folder` that is the root of the bundle; empty: `folder` itself."""
        self.folder, self.root = folder, root.strip("/")
        self.away = 0
        """How many files are only in iCloud: hz does not fetch a whole bundle for one question."""
        self.left_out = 0
        """How many Markdown files are more than hz reads."""

    def whole(self, path: str) -> str:
        """The way to a file of the bundle from the folder on."""
        return f"{self.root}/{path}" if self.root else path

    @cached_property
    def files(self) -> dict[str, File]:
        """All its files by their path from the root on.

        Raises:
            HeinzelError: If the folder can't be read any more.
        """
        before = f"{self.root}/" if self.root else ""
        there = self.folder.every()
        return {same(each.path[len(before) :]): each for each in there if each.path.startswith(before)}

    @cached_property
    def folders(self) -> set[str]:
        """The folders that have a file somewhere below them, and the root."""
        found = {""}
        for path in self.files:
            above = path.rpartition("/")[0]
            while above and above not in found:
                found.add(above)
                above = above.rpartition("/")[0]
        return found

    @cached_property
    def pages(self) -> dict[str, Page]:
        """Its Markdown files, by their path from the root on.

        Raises:
            HeinzelError: If the folder can't be read any more.
        """
        texts = {path: each for path, each in self.files.items() if path.endswith(ENDING)}
        here = {path: each for path, each in texts.items() if each.here}
        self.away = len(texts) - len(here)
        self.left_out = max(0, len(here) - MOST_FILES)
        paths = {each.path: path for path, each in sorted(here.items())[:MOST_FILES]}
        small = [each for each in here.values() if each.path in paths and each.size <= MOST_LARGE]
        raws = {each.path: raw for each, raw in self.folder.contents(small)}
        return {path: _page(path, here[path], raws.get(way)) for way, path in paths.items()}

    @cached_property
    def concepts(self) -> list[Page]:
        """The units of knowledge in it, by their path."""
        return [each for each in self.pages.values() if each.is_concept]

    @cached_property
    def about(self) -> About:
        """What it says about itself; nothing if it has no list at its root, or that has no head."""
        page = self.pages.get(INDEX)
        return about_of(page.taken.fields if page is not None else None)

    @property
    def types(self) -> dict[str, int]:
        """Every type there is with how many concepts have it, the most first."""
        found = dict[str, int]()
        for each in self.concepts:
            found[each.facts.kind] = found.get(each.facts.kind, 0) + 1
        return dict(sorted(found.items(), key=lambda each: (-each[1], each[0])))

    # Links ------------------------------------------------------------------------------------------------------------

    def find(self, said: str) -> Page | None:
        """The concept somebody names by its path, its id without the ending, or its title if only one has it."""
        way = leads(said if said.startswith("/") else f"/{said}")
        for path in (way.path, f"{way.path}{ENDING}") if way.kind == "inside" else ():
            if (page := self.pages.get(same(path))) is not None and page.is_concept:
                return page
        named = [each for each in self.concepts if each.title.casefold() == said.strip().casefold()]
        return named[0] if len(named) == 1 else None

    def lead(self, value: str, page: Page, said: str = "", *, older: bool = False) -> Leads:
        """Where a value of `page` leads. `older`: it is a path field, which older bundles wrote from the root on."""
        way = leads(value, page.folder)
        found = self._at(way, said)
        old = self.about.version in {"", "0.1", "0.2"} and older and not value.startswith("/")
        if old and way.kind != "address" and not (found.there and way.kind == "inside"):
            other = self._at(leads(f"/{value}"), said)
            if other.there and other.way.kind == "inside":
                return other
        return found

    def _at(self, way: Way, said: str) -> Leads:
        if way.kind != "inside":
            return Leads(said, way)
        path = same(way.path)
        return Leads(said, way, self.pages.get(path), path in self.files or path in self.folders)

    def links_of(self, page: Page) -> list[Leads]:
        """The links of a concept in the order of its text, each place once."""
        found = dict[tuple[str, str], Leads]()
        for link in self._links(page):
            there = self.lead(link.target, page, plain(link.words))
            if there.way.kind != "nowhere" and there.page is not page:
                found.setdefault((there.way.kind, there.way.path), there)
        return list(found.values())

    @staticmethod
    def _links(page: Page) -> list[Link]:
        return links_in(page.taken.body)

    def fields_of(self, page: Page) -> list[Leads]:
        """The path fields of a concept, each with where it leads."""
        facts = page.facts
        said = [
            ("superseded_by", facts.superseded_by),
            ("computation", facts.computation),
            ("executor", facts.executor),
            ("attester", facts.attester),
            ("resource", facts.resource),
        ]
        return [self.lead(value, page, key, older=True) for key, value in said if value]

    def source(self, resource: str, page: Page) -> Leads | None:
        """The file of the bundle a source is; None if it is an address, or words for what can't be opened."""
        there = self.lead(resource, page, older=True)
        return there if there.way.kind == "inside" and there.there else None

    @cached_property
    def _back(self) -> dict[str, list[Page]]:
        found = dict[str, list[Page]]()
        for page in self.concepts:
            others = [*self.links_of(page), *self.fields_of(page)]
            others += filter(None, (self.source(each.resource, page) for each in page.facts.sources))
            for path in dict.fromkeys(each.page.path for each in others if each.page is not None):
                found.setdefault(path, []).append(page)
        return found

    def linked_from(self, page: Page) -> list[Page]:
        """The concepts that link to this one or name it in their head."""
        return [each for each in self._back.get(page.path, []) if each is not page]

    def instead(self, page: Page) -> Page | None:
        """The concept that takes the place of a retired one, however often that was done."""
        seen, now = {page.path}, page
        while now.facts.status == "deprecated" and now.facts.superseded_by:
            there = self.lead(now.facts.superseded_by, now, older=True).page
            if there is None or not there.is_concept or there.path in seen:
                break
            seen.add(there.path)
            now = there
        return now if now is not page else None

    # Search -----------------------------------------------------------------------------------------------------------

    def search(self, words: str = "", *, kind: str = "", tag: str = "", below: str = "") -> list[Hit]:
        """The concepts that fit, the best first; without words all of them by their path."""
        kind, tag, below = kind.casefold(), tag.casefold().lstrip("#"), same(below.strip("/"))
        fits = [
            Hit(each)
            for each in self.concepts
            if (not kind or each.facts.kind.casefold() == kind)
            and (not tag or tag in {one.casefold() for one in each.facts.tags})
            and (not below or each.path.startswith(f"{below}/"))
        ]
        stems = [flat(root_of(word)) for word in words_of(words) or words.split()]
        if not stems:
            return fits
        for hit in fits:
            facts = hit.page.facts
            parts = (
                (_TITLE, f"{hit.page.title} {hit.page.path}"),
                (_TAG, f"{facts.kind} {' '.join(facts.tags)} {facts.description}"),
                (_BODY, hit.page.taken.body),
            )
            texts = [(weight, flat(text)) for weight, text in parts]
            for stem in stems:
                if best := max((weight for weight, text in texts if stem in text), default=0.0):
                    hit.score += best
                    hit.words.add(stem)
        found = [hit for hit in fits if hit.score]
        return sorted(found, key=lambda hit: (-len(hit.words), -hit.score, not hit.page.facts.is_current))


def _page(path: str, file: File, raw: bytes | None) -> Page:
    problem = ""
    if raw is None:
        problem = "it can't be opened, or is too large for a text"
    else:
        try:
            taken = taken_apart(raw.decode())
            return Page(path, file, taken, facts_of(taken.fields or {}))
        except UnicodeDecodeError:
            problem = "it is no text in UTF-8"
    return Page(path, file, Taken(None, ""), Facts(), problem)


def about_of(fields: dict[str, JsonValue] | None) -> About:
    """What the head of the first `index.md` says about the bundle."""

    def word(key: str) -> str:
        value = (fields or {}).get(key)
        return str(value).strip() if isinstance(value, str | int | float) and not isinstance(value, bool) else ""

    return About(word("okf_version"), word("title"), word("description"), word("license"))


# Where one is ---------------------------------------------------------------------------------------------------------


def roots_in(folder: GivenFolder) -> list[tuple[str, About]]:
    """The bundles a folder holds, each by its root in it: the folder itself, or folders in it.

    It opens a few small files at most, however large the folder is, for it is asked with each message.

    Raises:
        HeinzelError: If the folder can't be read any more.
    """
    with contextlib.suppress(HeinzelError):
        if fields := _head(folder.read(INDEX)):
            return [("", about_of(fields))]
    there = folder.top()
    lists = [each for each in there if _name(each) == INDEX and each.here and each.size <= MOST_LARGE][:_FOLDERS]
    heads = dict[str, About]()
    for each, raw in folder.contents(lists):
        fields = _head(raw)
        at = each.path.rpartition("/")[0]
        if at and fields and "okf_version" in fields:
            heads[at] = about_of(fields)
    if heads:
        return sorted(heads.items())
    texts = [each for each in there if each.path.endswith(ENDING) and _name(each) not in {INDEX, LOG} and each.here]
    small = [each for each in texts if each.size <= MOST_LARGE][:_FILES]
    typed = [bool(facts_of(_head(raw) or {}).kind) for _, raw in folder.contents(small)]
    return [("", About())] if typed and sum(typed) * 2 >= len(typed) else []


def _name(file: File) -> str:
    return file.path.rpartition("/")[2]


def _head(raw: bytes | None) -> dict[str, JsonValue] | None:
    try:
        return taken_apart((raw or b"").decode()).fields
    except UnicodeDecodeError:
        return None


def of_a_place(folder: GivenFolder, below: str = "") -> Bundle:
    """The bundle at a place: the folder `below`, or the only one that is in there.

    Raises:
        HeinzelError: If there are several, so somebody has to say which.
    """
    below = below.strip("/")
    if below:
        return Bundle(folder, below)
    roots = roots_in(folder)
    if len(roots) > 1:
        names = ", ".join(f"“{root}”" for root, _ in roots)
        msg = f"There are {len(roots)} bundles in “{folder.name}”: {names}. Name one of these folders"
        raise HeinzelError(msg)
    return Bundle(folder, roots[0][0] if roots else "")


__all__ = ["About", "Bundle", "Hit", "Leads", "Page", "about_of", "of_a_place", "roots_in", "same"]
