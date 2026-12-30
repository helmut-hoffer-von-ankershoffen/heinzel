"""One call of a Heinzel that writes in a bundle of the Open Knowledge Format (ADR 0218).

Concepts it words itself, or notes that become concepts, then the lists and the log beside them. Each file goes the way
of every other file a Heinzel makes (`Places`). A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_file_links",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._okf_links",
    "heinzel.modules.heinzel._okf_write",
    "heinzel.modules.heinzel._shared_space",
]

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, Literal, cast

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._make_place import SHARED, Places, Source, name_for
from heinzel.modules.heinzel._note_file_links import without_files
from heinzel.modules.heinzel._note_head import by_hand, facts_in, moment_said
from heinzel.modules.heinzel._note_text import key_of, plain, with_ways
from heinzel.modules.heinzel._okf_head import (
    ENDING,
    INDEX,
    LOG,
    RESERVED,
    Facts,
    facts_of,
    moment_of,
    taken_apart,
)
from heinzel.modules.heinzel._okf_links import leads, way_to
from heinzel.modules.heinzel._okf_read import Bundle, Page, same
from heinzel.modules.heinzel._okf_write import (
    BY_HZ,
    entry,
    moment,
    new_file,
    new_index,
    older_checks,
    with_entry,
    with_head,
    with_log,
    with_text,
)
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.modules.heinzel._note_book import Open
    from heinzel.modules.heinzel._note_text import Link

_SAID: Final = 160


class Asked(BaseModel):
    """What a tool is asked with, and nothing else."""

    model_config = ConfigDict(extra="forbid")


class _From(Asked):
    resource: str = Field(min_length=1, max_length=1000)
    id: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)


class Concept(Asked):
    """One concept to write; what it leaves out stays as it is."""

    path: str = Field(min_length=1, max_length=600)
    type: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=600)
    text: str | None = Field(default=None, max_length=200_000)
    tags: list[str] | None = Field(default=None, max_length=20)
    sources: list[_From] | None = Field(default=None, max_length=40)
    status: Literal["draft", "stable", "deprecated"] | None = None
    stale_after: str | None = Field(default=None, max_length=40)
    superseded_by: str = Field(default="", max_length=600)


@dataclass(frozen=True, slots=True)
class New:
    """A concept as it shall stand."""

    path: str
    raw: str
    what: Literal["Creation", "Update", "Deprecation"]
    before: Page | None
    of: Source | None


@dataclass(frozen=True, slots=True)
class Beside:
    """A list or the log as it shall stand."""

    path: str
    raw: str
    what: str
    of: Source | None


def _marked(fields: dict[str, JsonValue] | None) -> bool:
    """Whether a concept has one of these marks: then a list has its title, and none of the words in it."""
    return any((fields or {}).get(f"x-heinzel-{mark}") for mark in ("strangers", "private"))


class Writing:
    """One call that writes in one bundle."""

    def __init__(self, places: Places, top: str, bundle: Bundle) -> None:
        self._places, self._top, self._bundle = places, top, bundle
        self._new = not bundle.concepts
        """Whether nothing was there yet: then hz also begins a log."""
        self._letters = {path.casefold(): path for path in bundle.files}

    @staticmethod
    def changed(new: New) -> bool:
        """Whether it is another file than before."""
        return new.of is None or new.of.raw != new.raw.encode()

    # A concept --------------------------------------------------------------------------------------------------------

    def _path(self, said: str) -> str:
        """Where a concept lies, by a name a file can have.

        Raises:
            HeinzelError: If it leads out of the bundle, or is the name of a list.
        """
        said = str(without_unseen(said)).strip()
        way = leads(f"/{said.lstrip('/')}") if "%" in said else leads(f"/{_quoted(said.lstrip('/'))}")
        if way.kind != "inside" or not way.path:
            msg = f"“{said[:200]}” is no place in the bundle; name one such as people/nele.md"
            raise HeinzelError(msg)
        *above, name = way.path.removesuffix(ENDING).split("/")
        path = "/".join([*(name_for(part) for part in above), f"{name_for(f'{name}{ENDING}', 'md')}"])
        if path.rpartition("/")[2].casefold() in RESERVED:
            msg = f"{path} is a list and never a concept; hz keeps it itself. Take another name"
            raise HeinzelError(msg)
        return self._letters.get(path.casefold(), path)  # one file, also where a disk minds large and small letters

    def _before(self, path: str) -> "tuple[Page | None, Source | None, str]":
        """The file as it is now, read so that nobody's change is written over.

        Raises:
            HeinzelError: If it can't be read as text.
        """
        page = self._bundle.pages.get(same(path))
        if page is None:
            return None, None, ""
        source = self._places.source(self._top or SHARED, page.file.path)
        try:
            return page, source, source.raw.decode()
        except UnicodeDecodeError:
            msg = f"{path} is no text in UTF-8, so hz changes nothing in it"
            raise HeinzelError(msg) from None

    def of(self, asked: Concept) -> New:
        """A concept the Heinzel writes or changes; what it does not name stays.

        Raises:
            HeinzelError: If something is missing, or can't be so.
        """
        path = self._path(asked.path)
        page, source, raw = self._before(path)
        folder = path.rpartition("/")[0]
        fields = self._fields(asked, folder)
        text = None if asked.text is None else self._text(asked.text, folder)
        if page is None:
            if not asked.type.strip() or not (text or "").strip():
                msg = f"{path} is new, so it needs a `type` and a `text`"
                raise HeinzelError(msg)
            made: dict[str, JsonValue] = {"generated": {"by": BY_HZ, "at": moment()}}
            return New(path, new_file(_in_order(fields | made), text or ""), "Creation", None, None)
        there = page.taken.fields or {}
        if not there.get("type") and not asked.type.strip():
            msg = f"{path} has no type, so it is no concept yet; say its `type`"
            raise HeinzelError(msg)
        fields = {key: value for key, value in fields.items() if there.get(key) != value}
        other_text = text is not None and text.strip() != page.taken.body.replace("\r\n", "\n").strip()
        if fields or other_text:
            now = moment()
            fields["generated"] = {**_mapping(there.get("generated")), "by": BY_HZ, "at": now}
            fields |= older_checks(there, now)
            raw = with_head(raw, fields)
            raw = with_text(raw, text or "") if other_text else raw
        what: Literal["Update", "Deprecation"] = "Deprecation" if fields.get("status") == "deprecated" else "Update"
        return New(page.path, raw, what, page, source)

    def _fields(self, asked: Concept, folder: str) -> dict[str, JsonValue]:
        """The keys this call names, in the form the format gives them.

        Raises:
            HeinzelError: If a day is none, or what takes the place of a concept leads nowhere.
        """
        fields: dict[str, JsonValue] = {
            key: _line(value)
            for key, value in (("type", asked.type), ("title", asked.title), ("description", asked.description))
            if value.strip()
        }
        if asked.tags is not None:
            fields["tags"] = [_line(tag) for tag in asked.tags if tag.strip()]
        if asked.sources is not None:
            fields["sources"] = [
                {key: _line(value) for key, value in each.model_dump().items() if value.strip()}
                for each in asked.sources
            ]
        if asked.stale_after:
            if moment_of(asked.stale_after) is None:
                msg = f"`stale_after` is a day such as 2027-06-30, and “{asked.stale_after}” is none"
                raise HeinzelError(msg)
            fields["stale_after"] = asked.stale_after.strip()
        if asked.status is not None:
            fields["status"] = asked.status
        if asked.superseded_by.strip():
            page = self._bundle.find(asked.superseded_by)
            path = page.path if page is not None else self._path(asked.superseded_by)
            fields |= {"status": "deprecated", "superseded_by": way_to(path, folder)}
        return fields

    def _text(self, said: str, folder: str) -> str:
        """A text as it is kept: without a head, and with `[[Title]]` as a link the format knows, or as its words."""

        def lead(link: "Link") -> str | None:
            if link.way:
                return "/".join(filter(None, [link.folder, f"{link.title}{ENDING}"]))
            page = self._bundle.find(link.title)
            return page.path if page is not None else None

        return with_ways(without_files(taken_apart(str(without_unseen(said))).body, folder), folder, lead)

    # Notes ------------------------------------------------------------------------------------------------------------

    def of_notes(self, notes: "Sequence[Open]") -> list[New]:
        """A concept for each note, with what its head says; links between them stay, others become their words."""
        paths = {each.note.path: self._path(f"{each.note.title}{ENDING}") for each in notes}
        titles = {key_of(each.note.title): paths[each.note.path] for each in reversed(notes)}
        found = list[New]()
        for each in notes:
            path = paths[each.note.path]
            text = with_ways(
                without_files(each.text, each.note.folder),
                each.note.folder,
                lambda link: titles.get(key_of(link.title)),
                "",
            )
            facts = facts_in(each.head, each.note.at if by_hand(each.head, each.text) else None)
            fields = _in_order(_of_a_note(each, facts, titles))
            page, source, raw = self._before(path)
            if page is None:
                found.append(New(path, new_file(fields, text), "Creation", None, None))
                continue
            there = page.taken.fields or {}
            other = {key: value for key, value in fields.items() if there.get(key) != value}
            if (other_text := text.strip() != page.taken.body.strip()) and "verified" not in fields:
                other |= older_checks(there, str(_mapping(fields.get("generated")).get("at") or ""))
            if other:
                raw = with_head(raw, other)
            if other_text:
                raw = with_text(raw, text)
            found.append(New(page.path, raw, "Update", page, source))
        return found

    # Files ------------------------------------------------------------------------------------------------------------

    def save(self, new: New) -> None:
        """Write one concept, if it is another one now."""
        if self.changed(new):
            self._put(new.path, new.raw, new.of, f"{new.what.casefold()} of a concept")

    def save_beside(self, new: Beside) -> None:
        """Write a list or the log, if it is another one now."""
        if new.of is None or new.of.raw != new.raw.encode():
            self._put(new.path, new.raw, new.of, new.what)

    def _put(self, path: str, raw: str, of: Source | None, what: str) -> None:
        folder, _, name = path.rpartition("/")
        way = "/".join(filter(None, [self._top or FILES, self._bundle.root, folder]))
        self._places.save(raw.encode(), name, of=of, folder=way, replace=of is not None, what=what)

    def lists(self, news: "Sequence[New]", title: str, about: str) -> list[Beside]:
        """The lists with each new concept in that of its folder, or in the one at the root, which begins if need be.

        Raises:
            HeinzelError: If the head of the one at the root can't be changed.
        """
        raws = dict[str, tuple[str, Source | None]]()
        _, source, raw = self._before(INDEX)
        name = title or self._bundle.root.rpartition("/")[2] or self._bundle.folder.name
        raws[INDEX] = raw or new_index(name, about), source
        head = taken_apart(raw).fields or {}
        if raw and (other := {k: v for k, v in (("title", title), ("description", about)) if v and head.get(k) != v}):
            raws[INDEX] = with_head(raw, cast("dict[str, JsonValue]", other)), source
        for new in news:
            folder = new.path.rpartition("/")[0]
            index = f"{folder}/{INDEX}" if folder and f"{folder}/{INDEX}" in self._bundle.pages else INDEX
            if index not in raws:
                _, source, raw = self._before(index)
                raws[index] = raw, source
            facts, at = _facts(new), index.rpartition("/")[0]
            says = "" if _marked(taken_apart(new.raw).fields) else facts.description
            line = entry(facts.title or _stem(new.path), new.path, says, at)
            before = new.before
            said = "" if before is None or _marked(before.taken.fields) else before.facts.description
            old = entry(before.title, before.path, said, at) if before is not None else ""
            raw, source = raws[index]
            raws[index] = with_entry(raw, at, new.path, line, before=old, section=facts.kind), source
        return [Beside(path, raw, "the list of a bundle", source) for path, (raw, source) in raws.items()]

    def log(self, news: "Sequence[New]") -> list[Beside]:
        """The log with what changed; a bundle of somebody else's that keeps none gets none."""
        page, source, raw = self._before(LOG)
        if not news or (page is None and not self._new):
            return []
        lines = [
            f"**{new.what}**: {entry(_facts(new).title or _stem(new.path), new.path, '').removeprefix('* ')}."
            for new in news
        ]
        now = with_log(raw, datetime.now(UTC).astimezone().date(), lines)
        return [Beside(LOG, now, "the log of a bundle", source)]


