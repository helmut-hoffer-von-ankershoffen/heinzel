"""How what a night kept reaches the notes: line by line, each with where it is from, and each note with its Undo.

The AI only says where a sentence goes and which lines are one. hz writes them, so no word gets into a note that was
not checked before. A line that is no longer so stays, with the day until which it was; two lines become one only if
no number and no name is lost (ADR 0223).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._dream_check",
    "heinzel.modules.heinzel._dream_heard",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_index",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._transcript",
]

import logging
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING, Final
from urllib.parse import quote

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._dream_check import (
    as_line,
    bare,
    change_of,
    ended_part,
    is_known,
    loses_nothing,
    says_other_numbers,
)
from heinzel.modules.heinzel._dream_day import Day, Entry
from heinzel.modules.heinzel._dream_heard import key_of_line, written_by_nights
from heinzel.modules.heinzel._dream_models import Did, DreamChange, Placed, Sorted, Thing
from heinzel.modules.heinzel._note_book import ChangedMeanwhileError, ThereAlreadyError
from heinzel.modules.heinzel._note_index import Indexed
from heinzel.modules.heinzel._note_models import NO_MARK, NoteBy, Whose
from heinzel.modules.heinzel._note_profile import LEARNED, Profiles
from heinzel.modules.heinzel._note_text import words_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._transcript import folded
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel.modules.heinzel._note_book import NoteBook, Open
    from heinzel.modules.heinzel._note_index import Look

logger = logging.getLogger(__name__)

MOST_NOTES: Final = 14
"""So many notes are looked at beside the things of a day."""
MOST_LETTERS: Final = 20_000
_LONG: Final = 5_000
"""A longer note is left alone: a night tidies small ones."""
_NEAR: Final = 4
MOST_LEARNED: Final = 25
"""So many lines “What I learned” has at most; the next lesson becomes a note."""
PAGE: Final = "ME"
"""The handle of the Heinzel's own “What I learned”."""


@dataclass
class Sheet:
    """A note as the night sees it: its lines with numbers, and what becomes of them."""

    handle: str
    title: str
    lines: list[str]
    opened: "Open | None" = None
    """The note; None for the Heinzel's own page."""
    ours: bool = True
    """This Heinzel wrote it last, so its night may change it. All others are only looked at: nobody watches a night."""
    linked: bool = False
    """Another note links to it, so it does not go into one."""
    gone: set[int] = field(default_factory=set[int])
    ended: dict[int, str] = field(default_factory=dict[int, str])
    new: list[str] = field(default_factory=list[str])
    did: list[str] = field(default_factory=list[str])
    kind: Did = "added"
    places: list[str] = field(default_factory=list[str])
    others: "list[Sheet]" = field(default_factory=list["Sheet"])
    into: "Sheet | None" = None
    hidden: frozenset[int] = frozenset()
    """Lines a night neither sees nor touches: on a page with a mark, all that no night wrote."""
    unshown: bool = False
    """The night had no room to show it to the AI, which can then say nothing about its lines."""

    def seen(self) -> list[str]:
        """The lines a night may see."""
        return [line for number, line in enumerate(self.lines, start=1) if number not in self.hidden]

    def has(self, new: str) -> bool:
        """Whether this very line stands there, hidden or not: hz looks, so that it writes none a second time."""
        return any(line.strip() == new for line in self.lines)

    def shown(self) -> dict[str, JsonValue]:
        """What the AI sees of it."""
        lines: list[JsonValue] = [
            f"{number}: {line}"
            for number, line in enumerate(self.lines, start=1)
            if line.strip() and number not in self.hidden
        ]
        return {"note": self.handle, "title": self.title, "lines": lines}

    def holds(self, number: int) -> bool:
        """Whether there is such a line that says something and is still there."""
        there = not self.unshown and 1 <= number <= len(self.lines) and bool(self.lines[number - 1].strip())
        return there and number not in self.gone | self.hidden and number not in self.ended

    def text(self) -> str:
        """The note as it shall be."""
        kept = [self.ended.get(n, line) for n, line in enumerate(self.lines, start=1) if n not in self.gone]
        for other in self.others:
            more = [other.ended.get(n, line) for n, line in enumerate(other.lines, start=1) if n not in other.gone]
            more = [_without_link(line, self.title) for line in more if not line.startswith("#")]
            kept += [line for line in more if line.strip()]
        while kept and not kept[-1].strip():
            kept.pop()
        if self.new and kept and not kept[-1].lstrip().startswith(("-", "*", "+")):
            kept.append("")
        return "\n".join([*kept, *self.new]).strip("\n")


