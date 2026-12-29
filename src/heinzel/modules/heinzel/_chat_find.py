"""The person looks for what was said: in one chat or in all of them, by words, day, who said it and files (ADR 0234).

It looks through what `_transcript.py` holds in memory, so it reaches everything ever said that is still kept, also what
a turn is told only as a summary. Every word has to be there; a word is found as people write it, as a Heinzel finds it
(ADR 0222). It finds words and no meaning.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_times",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._picture_text",
    "heinzel.modules.heinzel._transcript",
]

from collections.abc import Sequence
from datetime import date, datetime, tzinfo
from typing import TYPE_CHECKING, Final, Literal

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._chat_times import zone_of
from heinzel.modules.heinzel._job_reader import is_the_person
from heinzel.modules.heinzel._picture_text import in_words
from heinzel.modules.heinzel._transcript import Line, Term, Transcript
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

SHOWN: Final = 50
"""The most places one look shows with their words."""
MARKED: Final = 2_000
"""The most places it names."""
AROUND: Final = 60
"""So many letters stand before the first word that was found."""
CUT: Final = 240
"""The most letters shown of one message."""


class ChatHit(BaseModel):
    """A message in which it stands."""

    session_id: str = Field(description="The conversation it stands in.")
    place: int = Field(ge=1, description="Its number there, which never changes.")
    at: datetime = Field(description="When it was said.")
    who: Literal["person", "heinzel", "hz"] = Field(description="Who said it.")
    run: str = Field(default="", description="The job in whose run it was said.")
    text: str = Field(description="What was said around the first word that was found.")
    marks: list[tuple[int, int]] = Field(
        description="Where in `text` the words stand: from which letter, up to which.",
        default_factory=list[tuple[int, int]],
    )


class ChatFound(BaseModel):
    """What a look through one chat, or through all, has found."""

    total: int = Field(ge=0, description="In how many messages it stands.")
    hits: list[ChatHit] = Field(description="The newest of them, at most fifty.")
    places: list[int] = Field(description="All places in the one chat, the newest first, at most 2,000.")
    looked: int = Field(ge=0, description="How many messages hz looked through.")
    gone: int = Field(ge=0, description="How many are no longer kept, so nobody finds anything in them.")
    damaged: int = Field(
        default=0, ge=0, description="How many chats could not be looked through, for their record is damaged."
    )


class ChatQuestion(BaseModel):
    """What is looked for."""

    session_id: str | None = Field(default=None, description="The one conversation to look through; none: all.")
    words: str = Field(default="", max_length=200, description="Every one of these words must stand in a message.")
    since: date | None = Field(default=None, description="From this day on.")
    until: date | None = Field(default=None, description="Up to and with this day.")
    zone: str = Field(default="UTC", max_length=128, description="The time zone the days are meant in.")
    who: Literal["person", "heinzel"] | None = Field(default=None, description="Only what one of the two said.")
    files: bool = Field(default=False, description="Only messages that files, photos or folders went along with.")
    older_than: int | None = Field(default=None, ge=1, description="Only places before this one, to read on.")


def _snippet(text: str, term: Term | None) -> tuple[str, list[tuple[int, int]]]:
    """What of `text` is shown, and where in it the words of `term` stand."""
    first = term.first_in(text) if term is not None else 0
    begin = max(0, first - AROUND)
    if begin:
        begin = text.find(" ", begin, first) + 1 or begin  # a whole word stands first
    shown = text[begin : begin + CUT]
    lead = "…" if begin else ""
    cut = lead + shown + ("…" if begin + CUT < len(text) else "")
    return cut, term.spans_in(cut) if term is not None else []


def _wanted(line: Line, question: ChatQuestion, zone: tzinfo, *, reports: bool) -> bool:
    return (
        not line.begins
        and (reports or not line.run)
        and (question.who is None or line.who == question.who)
        and (question.since is None or line.at.astimezone(zone).date() >= question.since)
        and (question.until is None or line.at.astimezone(zone).date() <= question.until)
        and (question.older_than is None or line.event.seq < question.older_than)
    )


def _hits(said: Transcript, session: str, lines: Sequence[Line], term: Term | None) -> list[ChatHit]:
    found = list[ChatHit]()
    for line in lines:
        text = said.text(line)
        if text is None:
            continue
        shown, marks = _snippet(" ".join(in_words(text).split()), term)
        found.append(
            ChatHit(
                session_id=session,
                place=line.event.seq,
                at=line.at,
                who=line.who,
                run=line.run,
                text=shown,
                marks=marks,
            )
        )
    return found


def _look(crud: "SessionCrud", session: str, question: ChatQuestion, term: Term | None, zone: tzinfo) -> ChatFound:
    """Look through one chat."""
    said, reports = Transcript(crud, session), is_the_person(crud.repository.authentication)
    lines = [line for line in reversed(said.lines) if _wanted(line, question, zone, reports=reports)]
    if question.files:
        lines = said.with_files(lines)
    found = said.with_words(lines, [term]) if term is not None else lines
    return ChatFound(
        total=len(found),
        hits=_hits(said, session, found[:SHOWN], term),
        places=[line.event.seq for line in found[:MARKED]],
        looked=len(lines),
        gone=said.gone(),
    )


def find(crud: "SessionCrud", question: ChatQuestion) -> ChatFound:
    """Look through one chat of the person, or through all; there a damaged one is only counted.

    Raises:
        HeinzelError: If nothing was asked for, or the chat is somebody else's or damaged.
    """
    term = Term.of(question.words)
    if term is None and question.words.strip():
        return ChatFound(total=0, hits=[], places=[], looked=0, gone=0)
    if term is None and not (question.since or question.until or question.files or question.who):
        msg = "Say what to look for, or choose a day"
        raise HeinzelError(msg)
    zone = zone_of(question.zone)
    if question.session_id is not None:
        return _look(crud, question.session_id, question, term, zone)
    every, damaged = list[ChatFound](), 0
    for head in crud.repository.heads():
        try:
            if head.problem:
                damaged += 1
            else:
                every.append(_look(crud, head.session, question, term, zone))
        except (HeinzelError, OSError):
            damaged += 1  # it says what is wrong when it is opened; the others are looked through all the same
    hits = sorted((hit for each in every for hit in each.hits), key=lambda hit: hit.at, reverse=True)
    return ChatFound(
        total=sum(each.total for each in every),
        hits=hits[:SHOWN],
        places=[],
        looked=sum(each.looked for each in every),
        gone=sum(each.gone for each in every),
        damaged=damaged,
    )
