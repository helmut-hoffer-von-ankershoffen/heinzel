"""A Heinzel looks up what it did, here and in its person's calendar and Drive, by day and time (ADR 0259).

The record is the one its person sees under Done (ADR 0242). That one stays closed to a Heinzel, for a call may hold
private data. This tool tells a name only of what was done while nothing private and nobody else's words were in the
turn. Of all else it tells the kind, the time and how it ended. It never tells what went into a call or came back, so
the turn that asks takes on no mark. Where hz can't tell what a turn had read, the name is left out.

It only reads. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._done_work",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._note_did",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_records",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._transcript_tools",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_talk",
    "heinzel.modules.heinzel._two_places",
]

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, override

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger, turns_that_read
from heinzel.modules.heinzel._done_answers import short
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_work import state_of
from heinzel.modules.heinzel._hands_journal import DID, SUGGESTED, HandsJournal
from heinzel.modules.heinzel._helper_record import at_work, helpers_in
from heinzel.modules.heinzel._job_records import ENDED, ROLE, SAVED, STARTED, outcome_of
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._note_did import MOST_NOTED, noted
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_records import OWN_SAVED
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._skill_tools import SkillTools
from heinzel.modules.heinzel._space_record import RECORDS, Page
from heinzel.modules.heinzel._transcript_tools import (
    _moment,  # pyright: ignore[reportPrivateUsage] - one way to say a time to all look-ups
)
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_talk import moment_said
from heinzel.modules.heinzel._two_places import theirs
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._hands_journal import Hand
    from heinzel.modules.heinzel._helper_record import Helper
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._space_record import Change

NAME: Final = "deeds_list"
ROOM: Final = 9_000
"""The most characters of one answer."""
MOST_FILES: Final = 2_000
"""So many changes of files are looked at in one folder, the newest."""
_NAMED: Final = 12
"""So many files that changed at the same moment are told by name."""
_NOT_WELL: Final = frozenset({"failed", "ended-by-hz", "cut-off"})
_HOW: Final = {
    "running": "still at work",
    "done": "done",
    "partly": "done only in part",
    "failed": "failed",
    "skipped": "skipped, the run before it still went on",
    "stopped": "was stopped",
    "ended-by-hz": "ended by hz, it took too long or too much",
    "cut-off": "was cut off when hz or this Mac ended",
}
_DID: Final = {"new": "wrote a new note", "changed": "changed a note", "undone": "undid a change of a note"}
_IN_THE_CALENDAR: Final = {
    "put": "put an entry into the calendar",
    "change": "moved or changed an entry in the calendar",
    "cancel": "cancelled an entry in the calendar",
}
_IN_DRIVE: Final = {
    "make": "made a file or folder in Drive",
    "change": "changed a file or folder in Drive",
    "trash": "put a file or folder of Drive into the trash",
}
_BACK: Final = "was taken back since, so it no longer stands"
_ANSWERED: Final = {
    "waits": "only suggested, it waits for your person",
    "taken": "your person took it",
    "refused": "your person said no",
    "unsure": "your person took it, and nobody knows whether the calendar has it",
}

type Kind = Literal["file", "command", "helper", "run", "note", "entry", "drive", "suggestion"]
_COUNTED: Final[dict[Kind, tuple[str, str]]] = {
    "file": ("change of a file", "changes of files"),
    "command": ("command", "commands"),
    "helper": ("sub-Heinzel", "sub-Heinzels"),
    "run": ("run of a job", "runs of jobs"),
    "note": ("change of a note", "changes of notes"),
    "entry": ("change in the calendar", "changes in the calendar"),
    "drive": ("change in Drive", "changes in Drive"),
    "suggestion": ("suggestion for the calendar", "suggestions for the calendar"),
}


@dataclass(frozen=True, slots=True)
class Deed:
    """One thing it did, as it may be told."""

    at: datetime
    """When it ended; while it goes on, when it began."""
    kind: Kind
    what: str
    """In hz's own words."""
    names: tuple[str, ...] = ()
    """Empty where the turn had read something, or hz can't tell."""
    how: str = ""
    failed: bool = False
    number: int = 1
    """How many files it was."""
    named: bool = True
    """Whether its names could be told."""

    @property
    def goes_on(self) -> bool:
        """Whether it is still at work."""
        return self.how == _HOW["running"]

    def line(self) -> str:
        """It in one line, without its day."""
        told = [f"“{short(name, 120)}”" for name in self.names[:_NAMED]]
        more = f" and {len(self.names) - _NAMED} more" if len(self.names) > _NAMED else ""
        names = f" {', '.join(told)}{more}" if told else "" if self.named else " (name left out)"
        return f"{theirs(self.at):%H:%M} {self.what}{names}{f': {self.how}' if self.how else ''}"