def _without_link(line: str, title: str) -> str:
    """A line that comes into the note `title`: “see” that note goes, and any other link to it is only its words."""
    file = re.escape(quote(title)) + "|" + re.escape(title)
    link = rf"(?:\[(?P<a>[^\]]*)\]\(<?(?:{file})\.md>?\)|\[\[(?P<b>{re.escape(title)})\]\])"
    told = r"(?:, (?:where|wo) [^.\n]*\b(?:noted|written|listed|kept|steht|stehen|notiert)"
    told += r"| (?:for|für) [^.\n\dA-ZÄÖÜ]*)?"  # with a name or a number in it, it says something of its own
    line = re.sub(rf"\s*\b(?:See|Siehe|Related|Verwandt)(?: also| auch)?:? {link}{told}(?:\.|\s*$)", "", line)
    line = re.sub(link, lambda found: found["a"] or found["b"] or "", line)
    return line if line.strip(" -*+") else ""


def sheets_for(
    book: "NoteBook", profiles: Profiles, session: str, things: Sequence[Thing], since: float
) -> list[Sheet]:
    """The notes the night looks at: those near the things of the day, and those written since the last one."""
    found = [_own_page(book, profiles, session)]
    with book.looking() as look:
        near = list[Indexed]()
        for thing in things:
            near += [hit.note for hit in look.search(words_of(f"{thing.about} {thing.text}"), limit=_NEAR)[1]]
        fresh = [n for n in look.all() if n.by.heinzel == session and n.at.timestamp() > since and _may(n, book)]
        for note in fresh[:MOST_NOTES]:
            near += [note, *(hit.note for hit in look.search(words_of(note.title), limit=_NEAR + 1)[1])]
        room = MOST_LETTERS
        for note in {each.id: each for each in near if _may(each, book)}.values():
            opened = book.opened(note)
            if len(found) > MOST_NOTES or len(opened.text) > _LONG or len(opened.text) > room:
                continue
            room -= len(opened.text)
            found.append(
                Sheet(
                    _handle(len(found)),
                    note.title,
                    opened.text.splitlines(),
                    opened,
                    ours=note.by.heinzel == session,
                    linked=_is_linked(look, note),
                )
            )
    return found


def _own_page(book: "NoteBook", profiles: Profiles, session: str) -> Sheet:
    """“What I learned”. When something private or a stranger's went onto the page, only what nights wrote is seen."""
    lines, page = profiles.section(session, LEARNED).splitlines(), profiles.of(session)
    if page is None or not page.marked:
        return Sheet(PAGE, LEARNED, lines)
    by_nights = written_by_nights(book.kernel.resolve(SessionCrud).repository.control_read(session).events)
    hidden = frozenset(n for n, line in enumerate(lines, start=1) if key_of_line(line) not in by_nights)
    return Sheet(PAGE, LEARNED, lines, hidden=hidden)


def _may(note: Indexed, book: "NoteBook") -> bool:
    """Whether a night may touch it: a plain note of this workspace that repeats nothing private and no stranger."""
    return note.workspace == book.folder.own and note.kind == "Note" and not note.about and note.mark == NO_MARK


