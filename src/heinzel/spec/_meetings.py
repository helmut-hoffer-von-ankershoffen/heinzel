"""Meetings provider contracts (ADR 0028)."""

from typing import Protocol

from pydantic import AwareDatetime, Field

from heinzel.spec._contacts import Participant
from heinzel.spec._model import BaseModel
from heinzel.spec._published import published_provider
from heinzel.spec._window import Window

__all__ = [
    "Meeting",
    "Meetings",
    "Transcript",
    "TranscriptSegment",
]


@published_provider
class Meeting(BaseModel):
    """One meeting that took place, as the meeting tool recorded it."""

    id: str = Field(
        description="Identifier of this occurrence in the adapter's notation (a Zoom meeting UUID, not its number); "
        "what `Meetings.transcript` takes."
    )
    title: str = Field(description="Topic or title of the meeting.")
    started_at: AwareDatetime = Field(description="When it started.")
    ended_at: AwareDatetime = Field(description="When it ended.")
    participants: list[Participant] = Field(
        default_factory=list[Participant], description="Who took part, as recorded."
    )
    conference_id: str | None = Field(
        default=None,
        description="Identifier of the conference in the meeting tool's notation, e.g. a Zoom meeting number, which "
        "recurs; a calendar `Event` with the same `conference_id` and an overlapping time is this meeting's event.",
    )
    url: str | None = Field(default=None, description="Where people open its recording or details; none if nowhere.")
    has_transcript: bool = Field(default=False, description="Whether `Meetings.transcript` has something to return.")


@published_provider
class TranscriptSegment(BaseModel):
    """What one speaker said in one stretch of a meeting."""

    speaker: str | None = Field(
        default=None, description="Display name the transcript attributes it to; none if unknown."
    )
    offset_seconds: float = Field(ge=0, description="Seconds after the start of the meeting it began.")
    text: str = Field(description="What was said, as transcribed.")


@published_provider
class Transcript(BaseModel):
    """The transcript of one meeting: the meeting, and speaker-attributed segments in order of speaking."""

    meeting: Meeting = Field(description="The meeting it transcribes, with its participants.")
    language: str | None = Field(default=None, description="BCP 47 language tag the vendor reports; none if unknown.")
    segments: list[TranscriptSegment] = Field(
        default_factory=list[TranscriptSegment], description="In order of speaking; join them for plain text."
    )


@published_provider
class Meetings(Protocol):
    """Meetings the user took part in and their transcripts, such as Zoom (capability `meetings`)."""

    def ended(self, window: Window) -> list[Meeting]:
        """The user's meetings that ended within `window`, oldest first. Mode: read."""
        ...

    def transcripts(self, window: Window) -> list[Transcript]:
        """Transcripts of the user's meetings that ended within `window` and have one, oldest first. Mode: read.

        The window bounds the result (see the module docstring); this is what a contract reads.
        """
        ...

    def transcript(self, meeting: str) -> Transcript:
        """The transcript of the meeting `meeting` (a `Meeting.id`), for operations that know the id. Mode: read."""
        ...
