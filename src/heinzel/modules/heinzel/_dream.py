"""Once a night a Heinzel thinks back on its day, learns, and keeps its notes small and true (ADR 0223).

Seven small steps with checks between them: is there anything new; collect the day; ask what is worth keeping; look
whether the transcript bears each sentence out; ask where it goes; write it; keep what was done, with its Undo. A step
that fails ends the night, and the next one looks at the same day again; after two such nights in a row hz waits until
the person says something new.

Nobody watches a night. So it writes only notes and the Heinzel's own “What I learned”; a change of what the Heinzel is
there for is a question to its person, one at most.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._dream_ask",
    "heinzel.modules.heinzel._dream_check",
    "heinzel.modules.heinzel._dream_day",
    "heinzel.modules.heinzel._dream_heard",
    "heinzel.modules.heinzel._dream_life",
    "heinzel.modules.heinzel._dream_lock",
    "heinzel.modules.heinzel._dream_rest",
    "heinzel.modules.heinzel._dream_write",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._other_models",
    "heinzel.modules.heinzel._session_bodies",
]

import asyncio
import hashlib
import json
import logging
import re
import secrets
from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from operator import itemgetter
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._dream_ask import (
    AFTER_THE_LOOK,
    GATHER,
    HOLD,
    LAST,
    SORT,
    Asking,
    TooDearError,
    after_the_day,
)
from heinzel.modules.heinzel._dream_check import as_line, day_words, is_agreed, why_not
from heinzel.modules.heinzel._dream_day import DREAMED, TRIES, Day, Entry, broke_off, day_of
from heinzel.modules.heinzel._dream_heard import LESSONS, key_of_line
from heinzel.modules.heinzel._dream_life import (
    LifeLine,
    by_a_person,
    days_told,
    for_a_turn,
    for_the_page,
    life_between,
    life_of,
    life_told,
    made_by,
)
from heinzel.modules.heinzel._dream_lock import one_night
from heinzel.modules.heinzel._dream_models import (
    MOST_DAYS,
    DreamChange,
    DreamDay,
    DreamNight,
    Gathered,
    HeinzelLife,
    Held,
    LifeEntry,
    LifeMaker,
    Sorted,
    Thing,
)
from heinzel.modules.heinzel._dream_rest import QUIET, switched_on
from heinzel.modules.heinzel._dream_write import PAGE, Pen, Sheet, in_the_way, plan, sheets_for
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import limit_of
from heinzel.modules.heinzel._move_marks import not_elsewhere
from heinzel.modules.heinzel._note_book import NoteBook, ThereAlreadyError
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._note_profile import LEARNED, Profiles
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._other_models import HeinzelRole
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, history_cursor_before, is_retired
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._own_standing import StandingWake
    from heinzel.modules.heinzel._user_chat import UserChatService

logger = logging.getLogger(__name__)

FIRST_HOUR: Final = 3
HOURS: Final = 4
"""A night is at three, or at four, five or six if somebody writes then."""
CONTRACT: Final = 4_000


def when_it_dreams(crud: SessionCrud, session: str, now: datetime | None = None) -> OwnWhen:
    """Its time tonight: past three, and an hour later as long as somebody writes shortly before.

    Not all Heinzels at once: the minute comes from the Heinzel's id. The schedule asks for it each minute, so by day,
    when nothing can move it, the talk is not read. A night that was moved and is over is not due again then: the
    schedule remembers that it began, which is later than three.
    """
    minute = 5 + int(hashlib.sha256(session.encode()).hexdigest(), 16) % 50
    now = (now or datetime.now(UTC)).astimezone()
    if not FIRST_HOUR <= now.hour < FIRST_HOUR + HOURS:
        return OwnWhen(times=[f"{FIRST_HOUR:02}:{minute:02}"])
    events = crud.repository.control_read(session).events
    said = [event.ts for event in events[-400:] if by_a_person(event)]
    first = now.replace(hour=FIRST_HOUR, minute=minute, second=0, microsecond=0)
    hours = [first + timedelta(hours=later) for later in range(HOURS)]
    quiet = (at for at in hours if not any(at - QUIET <= ts <= at for ts in said))
    return OwnWhen(times=[f"{next(quiet, hours[-1]):%H:%M}"])


def somebody_writes(crud: SessionCrud, session: str, now: datetime) -> bool:
    """Whether its person wrote just now. A night that was missed, for the Mac slept, does not come into a talk."""
    events = crud.repository.control_read(session).events[-400:]
    return any(now - QUIET <= event.ts for event in events if by_a_person(event))


def dream(wake: "StandingWake") -> JsonValue:
    """One night, in the background service's child; answers with a few words for its log."""
    night = Night(wake.kernel, wake.crud, wake.chat, wake.session).run()
    return "nothing happened, no dream" if night is None else {"night": night.night, "changes": len(night.changes)}


