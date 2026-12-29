"""The day a Heinzel thinks back on: what its person said, what it answered, what failed and what was turned down.

It is read from the record each time, never from what an earlier night made of it: notes made from notes lose what they
are about. An answer after a look at the person's own data, and one after a stranger's words, stay out, so neither can
reach a note through a night (ADR 0223).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._crew_tools",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._transcript",
    "heinzel.modules.heinzel._turn_activity",
]

import contextlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._crew_tools import own_words
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED, ENDED, QUESTIONS, STARTED
from heinzel.modules.heinzel._transcript import Line, Transcript
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._transcript import Who

ROOM: Final = 36_000
"""So many letters of a day go to the AI, the newest: about nine thousand tokens."""
LONGEST_MESSAGE: Final = 1_500
DREAMED: Final = "dream.ended"
"""A night is over: `until` is the last place it looked at, unless it broke off (`failed`)."""
LATE: Final = timedelta(hours=20)
"""A Mac that slept or ran on its battery makes up for the last night, once, when it has power and nobody works."""
_KEY: Final = re.compile(
    r"-----BEGIN[^-]*-----.*?(?:-----END[^-]*-----|\Z)"
    r"|(?<=://)[^/@\s]+@"
    r"|\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|xox[abprs]|glpat|AKIA|AIza)[-_A-Za-z0-9]{12,}"
    r"|(?i:\b(?:password|passwort|kennwort|passcode|pin|token|secret|api[ _-]?key)\b\s*(?:is|ist|lautet|[:=])+\s*)\S+",
    re.DOTALL,
)


@dataclass(frozen=True, slots=True)
class Entry:
    """One thing that was said or that happened."""

    at: datetime
    who: "Who"
    text: str
    where: str = ""
    """Its place in the transcript, as `transcript_read` takes it; that is what a note names."""
    place: int = 0
    """Its number in this day, from 1 on: the AI names places by it."""


@dataclass(frozen=True, slots=True)
class Day:
    """What happened since the last night."""

    entries: tuple[Entry, ...]
    until: int
    """The last place of the record it knows of."""
    left_out: int = 0
    too_much: int = 0
    """Older messages that did not fit."""
    since: int = 0
    """The last place an earlier night has looked at."""

    @property
    def is_empty(self) -> bool:
        """Whether nothing happened that a night could think about: nobody said anything, and nothing went wrong."""
        return not any(entry.who == "person" or _went_wrong(entry) for entry in self.entries)

    def named(self, places: Iterable[int]) -> list[str]:
        """The names of these places in the transcript, for whoever reads them later."""
        return [entry.where for place in dict.fromkeys(places) if (entry := self.at(place)) is not None]

    def new_places(self) -> set[str]:
        """The places no earlier night has read. A “no” stands at the message before it, which one may have read."""
        return {entry.where for entry in self.entries if int(entry.where.removeprefix("p") or 0) > self.since}

    def at(self, place: int) -> Entry | None:
        """What stands at this place, if the night has read it."""
        return next((entry for entry in self.entries if entry.place == place), None)


_FAILED: Final = "Failed: "
_NO: Final = "Your person said no: "


def _went_wrong(entry: Entry) -> bool:
    return entry.who == "hz" and entry.text.startswith((_FAILED, _NO))


def dreamed_until(events: Sequence[SessionEvent]) -> int:
    """The last place an earlier night has looked at; one that broke off does not count."""
    seen = (event.data.get("until") for event in events if event.kind == DREAMED and not event.data.get("failed"))
    return max((place for place in seen if isinstance(place, int)), default=0)


TRIES: Final = 2
"""So often a night breaks off over the same talk; after that it waits until the person says something new."""


def broke_off(events: Sequence[SessionEvent]) -> int:
    """How many nights have broken off over the talk as it stands: since the person's last words."""
    said = max((e.seq for e in events if e.kind == "message.accepted" and own_words(e, "yes")), default=0)
    failed = (event.data.get("until") for event in events if event.kind == DREAMED and event.data.get("failed"))
    return sum(isinstance(place, int) and place >= said for place in failed)