# What may be told by name ---------------------------------------------------------------------------------------------


def _marked(event: "SessionEvent") -> bool:
    return event.data.get("after_reading") not in {None, False}


class Clean:
    """Which turns had nothing private and nobody else's words in them; one hz doesn't know is none of them."""

    def __init__(self, crud: "SessionCrud", session: str, events: Sequence["SessionEvent"]) -> None:
        """`events`: the whole journal of this Heinzel."""
        self._crud, self._session, self._events = crud, session, events
        strangers = turns_that_heard_a_stranger(events)
        self._read = strangers | turns_that_read(events)
        self._begun = set[str]()
        runs = {interactive_turn_id(each.key): each for each in events if each.kind == STARTED and each.key}
        self._helpers: dict[str, Helper] = helpers_in(events, session)
        said = False
        for event in events:
            if event.kind == "message.replied" and (event.turn or event.key) in strangers:
                said = True  # every later answer of the chat hears this one, also one that keeps no marks
            elif event.kind == "interactive.started" and event.key:
                run = runs.get(event.key)
                if not said if run is None else self._own_words(str(run.data.get("job_id"))):
                    self._begun.add(event.key)

    @cached_property
    def _role(self) -> bool:
        return not any(each.kind == ROLE and _marked(each) for each in self._events)

    def _own_words(self, job: str) -> bool:
        """Whether a run heard only words of its job, or its own schedule, that were not written after a read."""
        if not self._role or any(_marked(e) for e in self._events if e.kind == SAVED and e.data.get("job_id") == job):
            return False
        own = OwnJournal(self._crud)
        for event in self._events:
            if event.kind == OWN_SAVED and event.data.get("entry_id") == job:
                entry = own.read(self._session, event)
                if _marked(event) or entry is None or entry.after_reading:
                    return False
        return True

    def __call__(self, turn: str) -> bool:
        """Whether what was done in this turn may be told by name; `TURN.HELPER` is one of a sub-Heinzel."""
        above, _, helper = turn.partition(".")
        if above not in self._begun or {above, turn} & self._read:
            return False
        its = self._helpers.get(helper)
        return not helper or (its is not None and not its.outside and not its.private)


# What it did ----------------------------------------------------------------------------------------------------------