_ORDER: Final = (
    "type", "title", "description", "resource", "tags", "status", "superseded_by", "stale_after", "generated",
    "verified", "sources", "usage_window",
)  # fmt: skip


def _in_order(fields: dict[str, JsonValue]) -> dict[str, JsonValue]:
    first = {key: fields[key] for key in _ORDER if key in fields}
    return first | fields


def _of_a_note(opened: "Open", facts: Facts, titles: dict[str, str]) -> dict[str, JsonValue]:
    """The head of a concept that is made from a note: whatever the person wrote into it, and nothing of hz's own."""
    note, head = opened.note, opened.head
    fields = {key: value for key, value in head.more.items() if not key.startswith("x-heinzel-") and key != "title"}
    fields |= {"type": head.kind, "title": note.title}
    if not facts.description:
        fields["description"] = _first_words(opened.text)
    if head.tags:
        fields["tags"] = [*head.tags]
    if facts.made is not None:
        fields["generated"] = {"by": facts.made.by, "at": facts.made.at or moment_said(note.at)}
    if facts.superseded_by:
        after = leads(facts.superseded_by, note.folder).path.rpartition("/")[2].removesuffix(ENDING)
        if (path := titles.get(key_of(after))) is not None:
            fields["superseded_by"] = way_to(path)
        else:
            fields.pop("superseded_by", None)
    if note.mark.strangers:
        fields["x-heinzel-strangers"] = True
    if note.mark.private:
        fields["x-heinzel-private"] = [*note.mark.private]
    return {key: value for key, value in fields.items() if value not in (None, "", [], {})}


def _first_words(text: str) -> str:
    said = plain(text)
    first = said.partition(". ")[0]
    if len(first) > _SAID:
        first = f"{first[:_SAID].rpartition(' ')[0]} …"
    return f"{first}." if len(first) < len(said.rstrip(".")) and not first.endswith("…") else first or said


def _facts(new: New) -> Facts:
    return facts_of(taken_apart(new.raw).fields or {})


def _stem(path: str) -> str:
    return path.rpartition("/")[2].removesuffix(ENDING)


def _quoted(path: str) -> str:
    return path.replace("#", "%23").replace("?", "%3F")


def _line(said: str) -> str:
    return " ".join(clean_text(said).split())


def _mapping(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


__all__ = ["Asked", "Concept", "New", "Writing"]