def day_of(crud: "SessionCrud", session: str, events: Sequence[SessionEvent], since: int | None = None) -> Day:
    """All that was said and that went wrong after `since`, by default since the last night that came to an end."""
    since = dreamed_until(events) if since is None else since
    transcript = Transcript(crud, session)
    failures, left_out = _failures(transcript, events, since)
    known, foreign = {entry.where for entry in failures}, _answers_to_others(events)
    found = [*failures, *_refusals(crud, session, events, transcript.lines, since)]
    for line in transcript.lines:
        if line.event.seq <= since or line.begins or line.who == "hz" or line.place in known:
            continue
        if line.private or line.stranger or line.event.key in foreign or _not_theirs(line):
            left_out += 1
            continue
        if text := _said(transcript, line):
            found.append(Entry(line.at, line.who, text, line.place))
    found.sort(key=lambda entry: entry.at)
    kept, room = list[Entry](), ROOM
    for entry in reversed(found):
        room -= len(entry.text) + 40
        if room < 0:
            break
        kept.append(entry)
    until = events[-1].seq if events else 0
    entries = tuple(replace(entry, place=number) for number, entry in enumerate(reversed(kept), start=1))
    return Day(entries, until, left_out, len(found) - len(kept), since)


def _not_theirs(line: Line) -> bool:
    """Whether the person didn't write it themselves: an agent sent it, or hz wrote it at a press."""
    return line.event.kind == "message.accepted" and not own_words(line.event, "yes")


def _answers_to_others(events: Sequence[SessionEvent]) -> set[str | None]:
    """The turns that answered such a message; those of a job's run are its reports, and stay."""
    runs = {f"message-{event.key}" for event in events if event.kind == STARTED}
    return {
        interactive_turn_id(str(event.data.get("message_id")))
        for event in events
        if event.kind == "message.accepted" and event.key not in runs and not own_words(event, "yes")
    }


def _said(transcript: Transcript, line: Line) -> str:
    text = without_keys(transcript.text(line) or "").strip()
    return text if len(text) <= LONGEST_MESSAGE else f"{text[:LONGEST_MESSAGE]} …"


def without_keys(text: str) -> str:
    """`text` without what looks like a password or a key: such a thing never belongs into a note."""
    return _KEY.sub("[a secret, left out]", text)


def _failures(transcript: Transcript, events: Sequence[SessionEvent], since: int) -> tuple[list[Entry], int]:
    """The runs that failed, each with what stands in the chat about it; its place is that message.

    A run that had read private data or a stranger's words may have put them there before it broke off. Of such a one
    only that it failed is part of the day; how many these are comes second.
    """
    titles = {event.key: str(event.data.get("title") or "a job") for event in events if event.kind == STARTED}
    turns = {
        interactive_turn_id(event.key): titles.get(event.key, "a job")
        for event in events
        if event.kind == ENDED and event.key and event.data.get("outcome") == "failed"
    }
    found, left_out = list[Entry](), 0
    for line in transcript.lines:
        if line.event.seq <= since or line.event.kind != "message.replied" or line.event.key not in turns:
            continue
        marked = line.private or line.stranger
        left_out += 1 if marked else 0
        said = "It had read something, so what it wrote is left out." if marked else _said(transcript, line)
        found.append(Entry(line.at, "hz", f"{_FAILED}the job “{turns[line.event.key]}”. {said}", line.place))
    return found, left_out


def _refusals(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], lines: Sequence[Line], since: int
) -> list[Entry]:
    """What the person turned down on a card. Words written after a look at anything outside are left out.

    A press is no message, so its place is the last message before it: there it can be read what it was about.
    """
    asked = {event.key: event for event in events if event.kind in QUESTIONS}
    found = list[Entry]()
    for event in events:
        if event.seq <= since or event.kind != ANSWERED or event.data.get("yes") is not False or event.key not in asked:
            continue
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            ask = HeinzelAsk.model_validate(crud.read_body(session, asked[event.key]))
            before = next((line.place for line in reversed(lines) if line.event.seq < event.seq), "")
            found.append(Entry(event.ts, "hz", f"{_NO}{_what(ask)}", before))
    return found


def _what(ask: HeinzelAsk) -> str:
    what = (
        f"to be there for this: “{ask.role.words}”"
        if ask.role is not None
        else f"to the job “{ask.job.title}”: “{ask.job.task}”"
        if ask.job is not None
        else f"to another Heinzel, “{ask.heinzel.name}”"
        if ask.heinzel is not None
        else "to more of your data for its jobs"
        if ask.access is not None
        else "to a change of another Heinzel"
        if ask.other is not None
        else "to a higher limit for its jobs"
    )
    return "to something it asked after it had read something" if ask.after_reading else what