def in_the_way(book: "NoteBook", things: Sequence[Thing]) -> list[Thing]:
    """The things a marked note is about: the night may not tidy that one, and a second one beside it helps nobody.

    hz looks by itself, for the AI never sees such a note. What was said stays in the talk.
    """
    found = list[Thing]()
    with book.looking() as look:
        for thing in things:
            about = {folded(word) for word in words_of(thing.about)}
            for hit in look.search(words_of(f"{thing.about} {thing.text}"), limit=_NEAR)[1]:
                note = hit.note
                if note.workspace != book.folder.own or note.kind != "Note" or note.mark == NO_MARK:
                    continue
                text = folded(f"{note.title} {book.opened(note).text}")
                if about and all(word in text for word in about):
                    found.append(thing)
                    break
    return found


def _is_linked(look: "Look", note: Indexed) -> bool:
    return bool(look.linked_from(note))


def _handle(number: int) -> str:
    return f"N{number}"


@dataclass(frozen=True, slots=True)
class New:
    """A sentence for a note that is not there yet."""

    thing: Thing
    line: str
    places: list[str]


@dataclass
class Plan:
    """What a night is about to write."""

    sheets: list[Sheet]
    made: list[New] = field(default_factory=list[New])
    known: int = 0
    stood: list[str] = field(default_factory=list[str])
    """Lines of this night that stand on its page already: one that was cut off wrote them and could not say so."""

    @property
    def by_handle(self) -> dict[str, Sheet]:
        """The notes by the names the AI has for them."""
        return {sheet.handle: sheet for sheet in self.sheets}


def plan(things: Sequence[Thing], said: Sorted, sheets: list[Sheet], day: Day, name: str) -> Plan:
    """What becomes of each thing and of each note. An answer that names nothing real is left out, never guessed."""
    done = Plan(sheets)
    _join(said, done.by_handle)
    _take_out(said, done.by_handle)
    where = {placed.thing: placed for placed in reversed(said.placed)}
    for number, thing in enumerate(things, start=1):
        entry = _newest(thing, day)
        if entry is None:
            continue
        new = New(thing, as_line(thing.text, name, entry), day.named(thing.places))
        if done.by_handle[PAGE].has(new.line):
            done.stood.append(new.line)
        if done.stood[-1:] == [new.line] or any(is_known(thing.text, sheet.seen()) for sheet in sheets):
            done.known += 1
            continue
        _place(new, where.get(number, Placed(thing=number, do="new")), done, entry.at)
    return done


def _newest(thing: Thing, day: Day) -> Entry | None:
    entries = [entry for place in thing.places if (entry := day.at(place)) is not None]
    said = [entry for entry in entries if entry.who == "person"] or entries
    return max(said, key=lambda entry: entry.place, default=None)


def _place(new: New, placed: Placed, done: Plan, at: datetime) -> None:
    """Put one sentence where the AI says it goes, if hz may write there; else into a note of its own."""
    sheet, lesson = done.by_handle.get(placed.note), new.thing.kind == "lesson"
    if lesson:
        page = done.by_handle[PAGE]
        if sheet is not page and len(page.lines) + len(page.new) < MOST_LEARNED:
            sheet, placed = page, placed.model_copy(update={"do": "add"})
        elif sheet is page and placed.do == "new":
            placed = placed.model_copy(update={"do": "add"})
    if placed.do == "known" and sheet is not None and sheet.holds(placed.line):
        if not says_other_numbers(sheet.lines[placed.line - 1], new.thing.text):
            done.known += 1
            return
        placed = placed.model_copy(update={"do": "replace"})  # “12 euros” does not say “15 euros”, whatever the AI says
    if sheet is None or not sheet.ours or placed.do == "new" or (sheet.handle == PAGE and not lesson):
        done.made.append(new)
        return
    _write_in(new, placed, sheet, done, at)


