"""The page of a Heinzel: one prepared note about itself, which its person and every other Heinzel can read (ADR 0218).

It has six headings, always in the same order. What hz must hold to run stays in hz's own records, and hz writes it
here: what the Heinzel is there for, when it works, its look and its mood. The rest is the Heinzel's own text. One
section can be changed without touching the others, also when two write at once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_tags",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._session_crud",
]

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_head import FACTS
from heinzel.modules.heinzel._note_models import HZ, NO_MARK, NoteBy, NoteMark, NoteSection, Whose
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._note_text import key_of, title_of
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._note_book import Open
    from heinzel.modules.heinzel._note_head import Head
    from heinzel.modules.heinzel._note_index import Look

HERE_FOR: Final = "What I am here for"
TO_DO: Final = "To do"
WORKS: Final = "When I work"
ABOUT_YOU: Final = "What I know about you"
LEARNED: Final = "What I learned"
WITH: Final = "Who I work with"
LIFE: Final = "My life so far"
HEADINGS: Final = (HERE_FOR, TO_DO, WORKS, ABOUT_YOU, LEARNED, WITH, LIFE)
BY_HZ: Final = frozenset({HERE_FOR, WORKS, LIFE})
"""What hz writes there from its own records; anything else in it is written over the next time."""
_FENCE: Final = re.compile(r"\s{0,3}(?:```|~~~)")
_HEADING: Final = re.compile(r"##\s+(.+?)\s*#*\s*")
_TOO_HIGH: Final = re.compile(r"^(\s{0,3})#{1,2}(?=\s)", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Profile:
    """A Heinzel as its page says it."""

    session: str
    note: str
    workspace: str
    mine: bool
    """Whether it lives here."""
    file: str
    name: str
    facts: Mapping[str, JsonValue]
    """Those of `FACTS` that hz was told, without the name."""
    tags: list[str]
    text: str
    at: datetime
    marked: bool = False
    """Whether a stranger\'s words or private data may be in it."""


type _Stamp = tuple[int, int, int, int]
_PAGES_READ: dict[Path, dict[str, "tuple[_Stamp, Open]"]] = {}
"""For each folder of notes, the pages as they were last read. A file that was not touched says the same."""


def forget_pages() -> None:
    """Hold no page any more, after one was deleted for good; the others are read anew at the next question."""
    _PAGES_READ.clear()


def _stamp(file: Path) -> _Stamp | None:
    """What is different when a file was written; None when it can't be said, and then it is read."""
    try:
        said = file.stat(follow_symlinks=False)
    except OSError:
        return None
    return said.st_mtime_ns, said.st_ctime_ns, said.st_size, said.st_ino


