"""What a night asks the AI for, and what hz keeps of it (ADR 0223).

The AI answers in these shapes and in no others. It names places and lines by their numbers; the words that reach a note
are the ones that were checked, and hz writes everything around them itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import datetime as dt
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue, ValidationError

from heinzel.spec._model import BaseModel

MOST_THINGS: Final = 12
"""So many things of one day are kept at most."""
MOST_DAYS: Final = 14
"""So many days of a longer time without a night get a sentence, the newest."""
_MANY_DAYS: Final = 100
"""More sentences than this are not even looked at."""
LONGEST: Final = 280
"""One thing is one sentence."""

Kind = Literal["fact", "wish", "lesson", "open", "rule"]
"""`rule`: how the Heinzel shall work from now on, said by its person; only that can become a change of its contract."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Thing(_Answer):
    """One thing of the day that is worth knowing later."""

    kind: Kind
    about: Annotated[str, Field(min_length=1, max_length=80)]
    """Its subject in a few words, like the title of a note."""
    text: Annotated[str, Field(min_length=1, max_length=LONGEST)]
    places: Annotated[list[int], Field(min_length=1)]
    """Which entries of the day bear it out, by their numbers."""


class Gathered(_Answer):
    """The first answer: what the day holds. Each thing is read by itself, so that a crooked one goes alone."""

    things: list[JsonValue] = Field(default_factory=list[JsonValue])
    days: list[JsonValue] = Field(default_factory=list[JsonValue])
    """Each day in one sentence; mostly there is one."""

    def read_days(self) -> tuple[list[Thing], int]:
        """The sentences of the days that have their shape, and how many have not."""
        return _read(self.days[:_MANY_DAYS], {"kind": "fact", "about": "day"})

    def read(self) -> tuple[list[Thing], int]:
        """The things that have their shape, `MOST_THINGS` at most, and how many have not."""
        return _read(self.things[:MOST_THINGS], {})


def _read(answers: list[JsonValue], more: dict[str, JsonValue]) -> tuple[list[Thing], int]:
    found = list[Thing]()
    for each in answers:
        with contextlib.suppress(ValidationError):
            found.append(Thing.model_validate({**each, **more} if isinstance(each, dict) else each))
    return found, len(answers) - len(found)


class Wrong(_Answer):
    """A sentence its places do not bear out."""

    number: int
    why: str = ""


class Held(_Answer):
    """The second answer: which sentences are wrong."""

    wrong: list[Wrong] = Field(default_factory=list[Wrong])


class Placed(_Answer):
    """Where one thing goes."""

    thing: int
    do: Literal["new", "add", "replace", "known"]
    note: str = ""
    """The handle of the note, for all but `new`."""
    line: int = 0
    """The line that is no longer so, for `replace`."""
    was: str = ""
    """For `replace`: the words of that line that are no longer so; hz looks them up there."""
    now: str = ""
    """For `replace`: the words of the thing that are so instead."""


class About(_Answer):
    """What one note is about; notes with the same subject become one."""

    note: str
    subject: str


class Same(_Answer):
    """Two lines that say the same: the first one stays."""

    note: str
    line: int
    other_note: str
    other_line: int


class Sorted(_Answer):
    """The third answer: where each thing goes, what each note is about, and which lines say the same."""

    placed: list[Placed] = Field(default_factory=list[Placed])
    subjects: list[About] = Field(default_factory=list[About])
    same: list[Same] = Field(default_factory=list[Same])


# What is kept --------------------------------------------------------------------------------------------------------

Did = Literal["made", "added", "changed", "joined", "learned", "asked"]


class DreamChange(BaseModel):
    """One thing a night did, which can be taken back alone."""

    number: int = Field(ge=1, description="Its number in this night.")
    did: Did = Field(description="`asked`: it waits on a card and changed nothing yet.")
    line: str = Field(description="What it did, in one line for the person.")
    note: str | None = Field(default=None, description="The note, if it is one.")
    version: int | None = Field(default=None, description="The version it wrote; Undo works while it is the newest.")
    gone: list[str] = Field(default_factory=list[str], description="Notes that went into this one, now in the trash.")
    places: list[str] = Field(default_factory=list[str], description="Where in the transcript it is from.")
    before: list[str] = Field(
        default_factory=list[str], description="For `learned`: the lines that stood below “What I learned”."
    )
    after: list[str] = Field(default_factory=list[str], description="For `learned`: the lines it left there.")
    undone: bool = Field(default=False, description="Whether somebody took it back.")


class DreamDay(BaseModel):
    """One day in one sentence, which the talk bears out."""

    day: dt.date = Field(description="The day, on the clock of the workspace.")
    text: str = Field(description="The sentence.")
    places: list[str] = Field(description="Where in the transcript it is from.")


class LifeEntry(BaseModel):
    """One line of a Heinzel's life. It never holds private data or a stranger's words, so it has no mark."""

    first: dt.date = Field(description="The day, or the first one of a week or a month.")
    last: dt.date | None = Field(default=None, description="The last day of a longer time; null for a single day.")
    text: str = Field(description="One line of plain text, without the date.")
    kind: Literal["born", "turn", "day", "week", "month"] = Field(description="`turn`: a turning point.")
    source: str = Field(description="Where it is from: a place in the chat such as p12, or the number of hz's record.")
    cursor: str | None = Field(
        default=None, description="Opens the chat at that place, like a hit of the chat's search; null: no message."
    )


class LifeMaker(BaseModel):
    """The Heinzel in whose chat another one was made."""

    session_id: str = Field(description="The Heinzel.")
    name: str = Field(default="", description="Its name; empty when it may repeat private data.")


class HeinzelLife(BaseModel):
    """The life of one Heinzel so far."""

    session_id: str = Field(description="The Heinzel.")
    made_at: AwareDatetime | None = Field(description="When it was made; null when its first record is gone.")
    made_by: LifeMaker | None = Field(description="In whose chat; null when the person made it without a Heinzel.")
    entries: list[LifeEntry] = Field(description="The oldest first, its birth at the head.")


class DreamNight(BaseModel):
    """One night, for the Heinzel's page."""

    night: str = Field(description="Its id.")
    at: AwareDatetime = Field(description="When it was over.")
    line: str = Field(description="The night in one line.")
    day: str = Field(default="", description="The day in one sentence, as it stands in the diary.")
    days: list[DreamDay] = Field(default_factory=list[DreamDay], description="Each day since the last night.")
    life: list[str] = Field(default_factory=list[str], description="Its life so far, as its next answers hear it.")
    changes: list[DreamChange] = Field(
        default_factory=list[DreamChange], description="What this night suggested to change."
    )
    looked_at: int = Field(ge=0, description="How many messages it read.")
    left_out: int = Field(
        default=0, ge=0, description="Messages it did not read: they may repeat your data or a stranger's words."
    )
    too_much: int = Field(default=0, ge=0, description="The oldest messages of a long day, for which it had no room.")
    in_the_way: int = Field(
        default=0,
        ge=0,
        description="Things left alone: the note about them may repeat your data or a stranger's words.",
    )
    refused: int = Field(default=0, ge=0, description="Sentences of the AI that hz threw away: nothing bore them out.")
    requests: int = Field(default=0, ge=0, description="How often it asked the AI.")
    cost_usd: float | None = Field(default=None, description="What it cost, on a plan what it is worth; null: unknown.")
    problem: str = Field(default="", description="Why it broke off, if it did; the next night then looks again.")
