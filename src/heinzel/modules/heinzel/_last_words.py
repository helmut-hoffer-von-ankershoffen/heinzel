"""What each Heinzel said last and what it asks, in one line each: for a card of the Home Screen, not for a page.

The words are for the person alone, as a report is (ADR 0194): a job's report is not in them, only that there is one.
A card on a locked screen shows none of them, only names and how many wait.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._session_crud",
]

import re
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import BaseModel, Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import open_day_ask
from heinzel.modules.heinzel._job_reader import KEPT, for_an_agent, is_the_owner
from heinzel.modules.heinzel._job_records import READERS
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import QUESTION_ASKED, SessionId

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._job_models import HeinzelAsk

ROOM: Final = 180
"""Characters that fit four lines of the largest card."""
MOST: Final = 40
_SPOKEN: Final = frozenset({"message.accepted", "message.replied"})
_FENCE: Final = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[ \t]*$|\Z)")
_LINK: Final = re.compile(r"!?\[([^\]\n]*)\]\([^)\n]*\)")
_LINE_MARK: Final = re.compile(r"(?m)^[ \t]*(?:#{1,6}[ \t]+|>[ \t]?|[-*+][ \t]+|\|)")
_RULE: Final = re.compile(r"(?m)^[ \t|:*_-]{3,}$")
_SENTENCE: Final = re.compile(r"[.!?:]\s+")
_EMPHASIS: Final = re.compile(r"(\*\*|__|~~|`|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w))")


class LastWords(BaseModel):
    """One Heinzel's latest words, ready for a small card."""

    session_id: SessionId = Field(description="The Heinzel.")
    words: str = Field(default="", description="The beginning of the latest message, as plain text in one line.")
    by: Literal["heinzel", "you"] = Field(default="heinzel", description="Who said it.")
    at: datetime | None = Field(default=None, description="When it was said; null when nobody has said anything.")
    question: bool = Field(
        default=False, description="Whether it is a question to you nobody has answered; then `words` is that question."
    )
    wrote_at: datetime | None = Field(default=None, description="When you last wrote to this Heinzel.")
    asks: str = Field(default="", description="What waits for your answer, in hz's words; empty when nothing does.")


def first_words(text: str, room: int = ROOM) -> str:
    """The beginning of a message as plain text in one line, cut between two words."""
    plain = _LINK.sub(r"\1", _FENCE.sub(" ", text[:8000]))
    plain = _EMPHASIS.sub("", _LINE_MARK.sub("", _RULE.sub(" ", plain)))
    line = " ".join("".join(c if c.isprintable() else " " for c in plain).split())
    if len(line) <= room:
        return line
    cut = line[: room - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[room // 2 :] else cut).rstrip(" ,;:.") + "…"


def question_in(text: str) -> str:
    """The last question of a message; its beginning when none can be made out."""
    line = first_words(text, room=len(text) + 1)
    end = line.rfind("?")
    if end < 0:
        return first_words(text)
    start = max((found.end() for found in _SENTENCE.finditer(line, 0, end)), default=0)
    return first_words(line[start : end + 1])


def _asked(ask: "HeinzelAsk") -> str:
    """What the question is about; the words themselves are read in the chat, beside the buttons."""
    if ask.heinzel is not None:
        return "May a new Heinzel start?"
    if ask.day is not None:
        return "Its jobs used up the day. Go on?"
    if ask.other is not None:
        return "May it change another Heinzel?"
    if ask.access is not None:
        return "May it use more of your data?"
    return "May it change its job?" if ask.job is not None else "May it change what it is there for?"


def _of_one(crud: SessionCrud, session: str) -> LastWords:
    events = crud.repository.control_read(session).events
    journal = JobJournal(crud)
    standing = journal.standing(session)
    asks = [*standing.asks, *filter(None, [open_day_ask(crud, session)])]
    waits = _asked(asks[-1]) if asks and not standing.retired else ""
    found = LastWords(session_id=session, asks=waits)
    spoken = [event for event in events if event.kind in _SPOKEN][-4:]
    # A job's start is a line of hz's own: the words before it stand until its report is there.
    message = next(
        (m for m in reversed(for_an_agent(crud, session, events, spoken)) if m.job_run is None or m.text == KEPT), None
    )
    if message is None:
        return found
    asked = any(e.kind == QUESTION_ASKED and e.data.get("message_id") == message.id for e in events[-8:])
    said = ""
    if message.text == KEPT:
        said = "A report is ready."
    elif message.status in {"completed", "pending"}:
        said = question_in(message.text) if asked else first_words(message.text)
    return found.model_copy(
        update={
            "words": said,
            "by": "you" if message.role == "user" else "heinzel",
            "at": message.at,
            "question": asked,
            "wrote_at": _wrote_at(crud, session, events),
        }
    )


def _wrote_at(crud: SessionCrud, session: str, events: "Sequence[SessionEvent]") -> datetime | None:
    """When the person last wrote; a job's start is no word of theirs."""
    for event in reversed(events[-60:]):
        if event.kind == "message.accepted" and event.data.get("origin") in READERS:
            message = for_an_agent(crud, session, events, [event])[0]
            if message.job_run is None:
                return message.at
    return None


def register_last_words(module: Module) -> None:
    """Declare the lines for the cards; no agent has them, for a chat may hold what only its person reads."""

    @module.operation(private=True, heads=frozenset({"web", "api-private"}))
    def last_words(
        service: SessionCrud,
        current: CurrentUser,
        session_ids: Annotated[
            list[SessionId], Field(max_length=MOST, description="The Heinzels, by their session ids.")
        ],
    ) -> list[LastWords]:
        """Show what each of these Heinzels said last and what it asks, one line each.

        Raises:
            HeinzelError: If anybody but the person asks.
        """
        if not is_the_owner(current):
            msg = "Only you read what your Heinzels said, in the app or on your own devices"
            raise HeinzelError(msg)
        found: list[LastWords] = []
        for session in dict.fromkeys(session_ids):
            try:
                found.append(_of_one(service, session))
            except (HeinzelError, OSError, ValueError):  # one damaged chat takes no other's words away
                found.append(LastWords(session_id=session))
        return found