_DIARIES: Final = 20
"""How many notes may have the title of its diary before a night goes without."""


@dataclass
class Night:
    """One night of one Heinzel."""

    kernel: "Kernel"
    crud: SessionCrud
    chat: "UserChatService"
    session: str
    turn: str = field(default_factory=lambda: f"interactive-{secrets.token_hex(32)}")
    night: str = field(default_factory=lambda: f"night-{secrets.token_hex(12)}")
    refused: int = field(default=0, init=False)
    _blocked: int = field(default=0, init=False)
    _unchecked: int = field(default=0, init=False)
    """Sentences there was no money left to check."""
    _broken: int = field(default=0, init=False)
    """How many nights have broken off over the same talk before this one."""
    _pages: Profiles | None = field(default=None, init=False)

    def run(self) -> DreamNight | None:
        """Dream; None when there is nothing to dream about or nothing may be spent today."""
        self.still()
        with at_work(self.crud, self.session), one_night(self.kernel, self.session):
            self.still()  # it may have moved away right before
            return self._dreamed()

    def _dreamed(self) -> DreamNight | None:
        events = self.crud.repository.control_read(self.session).events
        day = day_of(self.crud, self.session, events)
        if day.is_empty or limit_of(self.crud, self.session).until is not None:
            return None
        self._broken = broke_off(events)
        if self._broken >= TRIES and self.chat.current.context().authentication == "daemon":
            return None  # the same talk would only cost the same again; a person's press is another matter
        since = max((event.ts.timestamp() for event in events if event.kind == DREAMED), default=0.0)
        asking = Asking(self.chat, self.session, self.night, self.still)
        pen: Pen | None = None
        days, problem = list[DreamDay](), ""
        try:
            profiles = self._pages = Profiles(self.kernel)
            pen = Pen(NoteBook(self.kernel), profiles, self.session, self._name(), self.turn)
            agreed = self._agreed()
            day = _what_fits(asking, day, len(json.dumps(agreed, ensure_ascii=False)))
            things, days = asyncio.run(self._gathered(asking, day, agreed))
            rules = [thing for thing in things if thing.kind == "rule"]
            rest = [thing for thing in things if thing.kind != "rule"]
            blocked = in_the_way(pen.book, [thing for thing in rest if thing.kind != "lesson"])
            self._blocked = len(blocked)
            rest = [thing for thing in rest if thing not in blocked]
            sheets = sheets_for(pen.book, profiles, self.session, rest, since)
            sorted_ = self._sorted(asking, rest, sheets)
            self.still()  # the AI took its time: it may be retired by now
            pen.write(plan(rest, sorted_, sheets, day, pen.name))
            self._ask_for(rules, day, pen)
            if pen.changes:
                self._diary(pen, days, day)
            if self._unchecked:
                problem = "To check all of it would cost more than a night may"
        except Exception as exc:  # noqa: BLE001 - a night that breaks off says so, and the next one does it again
            problem = str(exc) if isinstance(exc, HeinzelError) else "Something went wrong; the log has more"
            log_event(logger, "heinzel.dream.broke_off", level=logging.WARNING, error=broke(exc))
        return self._keep(day, pen, days, problem, asking)

    @staticmethod
    def _sorted(asking: Asking, things: list[Thing], sheets: list[Sheet]) -> Sorted:
        """Where each thing goes, asked with as many of the notes as there is room for; the others leave `sheets`."""
        if len(sheets) == 1 and not (things and sheets[0].lines):
            return Sorted()
        shown = list[JsonValue]()
        data: dict[str, JsonValue] = {
            "things": [
                {"number": n, "kind": each.kind, "about": each.about, "text": each.text}
                for n, each in enumerate(things, start=1)
            ],
            "notes": shown,
        }
        for sheet in list(sheets):
            shown.append(sheet.shown())
            if asking.has_room(SORT, data, LAST):
                continue
            shown.pop()
            if sheet.handle == PAGE:
                sheet.unshown = True  # hz itself still compares with its lines
            else:
                sheets.remove(sheet)
        return asyncio.run(asking.ask(SORT, data, Sorted, LAST)) if shown else Sorted()

    def still(self) -> None:
        """Whether this night may go on: for the owner alone, by the background service or by a person's press.

        Raises:
            HeinzelError: If somebody else asks, the Heinzel is retired, or its person switched dreaming off.
        """
        context = self.chat.current.context()
        if context.authentication != "daemon":
            self.chat.person()
        elif context.principal != self.chat.current.owner():
            msg = "Only the background service lets a Heinzel dream by itself"
            raise HeinzelError(msg)
        elif not switched_on():
            msg = "Dreaming is switched off in Settings"
            raise HeinzelError(msg)
        if is_retired(self.crud.repository.control_read(self.session).events):
            msg = "This Heinzel is retired"
            raise HeinzelError(msg)

    def _name(self) -> str:
        return self.crud.snapshot(self.session, limit=1).name

    def _heinzels(self) -> list[JsonValue]:
        """The names of all Heinzels, so that none is taken for a person; without those that may repeat data."""
        others = Others(JobJournal(self.crud), self.session, hears_all=False)
        return [self._name(), *(name for each in others.living() if (name := others.heard_name(each)) != LEFT_OUT)]

    def _agreed(self) -> str:
        """What it is there for, unless that was written after it had read something."""
        hidden = ("", "role") in withheld(self.crud, self.session)
        return "" if hidden else JobJournal(self.crud).standing(self.session).role

    async def _gathered(self, asking: Asking, day: Day, agreed: str) -> tuple[list[Thing], list[DreamDay]]:
        """What of the day counts: asked for, looked up by hz, and held against its sources once more."""
        shown: dict[str, JsonValue] = {"day": [_shown(entry) for entry in day.entries]}
        if agreed:
            shown["agreed"] = agreed
        need = after_the_day(sum(len(entry.text) for entry in day.entries))
        found = await asking.ask(GATHER, shown, Gathered, need)
        read, crooked = found.read()
        days, no_days = found.read_days()
        self.refused += crooked + no_days
        things = [thing for each in read if self._counts(thing := _from_the_person(each, day), day)]
        dated = [(on, each) for each in days if (on := _date_of(each, day)) is not None and self._counts(each, day)]
        days = [each for _, each in sorted(dated, key=itemgetter(0))[-MOST_DAYS:]]
        names = self._heinzels()
        while asked := _to_check(names, things, days, day):
            if len(things) + len(days) == 1 or asking.has_room(HOLD, asked, AFTER_THE_LOOK):
                break
            longest = max([*things, *days], key=lambda each: sum(len(entry.text) for entry in _sources(each, day)))
            its = days if any(each is longest for each in days) else things
            its[:] = [each for each in its if each is not longest]
            self._unchecked += 1
        if asked is None:
            return [], []
        said = await asking.ask(HOLD, asked, Held, AFTER_THE_LOOK)
        wrong = {each.number for each in said.wrong}
        for n, each in enumerate([*things, *days], start=1):
            if n in wrong:
                self.refused += 1
                log_event(logger, "heinzel.dream.refused", kind_of_thing=each.kind, why="the second look")
        told = dict[date, DreamDay]()
        for n, each in enumerate(days, start=len(things) + 1):
            if n not in wrong and (on := _date_of(each, day)) is not None:
                told.setdefault(on, DreamDay(day=on, text=each.text, places=day.named(each.places)))
        return [thing for n, thing in enumerate(things, start=1) if n not in wrong], [told[on] for on in sorted(told)]

    def _counts(self, thing: Thing, day: Day) -> bool:
        why = why_not(thing, day)
        if why is not None:
            self.refused += 1
            log_event(logger, "heinzel.dream.refused", kind_of_thing=thing.kind, why=why.split(" said ")[0])
        return why is None

    def _ask_for(self, rules: Sequence[Thing], day: Day, pen: Pen) -> None:
        """At most one change of what the Heinzel is there for, on a card: nobody watches a night (ADR 0198)."""
        journal = JobJournal(self.crud)
        for rule in rules:
            now = journal.standing(self.session).role
            new = f"{now.rstrip()}\n{rule.text}".strip()
            if is_agreed(rule.text, now) or len(new) > CONTRACT:
                continue
            entry = next(entry for place in rule.places if (entry := day.at(place)) is not None)
            why = f"You said so on {day_words(entry.at)}."
            try:
                journal.ask(self.session, HeinzelRole(words=new), by="heinzel", why=why)
            except HeinzelError as exc:
                log_event(logger, "heinzel.dream.not_asked", level=logging.INFO, error=broke(exc))
                continue
            line = f"Asks you: shall “{rule.text}” hold from now on?"
            pen.changes.append(
                DreamChange(number=len(pen.changes) + 1, did="asked", line=line, places=day.named(rule.places))
            )
            return

    def _diary(self, pen: Pen, days: list[DreamDay], day: Day) -> None:
        """One line for each day; without a sentence that counts, what the night did. A note for each month."""
        last = day.entries[-1]
        lines = [(each.day, f"- {_words(each.day)}: {each.text} ({pen.name}, {each.places[0]})") for each in days]
        did = as_line(f"{day_words(last.at)}: {in_one_line(pen.changes)}", pen.name, last)
        months = dict[str, list[str]]()
        for on, line in lines or [(last.at.astimezone().date(), did)]:
            months.setdefault(f"Diary of {pen.name}, {on:%B %Y}", []).append(line)
        for title, its in months.items():
            self._into_diary(pen, title, "\n".join(its), {entry.where for entry in day.entries})

    def _into_diary(self, pen: Pen, title: str, text: str, read: set[str]) -> None:
        """Into its own diary. A note of that title may be the person's, or of another Heinzel that had this name.

        A line from one of the places this night has `read` is of a night that was cut off: only such a one leaves them
        to the next. The line of this night, which knows all of that day, takes its place, however the AI words it now.
        """
        for number in range(1, _DIARIES + 1):
            try:
                pen.book.make(Whose(pen.by), title if number == 1 else f"{title}, {number}", text, kind="Diary")
            except ThereAlreadyError as exc:
                first = next(iter(pen.book.versions.all(exc.note.note)), None)
                if exc.note.kind != "Diary" or first is None or first.by.heinzel != self.session:
                    continue
                with pen.book.looking() as look:  # a night that was cut off after this looks at the same day again
                    now = pen.book.open(look, exc.note.note)
                there, new = now.text.splitlines(), {_day_of_line(line): line for line in text.splitlines()}
                if exc.note.by.heinzel == self.session:  # in what the person wrote there since, nothing is replaced
                    again = {n: _day_of_line(line) for n, line in enumerate(there) if _place_of_line(line) in read}
                    there = [new.pop(again[n], line) if n in again else line for n, line in enumerate(there)]
                there += [line for line in new.values() if line not in there]
                if there != now.text.splitlines():
                    pen.book.go_on(Whose(pen.by), exc.note.note, text="\n".join(there), seen=now.version)
            return

    def _life(self, days: list[DreamDay], pages: Profiles | None) -> list[str]:
        """Make its life so far anew from the record and put it on its page; what a turn hears of it.

        It is the last thing of a night, and nothing the night did is lost when it can't be done.
        """
        try:
            lines = _lines_of_life(self.crud, self.session, days)
            if pages is not None:
                pages.lived(self.session, "\n".join(f"- {line}" for line in for_the_page(lines)))
            return for_a_turn(lines)
        except Exception as exc:  # noqa: BLE001 - as said above; the log has the reason
            log_event(logger, "heinzel.dream.no_life", level=logging.WARNING, error=broke(exc))
            return life_told(self.crud, self.session, self.crud.repository.control_read(self.session).events)

    def _keep(self, day: Day, pen: Pen | None, days: list[DreamDay], problem: str, asking: Asking) -> DreamNight:
        changes = pen.changes if pen is not None else []
        failed = bool(problem) and not changes
        days = [] if failed else days  # the next night looks at them again
        life = self._life(days, self._pages)
        night = DreamNight(
            night=self.night,
            at=datetime.now(UTC),
            line=in_one_line(changes, problem, again=self._broken + 1 < TRIES),
            day=days[-1].text if days else "",
            days=days,
            life=life,
            changes=changes,
            looked_at=len(day.entries),
            left_out=day.left_out,
            too_much=day.too_much,
            in_the_way=self._blocked,
            refused=self.refused,
            requests=asking.requests,
            cost_usd=asking.cost,
            problem=problem,
        )
        lessons = [key_of_line(line) for line in pen.lessons] if pen is not None else []
        with self.crud.repository.control_writer(self.session) as writer:
            body = immutable_body(writer, "dream", night.model_dump(mode="json"), control=True)
            data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "until": day.until, "cost_usd": asking.cost}
            data["life"] = bool(life)
            data[LESSONS] = list[JsonValue](lessons)
            writer.append(DREAMED, key=self.night, turn=self.turn, data=data | ({"failed": True} if failed else {}))
        return night