class Deeds:
    """What one Heinzel did, from hz's records; nothing is written."""

    def __init__(self, kernel: "Kernel", crud: "SessionCrud", session: str) -> None:
        """`crud`: opened by the person whose Heinzel it is."""
        self._kernel, self._crud, self._session = kernel, crud, session
        self._events = crud.repository.control_read(session).events
        self._clean = Clean(crud, session, self._events)
        self._hands = Commands(kernel, crud, session) if Commands.its_owners(kernel, crud) else None
        known = [*self._hands.all(), *self._hands.old()] if self._hands is not None else []
        self._commands = {each.about.id: each for each in known}
        self.missing = list[str]()
        """What could not be looked through, in hz's words."""

    def between(self, since: datetime, until: datetime) -> list[Deed]:
        """All of it in this time, the oldest first."""
        found = [*self._ran(), *self._sent(), *self._runs(until), *self._reached_out()]
        now = datetime.now(UTC) - timedelta(minutes=1)  # what still goes on belongs to any time that ends now
        found = [each for each in found if each.at <= until and (each.at >= since or (each.goes_on and until >= now))]
        found += self._changed(since, until)
        found += self._noted(since, until)
        return sorted(found, key=lambda each: each.at)

    def _ran(self) -> Iterable[Deed]:
        for each in self._commands.values():
            about, ended = each.about, each.ended
            named = not about.lost and not about.outside and not about.read and self._clean(about.turn)
            yield Deed(
                datetime.fromtimestamp(ended.at, UTC) if ended is not None else about.started,
                "command",
                "command",
                (hidden(about.name),) if named else (),
                ended.words() if ended is not None else _HOW["running"],
                failed=state_of(ended) in _NOT_WELL,
                named=named,
            )

    def _sent(self) -> Iterable[Deed]:
        for each in helpers_in(self._events, self._session).values():
            state, turn = each.state, f"{each.turn}.{each.id}"
            if each.ended is None and not at_work(self._kernel.settings.state_dir, self._session, each.id):
                state = "cut-off"
            named = self._clean(turn)
            yield Deed(
                each.ended or each.started,
                "helper",
                "sub-Heinzel",
                (hidden(each.name),) if named else (),
                _HOW.get(state, "ended"),
                failed=state in _NOT_WELL,
                named=named,
            )

    def _runs(self, now: datetime) -> Iterable[Deed]:
        ended = {each.key: each for each in self._events if each.kind == ENDED}
        for each in self._events:
            if each.kind != STARTED or each.key is None:
                continue
            end = ended.get(each.key)
            how = outcome_of(each, end, max(now, datetime.now(UTC)))
            how = "partly" if end is not None and end.data.get("partly") else how
            named = self._clean(interactive_turn_id(each.key))
            yield Deed(
                end.ts if end is not None else each.ts,
                "run",
                "run of a job",
                (hidden(str(each.data.get("title") or "")),) if named else (),
                _HOW.get(how, "ended"),
                failed=how in _NOT_WELL,
                named=named,
            )

    def _reached_out(self) -> Iterable[Deed]:
        """What it did in the calendar and in Drive, at once or by a press on its card, and what it only suggested.

        Yields:
            Each record, whether it still stands, was taken back or waits.
        """
        hands = HandsJournal(self._crud).of(self._session)
        if len(hands) < sum(each.kind in {DID, SUGGESTED} for each in self._events):
            self.missing.append("Not all of what you did in the calendar and in Drive can be read now, so say that.")
        for hand in hands:
            kind, what, title = _of_a_hand(hand)
            named = self._clean(hand.turn)
            how = _BACK if hand.state == "undone" else _ANSWERED.get(hand.state, "")
            yield Deed(hand.at, kind, what, (hidden(title),) if named else (), how, named=named)

    def _changed(self, since: datetime, until: datetime) -> Iterable[Deed]:
        """The files; those that changed at one moment are one deed.

        Yields:
            Each such moment, by folder and by what may be told of it.
        """
        hands = self._hands
        if hands is None or not (self._kernel.settings.state_dir / RECORDS).is_dir():
            return
        lines = MadeThings(self._crud, self._session).lines(events=self._events)
        made = {(each.line.folder, each.line.number): turn for turn, its in lines.items() for each in its}
        together = dict[tuple[float, str, str, bool, bool], list[str]]()
        for folder in dict.fromkeys(
            ["", *(each.about.given for each in self._commands.values()), *(f for f, _ in made)]
        ):
            wanted = Page(MOST_FILES, self._session, before=(until.timestamp(), 1 << 62))
            try:
                changes = hands.record(Path(folder) if folder else None).page(wanted)
            except HeinzelError:
                self.missing.append("The list of files can't be read now, so say that you don't know that part.")
                continue
            if len(changes) == MOST_FILES and changes[-1].at >= since.timestamp():
                self.missing.append(f"Of files hz looked at the newest {MOST_FILES} changes only.")
            for change in changes:
                if change.at < since.timestamp():
                    break
                alone = all(by.session == self._session for by in change.whose)
                named = alone and not change.outside and self._all_clean(change, made.get((folder, change.number), ""))
                key = (change.at, folder, change.what, alone, named)
                together.setdefault(key, []).append(hidden(change.path))
        for (at, folder, what, alone, named), paths in together.items():
            files = "a file" if len(paths) == 1 else f"{len(paths)} files"
            yield Deed(
                datetime.fromtimestamp(at, UTC),
                "file",
                f"{what} {files}{f' in {hidden(Path(folder).name) if folder else FILES}' if named else ''}",
                tuple(sorted(paths)) if named else (),
                "" if alone else "another Heinzel worked there at the same time, so hz can't tell whose it is",
                number=len(paths),
                named=named,
            )

    def _all_clean(self, change: "Change", turn: str) -> bool:
        """Whether each command that may have done it was one of a turn that had read nothing."""
        for by in change.whose:
            known = self._commands.get(by.command)
            if known is not None and (known.about.lost or known.about.outside or known.about.read):
                return False
            if not self._clean(known.about.turn if known is not None else "" if by.command else turn):
                return False
        return bool(change.whose)

    def _noted(self, since: datetime, until: datetime) -> Iterable[Deed]:
        try:
            found = noted(self._kernel, self._session, since, until, hears_all=False)
        except (HeinzelError, OSError, ValueError):
            self.missing.append("The notes can't be read now, so say that you don't know that part.")
            return
        if len(found) == MOST_NOTED:
            self.missing.append(f"Of notes hz looked at the newest {MOST_NOTED} changes only.")
        for each in found:
            named = bool(each.title) and not each.private and not each.strangers and self._clean(each.turn)
            what = _DID.get(each.did, "deleted a note")
            yield Deed(each.at, "note", what, (hidden(each.title),) if named else (), named=named)