def _write_in(new: New, placed: Placed, its: Sheet, done: Plan, at: datetime) -> None:
    """Put it into the note where the old line stands, or into the one that takes that note in."""
    sheet, what, line = its, "beside", ""
    while sheet.into is not None:
        sheet = sheet.into
    if placed.do == "replace" and its.holds(placed.line):
        line = its.lines[placed.line - 1]
        said = line if sheet is its else _without_link(line, sheet.title)
        what = change_of(said, new.thing.text, placed.was, placed.now)
    if what == "known":
        done.known += 1
        return
    if what == "ended":
        its.ended[placed.line] = ended_part(line, placed.was, at)
    elif what == "reworded":
        its.gone.add(placed.line)
    if what == "beside":
        sheet.did.append(f"added “{new.thing.text}”")
    else:
        sheet.did.append(f"changed “{bare(line)}” to “{new.thing.text}”")
        sheet.kind = "joined" if sheet.others else "changed"
    sheet.new.append(new.line)
    sheet.places += new.places


def _join(said: Sorted, by_handle: dict[str, Sheet]) -> None:
    """Notes about one subject become one: the one with the shortest title, for it says the most."""
    groups = dict[str, list[Sheet]]()
    for about in said.subjects:
        sheet = by_handle.get(about.note)
        if sheet is not None and sheet.handle != PAGE and sheet.ours and about.subject.strip():
            group = groups.setdefault(folded(about.subject.strip()), [])
            if all(sheet not in each for each in groups.values()):
                group.append(sheet)
    for group in groups.values():
        into = min(group, key=lambda sheet: (not sheet.linked, len(sheet.title)), default=None)
        if into is None:
            continue
        room = _LONG - len(into.text())
        for other in group:
            if other is into or other.linked or len(other.text()) > room:
                continue
            room -= len(other.text())
            other.into, into.kind = into, "joined"
            into.others.append(other)


def _take_out(said: Sorted, by_handle: dict[str, Sheet]) -> None:
    """Of two lines that say the same, one goes, if nothing is lost with it."""
    for same in said.same:
        stays, goes = by_handle.get(same.note), by_handle.get(same.other_note)
        if stays is None or goes is None or not goes.ours or not (stays is goes or _together(stays, goes)):
            continue
        if (stays is goes and same.line == same.other_line) or not (
            stays.holds(same.line) and goes.holds(same.other_line)
        ):
            continue
        if loses_nothing(stays.lines[same.line - 1], goes.lines[same.other_line - 1]):
            goes.gone.add(same.other_line)
            if stays is goes and stays.into is None and stays.kind == "added":
                stays.did.append(f"took out a line that stood there twice: “{bare(goes.lines[same.other_line - 1])}”")


def _together(one: Sheet, other: Sheet) -> bool:
    return (one.into or one) is (other.into or other)


# Writing -------------------------------------------------------------------------------------------------------------