def _shown(entry: Entry) -> dict[str, JsonValue]:
    when = f"{entry.at.astimezone():%A %Y-%m-%d %H:%M}"
    return {"place": entry.place, "when": when, "who": entry.who, "text": entry.text}


def _what_fits(asking: Asking, day: Day, beside: int) -> Day:
    """The newest part of the day that the whole night has room for, with `beside` more letters in its first question.

    Raises:
        TooDearError: If that is nothing the person said, so that nothing is asked.
    """
    sizes = [len(json.dumps(_shown(entry), ensure_ascii=False)) + 2 for entry in day.entries]

    def fits(first: int) -> int:
        letters = sum(sizes[first:])
        return int(asking.fits(len(GATHER) + beside + 40 + letters, after_the_day(letters)))

    first = bisect_left(range(len(sizes)), 1, key=fits)
    kept = replace(day, entries=day.entries[first:], too_much=day.too_much + first)
    if first and kept.is_empty:
        msg = "With this AI even the last messages would cost more than a night may"
        raise TooDearError(msg)
    return kept


def _sources(thing: Thing, day: Day) -> list[Entry]:
    return [entry for place in thing.places if (entry := day.at(place)) is not None]


def _to_check(
    names: list[JsonValue], things: Sequence[Thing], days: Sequence[Thing], day: Day
) -> dict[str, JsonValue] | None:
    """What the second look is asked: each sentence, now only next to its sources; None without any."""
    sentences: list[JsonValue] = [
        {
            "number": n,
            "for": "note" if n <= len(things) else "diary",
            "text": thing.text,
            "sources": [
                {"who": e.who, "when": f"{e.at.astimezone():%A %Y-%m-%d}", "said": e.text} for e in _sources(thing, day)
            ],
        }
        for n, thing in enumerate([*things, *days], start=1)
    ]
    return {"heinzels": names, "sentences": sentences} if sentences else None


