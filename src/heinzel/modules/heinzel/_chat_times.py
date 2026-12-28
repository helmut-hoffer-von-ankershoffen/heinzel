"""When something was said in a chat: its days, and its sections, cut by rules alone (ADR 0234).

People talk in bursts. A section is one of them: it ends with twenty minutes in which nobody said anything, with a new
day, with the run of a job, and in one long afternoon at the longest pause near its fortieth message. Runs that follow
each other with nobody speaking in between are one section, however many they are.

A cut never moves once more was said, so whoever looks at a place finds it again. Nothing here opens a message: the
words come from what `_transcript.py` holds in memory.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._chat_headings", "heinzel.modules.heinzel._transcript"]

from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Final, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_headings import Heading, headings_of, keep_headings
from heinzel.modules.heinzel._transcript import Transcript
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._transcript import Line

PAUSE: Final = timedelta(minutes=20)
"""After so long without a word the next one begins a new section."""
LONG: Final = 40
"""A burst with more messages of the person than this is cut."""
SOONEST: Final = 25
"""But not before so many of them."""
NAMED: Final = 3
"""So many jobs of one stretch of runs are named; `runs` counts all."""


class ChatSection(BaseModel):
    """One stretch of a chat."""

    place: int = Field(ge=1, description="The number of its first message, which never changes.")
    end: int = Field(ge=1, description="The number of its last message so far.")
    at: datetime = Field(description="When it began.")
    until: datetime = Field(description="When its last message so far was said.")
    count: int = Field(ge=1, description="How many messages it has.")
    kind: Literal["talk", "runs"] = Field(
        default="talk", description="Whether the person and the Heinzel talked, or only its jobs spoke."
    )
    title: str = Field(default="", description="Its heading, if somebody gave it one.")
    by: Literal["", "person", "model"] = Field(default="", description="Who gave it the heading.")
    first: str = Field(default="", description="The first words of the person in it, or whoever spoke first.")
    jobs: list[str] = Field(
        default_factory=list[str], description="The jobs that spoke, the first three of them; only for `runs`."
    )
    runs: int = Field(default=0, ge=0, description="How many runs it holds; only for `runs`.")


class ChatDay(BaseModel):
    """A day on which something was said."""

    day: str = Field(description="The day in the zone that was asked for, as 2026-12-26.")
    place: int = Field(ge=1, description="The number of the first message of that day.")
    said: int = Field(ge=0, description="How many messages the person wrote on it.")
    runs: int = Field(ge=0, description="How many runs of jobs began on it.")


class ChatTimes(BaseModel):
    """The whole chat by its times, without its messages."""

    session_id: str = Field(description="The conversation.")
    last: int = Field(ge=0, description="The number of its newest message; 0 when nothing was said yet.")
    zone: str = Field(description="The time zone its days are counted in.")
    sections: list[ChatSection] = Field(description="Its sections, the oldest first.")
    days: list[ChatDay] = Field(description="The days on which something was said, the oldest first.")
    naming: bool = Field(default=False, description="Whether a small model is giving sections their headings now.")


@dataclass(slots=True)
class _Cut:
    """The lines of one section."""

    lines: "list[Line]"
    runs: bool
    asked: list[int] = field(default_factory=list[int])
    """Where in `lines` the messages of the person stand."""

    def add(self, line: "Line") -> None:
        if line.who == "person":
            self.asked.append(len(self.lines))
        self.lines.append(line)


def zone_of(name: str) -> tzinfo:
    """The time zone called `name`.

    Raises:
        HeinzelError: If there is none.
    """
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        msg = f"There is no time zone “{name}”; name one like Europe/Berlin"
        raise HeinzelError(msg) from None


def cut(lines: "Sequence[Line]", zone: tzinfo) -> "list[list[Line]]":
    """`lines` in sections, each of them runs only or talk only."""
    done: list[_Cut] = []
    for line in lines:
        now = done[-1] if done else None
        if now is None or _begins(line, now, zone):
            now = _Cut([], bool(line.run))
            done.append(now)
        now.add(line)
        if len(now.asked) > LONG:
            done.append(_shortened(now))
    return [each.lines for each in done]


def _begins(line: "Line", now: _Cut, zone: tzinfo) -> bool:
    if bool(line.run) != now.runs:
        return True
    if now.runs or line.who == "heinzel":
        return False  # an answer belongs to its question, however long it took
    before = now.lines[-1].at
    return line.at - before >= PAUSE or line.at.astimezone(zone).date() != before.astimezone(zone).date()


def _shortened(long: _Cut) -> _Cut:
    """What comes behind the longest pause near the fortieth message of the person; it is taken out of `long`."""
    pauses = {index: long.lines[index].at - long.lines[index - 1].at for index in long.asked[SOONEST:LONG]}
    index = max(pauses, key=lambda each: pauses[each])
    rest = _Cut([], runs=False)
    for line in long.lines[index:]:
        rest.add(line)
    del long.lines[index:]
    long.asked = [each for each in long.asked if each < index]
    return rest


def _section(lines: "Sequence[Line]", begins: Mapping[int, str], headings: Mapping[int, Heading]) -> ChatSection:
    first, last = lines[0], lines[-1]
    runs = bool(first.run)
    heading = headings.get(first.event.seq)
    if heading is not None and heading.by == "model" and not any(line.event.seq in begins for line in lines):
        heading = None  # what it was made from is no longer kept, so it is not told either
    speaks = [line for line in lines if line.who == "person"] or lines
    return ChatSection(
        place=first.event.seq,
        end=last.event.seq,
        at=first.at,
        until=last.at,
        count=len(lines),
        kind="runs" if runs else "talk",
        title=heading.title if heading is not None else "",
        by=heading.by if heading is not None else "",
        first="" if runs else next((words for line in speaks if (words := begins.get(line.event.seq, ""))), ""),
        jobs=list(dict.fromkeys(line.run for line in lines))[:NAMED] if runs else [],
        runs=sum(line.begins for line in lines),
    )


def _days(lines: "Sequence[Line]", zone: tzinfo) -> list[ChatDay]:
    days: dict[date, list[int]] = {}
    for line in lines:
        known = days.setdefault(line.at.astimezone(zone).date(), [line.event.seq, 0, 0])
        known[1] += line.who == "person"
        known[2] += line.begins
    return [
        ChatDay(day=day.isoformat(), place=place, said=said, runs=runs) for day, (place, said, runs) in days.items()
    ]


def times_of(crud: "SessionCrud", session: str, zone: str) -> ChatTimes:
    """The chat by its times.

    Raises:
        HeinzelError: If there is no such time zone, or the chat is somebody else's or damaged.
    """
    where = zone_of(zone)
    said = Transcript(crud, session)
    parts = cut(said.lines, where)
    headings = headings_of(crud, session, [part[0].event.seq for part in parts])
    begins = said.begins()
    sections = [_section(part, begins, headings) for part in parts]
    # A guess was made from words that are gone now: it goes from the disk too. A look that can't write leaves it out.
    stale = {each.place: "" for each in sections if each.place in headings and not each.by}
    if stale:
        with suppress(HeinzelError, OSError):
            keep_headings(crud, session, stale, "model")
    return ChatTimes(
        session_id=session,
        last=said.lines[-1].event.seq if said.lines else 0,
        zone=zone,
        sections=sections,
        days=_days(said.lines, where),
    )