@dataclass
class Pen:
    """Writes a plan, one note after the other; one that fails leaves the others as they are."""

    book: "NoteBook"
    profiles: Profiles
    session: str
    name: str
    turn: str
    changes: list[DreamChange] = field(default_factory=list[DreamChange])
    failed: int = 0
    lessons: list[str] = field(default_factory=list[str])
    """The lines it wrote below “What I learned” that this night checked; what was left of an old one is none."""

    @property
    def by(self) -> NoteBy:
        """Who writes."""
        return NoteBy(heinzel=self.session, name=self.name, turn=self.turn)

    def write(self, plan: Plan) -> None:
        """Write all of it; what a night that was cut off wrote on its page counts as written by this one."""
        self.lessons += plan.stood
        for sheet in plan.sheets:
            if sheet.into is None and (sheet.did or sheet.others):
                self._try(partial(self._page if sheet.handle == PAGE else self._note, sheet))
        subjects = dict[str, list[New]]()
        for new in plan.made:
            subjects.setdefault(" ".join(words_of(new.thing.about)) or new.thing.about, []).append(new)
        for about in subjects.values():
            self._try(partial(self._new, about))

    def _try(self, write: Callable[[], None]) -> None:
        try:
            write()
        except (HeinzelError, OSError) as exc:
            self.failed += 1
            log_event(logger, "heinzel.dream.not_written", level=logging.WARNING, error=broke(exc))

    def _add(self, did: Did, line: str, note: str, places: Iterable[str], gone: Sequence[str] = ()) -> None:
        with self.book.looking() as look:
            version = self.book.open(look, note).head.version
        self.changes.append(
            DreamChange(
                number=len(self.changes) + 1,
                did=did,
                line=line,
                note=note,
                version=version,
                gone=list(gone),
                places=list(dict.fromkeys(places)),
            )
        )

    def _page(self, sheet: Sheet) -> None:
        before = list[str]()

        def make(now: str) -> str:
            before[:] = now.splitlines()
            return sheet.text() if before == sheet.lines else "\n".join([now, *sheet.new]).strip("\n")

        after = self.profiles.change_section(self.session, LEARNED, make, self.by).splitlines()
        page = self.profiles.of(self.session)
        if page is not None:
            self._add("learned", f"Learned: {'; '.join(sheet.did)}", page.note, sheet.places)
            self.changes[-1] = self.changes[-1].model_copy(update={"before": before, "after": after})
            checked = {line.strip() for line in sheet.new}
            self.lessons += [line for line in after if line.strip() in checked]

    def _note(self, sheet: Sheet) -> None:
        assert sheet.opened is not None  # noqa: S101 - only the page has no note
        note, whose = sheet.opened.note, Whose(self.by)
        if any(self._changed(each) for each in [sheet, *sheet.others]):
            self._beside(sheet)
            return
        tags = list(
            dict.fromkeys(
                [*note.tags, *(tag for o in sheet.others for tag in (o.opened.note.tags if o.opened else []))]
            )
        )
        self.book.go_on(whose, note.note, text=sheet.text(), tags=tags[:8], seen=sheet.opened.version)
        gone, titles = list[str](), list[str]()
        for other in sheet.others:
            if other.opened is not None and not self._changed(other):
                self.book.delete(whose, other.opened.note.note)
                gone.append(other.opened.note.note)
                titles.append(f"“{other.title}”")
        did = list(sheet.did)
        if gone:
            did.insert(0, f"took in {', '.join(titles)}")
        self._add(sheet.kind, f"“{note.title}”: {'; '.join(did)}", note.note, sheet.places, gone)

    def _changed(self, sheet: Sheet) -> bool:
        """Whether somebody wrote in it, or put it away, since the night has read it."""
        assert sheet.opened is not None  # noqa: S101 - only the page has no note
        with self.book.looking() as look:
            try:
                return self.book.open(look, sheet.opened.note.note).version != sheet.opened.version
            except HeinzelError:
                return True

    def _beside(self, sheet: Sheet) -> None:
        """Somebody wrote in one of these notes while the night was thinking: all stay, what is new goes beside.

        Raises:
            ChangedMeanwhileError: If there is nothing new, so that the night counts it as not done.
        """
        assert sheet.opened is not None  # noqa: S101 - only the page has no note
        if not sheet.new:
            raise ChangedMeanwhileError(sheet.opened.note)
        made = self.book.make(Whose(self.by), f"{sheet.title}, from {self.name}", "\n".join(sheet.new))
        words = "; ".join(f"“{bare(line)}”" for line in sheet.new)
        self._add("made", f"New note “{made.title}”: {words}", made.note, sheet.places)

    def _new(self, about: list[New]) -> None:
        title, text = about[0].thing.about, "\n".join(new.line for new in about)
        try:
            made = self.book.make(Whose(self.by), title, text)
        except ThereAlreadyError:  # somebody else's, or one that repeats something: it stays as it is
            made = self.book.make(Whose(self.by), f"{title}, from {self.name}", text)
        words = "; ".join(f"“{new.thing.text}”" for new in about)
        self._add("made", f"New note “{made.title}”: {words}", made.note, [p for new in about for p in new.places])