def _day_of_line(line: str) -> str:
    """The day a line of the diary is about, as it begins."""
    return line.split(": ", 1)[0].strip()


def _place_of_line(line: str) -> str:
    """The place a line of the diary is from, as it ends."""
    found = re.search(r", (\S+)\)$", line.rstrip())
    return found[1] if found is not None else ""


def _from_the_person(thing: Thing, day: Day) -> Thing:
    """A rule stands on the person's words alone, so an answer the AI names beside them is no source of it."""
    if thing.kind != "rule":
        return thing
    said = [place for place in thing.places if (entry := day.at(place)) is not None and entry.who == "person"]
    return thing.model_copy(update={"places": said}) if said else thing


def _date_of(sentence: Thing, day: Day) -> date | None:
    """The one day all places of this sentence are of; None when they are of several."""
    of = {entry.at.astimezone().date() for place in sentence.places if (entry := day.at(place)) is not None}
    return of.pop() if len(of) == 1 else None


def _words(on: date) -> str:
    return f"{on.day} {on:%B %Y}"


_WORDS: Final = {
    "made": ("new note", "new notes"),
    "added": ("note with something new", "notes with something new"),
    "changed": ("note put right", "notes put right"),
    "joined": ("note joined from several", "notes joined from several"),
    "learned": ("lesson", "lessons"),
    "asked": ("question to you", "questions to you"),
}