class Profiles:
    """The pages of the Heinzels of whoever is signed in."""

    def __init__(self, kernel: "Kernel") -> None:
        """Look up where the notes are; no page is made yet."""
        self._kernel, self.book = kernel, NoteBook(kernel)

    # Read -------------------------------------------------------------------------------------------------------------

    def of(self, session: str) -> Profile | None:
        """The page of a Heinzel that lives here; None when it has none yet."""
        page = self.book.page_of(session)
        return self._seen(page) if page is not None else None

    def all(self, look: "Look | None" = None, *, kept: bool = False) -> list[Profile]:
        """Every Heinzel with a page, those of other workspaces last; what those say of themselves is their word.

        `kept`: a page whose file was not touched since it was last read is not read again.
        """
        if look is None:
            with self.book.looking() as looking:
                return self.all(looking, kept=kept)
        pages = look.pages()
        if not kept:
            return [self._seen(self.book.opened(page)) for page in pages]
        root = self.book.folder.root
        before, now = _PAGES_READ.get(root, {}), dict[str, "tuple[_Stamp, Open]"]()
        found = list[Profile]()
        for page in pages:
            stamp, held = _stamp(root / page.path), before.get(page.path)
            if stamp is not None and held is not None and held[0] == stamp:
                opened = replace(held[1], note=page)  # what the index says of it now, such as whether it is trusted
            else:
                opened = self.book.opened(page)
            if stamp is not None:  # taken before it was read: what is written meanwhile is read the next time
                now[page.path] = stamp, opened
            found.append(self._seen(opened))
        _PAGES_READ[root] = now  # only what is there, so nothing that was erased stays
        return found

    def section(self, session: str, heading: str) -> str:
        """The text below a heading, without it; empty when nothing is there."""
        page = self.of(session)
        return section_of(page.text, _known(heading)) if page is not None else ""

    def _seen(self, page: "Open") -> Profile:
        note = page.note
        return Profile(
            session=note.about,
            note=note.note,
            workspace=note.workspace,
            mine=note.workspace == self.book.folder.own,
            file=note.path,
            name=str(page.head.facts.get("name") or note.title),
            facts={key: value for key, value in page.head.facts.items() if key in FACTS and key != "name"},
            tags=note.tags,
            text=page.text,
            at=note.at,
            marked=bool(note.mark),
        )

    # Write ------------------------------------------------------------------------------------------------------------

    def change_section(  # noqa: PLR0913 - which one, what, and who
        self,
        session: str,
        heading: str,
        make: Callable[[str], str],
        by: NoteBy | None = None,
        *,
        version: bool = True,
        mark: NoteMark = NO_MARK,
    ) -> str:
        """Change the text below one heading, and leave the others letter for letter.

        `make` gets the text as it is now and returns the new one, while nobody else writes: it must be quick and must
        not touch notes itself. `version`: keep what stood there for Undo; not worth it for a tick. `mark`: what the
        turn had read when these words were written, for the page may repeat it.

        Raises:
            HeinzelError: If there is no such heading, or hz writes that section itself.
        """
        heading = _known(heading)
        if heading in BY_HZ:
            msg = f"hz writes “{heading}” itself, from what is set for this Heinzel; change that instead"
            raise HeinzelError(msg)

        def new(head: "Head", text: str) -> "tuple[Head, str]":
            text = prepared(text)
            return head, with_section(text, heading, make(section_of(text, heading)))

        page = self._write(session, self._name(session), new, Whose(by or NoteBy(), mark), version=version)
        return section_of(page.text, heading)

    def lived(self, session: str, text: str) -> None:
        """Write its life so far, which the night makes anew from hz's own records (ADR 0223)."""

        def new(head: "Head", now: str) -> "tuple[Head, str]":
            return head, with_section(prepared(now), LIFE, text)

        self._write(session, self._name(session), new, Whose(HZ), version=False)

    def own(
        self, session: str, *, tags: Iterable[str] | None = None, by: NoteBy, instead_of: list[str] | None = None
    ) -> Profile:
        """Give a Heinzel the tags it goes by; they are its own. `instead_of`: only while it has these.

        Raises:
            HeinzelError: If somebody has just given it others.
        """
        with self.book.looking() as look:
            wanted = Tags(self.book).meant(tags, look.tag_counts())[0] if tags is not None else None

        def new(head: "Head", text: str) -> "tuple[Head, str]":
            if instead_of is not None and head.tags != instead_of:
                msg = "Somebody has just given it other tags; look at them and try again"
                raise HeinzelError(msg)
            return head if wanted is None else replace(head, tags=wanted), prepared(text)

        return self._seen(self._write(session, self._name(session), new, Whose(by), version=True))

    def told(self, session: str, **facts: JsonValue) -> Profile:
        """Write what hz knows about a Heinzel: any of `FACTS`. What is left out stays; the same again writes nothing.

        Raises:
            HeinzelError: If it is none of them.
        """
        if unknown := facts.keys() - set(FACTS):
            msg = f"A page says nothing about {', '.join(sorted(unknown))}"
            raise HeinzelError(msg)

        def new(head: "Head", text: str) -> "tuple[Head, str]":
            both: dict[str, JsonValue] = {**head.facts, **facts}
            now: dict[str, JsonValue] = {key: value for key, value in both.items() if value not in (None, "", [], {})}
            text = with_section(prepared(text), HERE_FOR, str(now.get("contract") or ""))
            return replace(head, facts=now), with_section(text, WORKS, _works(now))

        name = str(facts.get("name") or self._name(session))
        page = self.book.page_of(session)
        # It is asked for before each answer and is nearly always the same: then nobody waits for who writes now.
        same = page is not None and page.note.title == title_of(name) and new(page.head, page.text)
        if page is not None and same == (page.head, page.text):
            return self._seen(page)
        return self._seen(self._write(session, name, new, Whose(HZ), version=False))

    def refresh(self, session: str) -> Profile:
        """Write what hz's own records say about this Heinzel now."""
        crud = self._kernel.resolve(SessionCrud)
        profile, standing = profile_of(crud, session), JobJournal(crud).standing(session)
        paused = bool(standing.jobs) and all(each.paused for each in standing.jobs)
        # Words it wrote after it had read something would carry that to everybody who reads the page.
        kept_back = bool(withheld(crud, session))
        return self.told(
            session,
            name=profile.name,
            contract="" if kept_back else standing.role,
            look=profile.appearance.model_dump(mode="json", exclude_none=True),
            times=[
                f"{when_in_words(each.job.when)}{'' if kept_back else f': {each.job.title}'}"
                for each in standing.jobs
                if not each.paused
            ],
            state="retired" if standing.retired else "paused" if paused else "on",
        )

    def _write(
        self,
        session: str,
        name: str,
        make: "Callable[[Head, str], tuple[Head, str]]",
        whose: Whose,
        *,
        version: bool,
    ) -> "Open":
        """Write the page while nobody else writes, and never one for a Heinzel that was deleted for good meanwhile.

        Raises:
            HeinzelError: If this Heinzel is not there any more, or its page can't be written.
        """
        journals = self._kernel.resolve(SessionCrud).repository

        def new(head: "Head", text: str) -> "tuple[Head, str]":
            journals.control_read(session)  # refused once it is deleted; that needs the same lock to take the page
            return make(head, text)

        return self.book.page(session, name, new, whose, version=version)

    def _name(self, session: str) -> str:
        return profile_of(self._kernel.resolve(SessionCrud), session).name