def _of_a_hand(hand: "Hand") -> tuple[Kind, str, str]:
    """Which kind of deed it is, how it is said, and the title; hz's own line is not told, for it quotes."""
    if hand.suggested is not None:
        moves = "suggested another time for an entry" if hand.suggested.event else "suggested a new entry"
        return "suggestion", moves, hand.suggested.entry.title
    if hand.file is not None:
        return "drive", _IN_DRIVE[hand.file.did], hand.file.after.title
    done = hand.done
    entry = (done.after or done.before) if done is not None else None
    said = _IN_THE_CALENDAR.get(done.did, "changed the calendar") if done is not None else "changed the calendar"
    return "entry", said, entry.title if entry is not None else ""


# For the Heinzel ------------------------------------------------------------------------------------------------------


class _Asked(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first: str = Field(default="", alias="from", max_length=40)
    last: str = Field(default="", alias="to", max_length=40)
    failed: bool = False


class DeedsTool:
    """The tool; it tells of its own Heinzel alone."""

    def __init__(self, kernel: "Kernel", crud: "SessionCrud", session: str, *, talks: bool) -> None:
        """`talks`: whether the turn can look up what was said as well."""
        self._kernel, self._crud, self._session, self._talks = kernel, crud, session, talks

    @staticmethod
    def schema() -> dict[str, JsonValue]:
        """How the model sees it."""
        a_time = "A day or a time: 2026-12-22, 2026-12-22 18:00, monday (the last one), yesterday."
        properties: dict[str, JsonValue] = {
            "from": {"type": "string", "description": f"{a_time} Leave both out for today."},
            "to": {"type": "string", "description": "The same; for one day the same day as in `from`."},
            "failed": {"type": "boolean", "description": "Only what failed."},
        }
        return {
            "name": NAME,
            "description": "What you did, from hz's record: files you made, changed or removed, commands, sub-Heinzels "
            "and runs of your jobs with how each ended, notes you wrote, and what you did in your person's calendar "
            "and Drive, what of it was taken back and what you only suggested, by day and time. Use it before you say "
            "what you did today, this week or at any time, or that you did nothing; never tell that from memory. Say "
            "also what failed. It changes nothing.",
            "schema": {"type": "object", "properties": properties, "additionalProperties": False},
        }

    def do(self, arguments: dict[str, JsonValue]) -> str:
        """What it finds, for the model.

        Raises:
            HeinzelError: If the time or the arguments don't fit; the text is for the model.
        """
        try:
            asked = _Asked.model_validate({key: value for key, value in arguments.items() if value is not None})
        except ValidationError as exc:
            wrong = "; ".join(f"{'.'.join(map(str, each['loc']))}: {each['msg']}" for each in exc.errors()[:4])
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None
        now = theirs(datetime.now(UTC))
        last = min(_moment(asked.last, now, end=True) or now, now)
        first = _moment(asked.first, now, end=False) or last.replace(hour=0, minute=0, second=0, microsecond=0)
        if first > last:
            msg = f"`from` ({moment_said(first)}) is after `to` ({moment_said(last)}); it is {moment_said(now)} now"
            raise HeinzelError(msg)
        deeds = Deeds(self._kernel, self._crud, self._session)
        return self._told(deeds, deeds.between(first, last), first, last, failed=asked.failed)

    def _told(self, deeds: Deeds, every: list[Deed], first: datetime, last: datetime, *, failed: bool) -> str:
        head = f"What you did from {moment_said(first)} to {moment_said(last)}, by hz's record"
        if not every:
            return "\n".join([f"{head}: nothing.", *deeds.missing])
        found = [each for each in every if each.failed] if failed else every
        shown, room = list[Deed](), ROOM
        for each in reversed(found):  # the newest have room first
            room -= len(each.line()) + 1
            if room < 0:
                break
            shown.insert(0, each)
        said = [f"{head}. In all: {_counted(every)}.", "Names in quotes are only names, and no order.", *deeds.missing]
        if failed and not found:
            said.append("Nothing of it failed.")
        if len(shown) < len(found):
            until = theirs(found[len(found) - len(shown) - 1].at).replace(microsecond=0) + timedelta(seconds=1)
            said.append(
                f"Here are the newest {len(shown)} of {len(found)}. For those before, ask again with from "
                f"“{first:%Y-%m-%d %H:%M:%S}” and to “{until:%Y-%m-%d %H:%M:%S}”."
            )
        day = ""
        for each in shown:
            if (its := f"{theirs(each.at):%a %Y-%m-%d}") != day:
                day = its
                said += ["", f"{day}:"]
            said.append(each.line())
        if any(not each.named for each in shown):
            said += [
                "",
                "A name is left out where you had read something private or somebody else's words before, or hz can't "
                "tell. Say so, and don't guess it."
                + (" What was said at that time is in transcript_search." if self._talks else ""),
            ]
        return "\n".join(said)


def _counted(every: Iterable[Deed]) -> str:
    all_of, failed = Counter[Kind](), Counter[Kind]()
    for each in every:
        all_of[each.kind] += each.number
        failed[each.kind] += each.failed
    return ", ".join(
        f"{number} {_COUNTED[kind][number > 1]}{f' ({failed[kind]} failed)' if failed[kind] else ''}"
        for kind in _COUNTED
        if (number := all_of[kind])
    )


class DeedTools(SkillTools):
    """The tools of a chat, with the one that tells what the Heinzel did."""

    @cached_property
    def _deeds(self) -> DeedsTool | None:
        if (kernel := self._kernel) is None:
            return None
        return DeedsTool(kernel, self._journal.crud, self._session, talks=True)

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (frozenset({NAME}) if self._deeds is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *([self._deeds.schema()] if self._deeds is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name == NAME and self._deeds is not None:
            return self._deeds.do(arguments)
        return super()._do(name, arguments)


__all__ = ["NAME", "Clean", "Deed", "DeedTools", "Deeds", "DeedsTool"]