def in_one_line(changes: Sequence[DreamChange], problem: str = "", *, again: bool = True) -> str:
    """The night for the person, in one line; `again`: the next night looks at the same day by itself."""
    if problem and not changes:
        then = "The next one looks at the same day again" if again else "It looks again once you have written to it"
        return f"Last night broke off: {problem}. {then}."
    if not changes:
        return "Thought back on its day and found nothing worth keeping."
    counted = Counter(change.did for change in changes)
    parts = [f"{n} {_WORDS[did][n > 1]}" for did, n in counted.items()]
    line = f"Thought back on its day: {', '.join(parts)}."
    return f"{line} Then it broke off, so some of that day may be missing: {problem}." if problem else line


def nights(crud: SessionCrud, session: str, limit: int = 7) -> list[DreamNight]:
    """The last nights, the newest first, each as it stands now: what was taken back says so."""
    events = crud.repository.control_read(session).events
    undone = {(e.data.get("night"), e.data.get("number")) for e in events if e.kind == UNDONE}
    found = list[DreamNight]()
    for event in [e for e in reversed(events) if e.kind == DREAMED][:limit]:
        night = DreamNight.model_validate(crud.read_body(session, event))
        changes = [c.model_copy(update={"undone": (night.night, c.number) in undone}) for c in night.changes]
        found.append(night.model_copy(update={"changes": changes}))
    return found