def _known(heading: str) -> str:
    """One of the headings, however it is written.

    Raises:
        HeinzelError: If the page has no such one.
    """
    for each in HEADINGS:
        if key_of(each) == key_of(heading):
            return each
    msg = f"A page has these sections: {', '.join(HEADINGS)}"
    raise HeinzelError(msg)


def _works(facts: Mapping[str, JsonValue]) -> str:
    """What stands below “When I work”."""
    times, uses, state = facts.get("times"), facts.get("uses"), facts.get("state")
    lines = [f"- {each}" for each in times] if isinstance(times, list) else []
    if state in {"paused", "retired"}:
        lines.insert(0, "I am paused." if state == "paused" else "I am retired.")
    elif not lines:
        lines.append("Whenever you write to me.")
    if isinstance(uses, list) and uses:
        lines += ["", f"By myself I may use: {', '.join(map(str, uses))}."]
    return "\n".join(lines)


# The sections of a text -----------------------------------------------------------------------------------------------


def _parts(text: str) -> list[tuple[str, int, int, int]]:
    """Each heading of the second level: its words, where its line begins, where its text begins and where it ends."""
    found, at, fenced = list[tuple[str, int, int]](), 0, False
    for line in text.splitlines(keepends=True):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (heading := _HEADING.fullmatch(line.rstrip("\n"))):
            found.append((heading[1], at, at + len(line)))
        at += len(line)
    ends = [*(begin for _, begin, _ in found[1:]), len(text)]
    return [
        (words, begin, below, end) for (words, begin, below), end in zip(found, ends, strict=False)
    ]  # no heading, no part


def in_parts(text: str) -> list[NoteSection]:
    """A page as the app shows it: each heading with what stands below it."""
    hz = {key_of(each) for each in BY_HZ}
    return [
        NoteSection(heading=words, text=text[below:end].strip("\n"), by_hz=key_of(words) in hz)
        for words, _, below, end in _parts(text)
    ]


def section_of(text: str, heading: str) -> str:
    """The text below the first heading called so."""
    return next(
        (text[below:end].strip("\n") for words, _, below, end in _parts(text) if key_of(words) == key_of(heading)), ""
    )


def with_section(text: str, heading: str, new: str) -> str:
    """The text with another one below this heading; whatever stands elsewhere stays letter for letter."""
    new = _TOO_HIGH.sub(r"\1###", new).strip("\n")
    for words, _, below, end in _parts(text):
        if key_of(words) == key_of(heading):
            if text[below:end].strip("\n") == new:
                return text
            line = "" if text[below - 1 : below] == "\n" else "\n"
            return f"{text[:below]}{line}\n{f'{new}\n\n' if new else ''}{text[end:]}".rstrip("\n")
    return text


def prepared(text: str) -> str:
    """The text with all headings; one that is missing gets its place in the order."""
    for number, heading in enumerate(HEADINGS):
        parts = _parts(text)
        if any(key_of(words) == key_of(heading) for words, *_ in parts):
            continue
        later = {key_of(each) for each in HEADINGS[number + 1 :]}
        at = next((begin for words, begin, _, _ in parts if key_of(words) in later), len(text))
        before, after = text[:at].rstrip("\n"), text[at:]
        text = "\n\n".join(filter(None, [before, f"## {heading}", after]))
    return text


__all__ = [
    "ABOUT_YOU",
    "BY_HZ",
    "FACTS",
    "HEADINGS",
    "Profile",
    "Profiles",
    "forget_pages",
    "in_parts",
    "section_of",
]