def _taken_back(now: str, change: DreamChange) -> str:
    """The lessons without what the night wrote, and with what it changed; what came since stays."""
    lines = now.splitlines()
    if lines == change.after:
        return "\n".join(change.before)
    kept = [line for line in lines if line in change.before or line not in change.after]
    return "\n".join([*(line for line in change.before if line not in change.after), *kept])


def _undo_note(book: NoteBook, note: str, change: DreamChange) -> None:
    whose = Whose(NoteBy())
    with book.looking() as look:
        now = book.open(look, note)
    if now.head.version != change.version:
        msg = f"“{now.note.title}” was changed since; look at the note and take back there what you don't want"
        raise HeinzelError(msg)
    for gone in change.gone:
        book.bring_back(whose, gone)
    book.undo(whose, note)


def _lines_of_life(crud: SessionCrud, session: str, more: Sequence[DreamDay] = ()) -> list[LifeLine]:
    events = crud.repository.control_read(session).events
    return life_of(crud, session, events, [*days_told(crud, session, events), *more], datetime.now(UTC))


def life_now(crud: SessionCrud, session: str, first: date | None = None, last: date | None = None) -> HeinzelLife:
    """Its life for its page, or one part of it from nearer, with a way into the chat for each line from there."""
    journal = crud.repository.control_read(session)
    if first is None and last is None:
        lines = for_the_page(_lines_of_life(crud, session))
    else:
        _, lines = life_between(crud, session, journal.events, first, last, datetime.now(UTC))
    high, seal = len(journal.events), journal.hashes[-1] if journal.hashes else None

    def cursor(where: str) -> str | None:
        seq = where.removeprefix("p")
        return history_cursor_before(crud, session, int(seq), high, seal) if where != seq and seal else None

    entries = [
        LifeEntry(
            first=line.first,
            last=line.last,
            text=line.text,
            kind=line.kind,
            source=line.where,
            cursor=cursor(line.where),
        )
        for line in lines
    ]
    maker = made_by(crud, session)
    return HeinzelLife(
        session_id=session,
        made_at=journal.events[0].ts if journal.events else None,
        made_by=LifeMaker(session_id=maker[0], name=maker[1]) if maker is not None else None,
        entries=entries,
    )


UNDONE: Final = "dream.undone"
"""Somebody took back one change of a night."""


def undo(kernel: "Kernel", crud: SessionCrud, session: str, night: str, number: int) -> DreamNight:
    """Take back one change of a night; what somebody wrote after it stays.

    Raises:
        HeinzelError: If there is no such change, or the note was changed since.
    """
    found = next((each for each in nights(crud, session, limit=400) if each.night == night), None)
    change = next((each for each in found.changes if each.number == number), None) if found is not None else None
    if found is None or change is None or change.note is None:
        msg = "There is no such change to take back"
        raise HeinzelError(msg)
    if change.undone:
        return found
    not_elsewhere(crud.repository.control_read(session).events)
    if change.did == "learned":
        Profiles(kernel).change_section(session, LEARNED, lambda now: _taken_back(now, change), NoteBy())
    else:
        _undo_note(NoteBook(kernel), change.note, change)
    with crud.repository.control_writer(session) as writer:
        writer.append(UNDONE, data={"night": night, "number": number, "owner": crud.repository.principal_id})
    return next(each for each in nights(crud, session, limit=400) if each.night == night)
