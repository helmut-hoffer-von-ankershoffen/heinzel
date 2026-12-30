"""What two connected workspaces of one person say to each other, and what the person sees of it (ADR 0219).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import Annotated, Final, Literal

from pydantic import ConfigDict, Field, JsonValue

from heinzel.modules.heinzel._session_models import HeinzelAppearance, SessionId
from heinzel.modules.heinzel._workspace_facts import WorkspaceFacts
from heinzel.spec._model import BaseModel

type Shares = Literal["everything", "handed-over"]
"""All of messages, list and notes; or messages to a named Heinzel and the notes the person marked, and no list."""
type Stand = Literal["invited", "asks", "asked", "joined", "ended"]
"""`invited`: a code waits to be used. `asks`: the other side used it and waits for the press here. `asked`: it waits
for the press there. `ended`: the other side cut it."""
type Handed = Literal["note", "heinzel"]
"""What a person can hand over to a workspace that gets nothing else."""

ConnectionId = Annotated[str, Field(pattern=r"^ws-[0-9a-f]{32}$")]
RecordId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{7,95}$")]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{43}$")]
Signature = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{86}$")]
Name = Annotated[str, Field(min_length=1, max_length=64)]
Address = Annotated[str, Field(min_length=8, max_length=300)]

MOST_BODY: Final = 64 * 1024
"""The most bytes of a request, and so of a message with all that goes with it."""
MOST_ANSWER: Final = 2 * 1024 * 1024
"""The most bytes of an answer: a part of the notes at a time."""
MOST_PEOPLE: Final = 200
MOST_NOTES: Final = 5_000
MOST_NOTE: Final = 256 * 1024


class Wire(BaseModel):
    """What goes over the network, each field of its exact kind.

    Two workspaces are seldom on the same version, so a field that is not known here is left out and never kept, shown
    or acted on. What must not be missed is therefore no new field: it is a new kind of record, or a door of its own.
    """

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)


Version = Annotated[str, Field(max_length=40)]
"""The version of hz a workspace runs; empty when it did not say."""


class Code(Wire):
    """What the person carries from one workspace to the other to connect them."""

    v: Literal[1] = 1
    id: ConnectionId
    name: Name
    address: Address
    key: Key
    seed: Key
    """The key of this code alone, which proves once that somebody had it."""
    shares: Shares


class Connect(Wire):
    """The other side used the code: who it is, and the proof that it had the code."""

    key: Key
    name: Name
    address: Address
    shares: Shares
    proof: Signature


class Job(Wire):
    """A job as the other workspace may know it: its title and when it runs."""

    title: Annotated[str, Field(max_length=200)] = Field(description="What the job is called.")
    runs: Annotated[str, Field(max_length=300)] = Field(description="When it runs, in words.")


Tag = Annotated[str, Field(min_length=1, max_length=100)]
MOST_BEHIND: Final = 50
FARTHEST: Final = 6
"""Connections in a row that a skill can go; nobody has so many Macs."""
MOST_TAGS: Final = 100


class Person(Wire):
    """A Heinzel as the other workspace may know it. No word of its chats, and none that was written after a read."""

    id: SessionId
    name: Annotated[str, Field(min_length=1, max_length=100)]
    role: Annotated[str, Field(max_length=2_000)] = ""
    jobs: Annotated[list[Job], Field(max_length=50)] = Field(default_factory=list[Job])
    look: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    mood: Annotated[str, Field(max_length=300)] = ""
    """How it is, in hz's own words, without what may repeat private data."""
    follows: Annotated[list[Tag], Field(max_length=MOST_TAGS)] = Field(default_factory=list[str])
    """The tags of notes it wants to hear of, also when a note of another workspace changes."""
    wakes: Annotated[list[Annotated[str, Field(max_length=300)]], Field(max_length=50)] = Field(
        default_factory=list[str]
    )
    """When it wakes itself, a line for each entry of its own schedule."""


class Behind(Wire):
    """A Mac that gets the skills by way of the one that says so."""

    name: Name
    away: Annotated[int, Field(ge=1, le=FARTHEST)]
    """How many connections it is away from there; what nobody confirms any more counts up to the end and is gone."""


class Who(Wire):
    """Who is there: every Heinzel, or by name alone those the person handed over. None while a press is missing."""

    name: Name
    state: Literal["waits", "joined"]
    shares: Shares
    people: Annotated[list[Person], Field(max_length=MOST_PEOPLE)] | None = None
    notes: Hash | None = None
    hz: Version = ""
    moves: bool = False
    """Whether a Heinzel can move there; an hz from before that does not say so."""
    places: Annotated[str, Field(max_length=20)] = ""
    """What can go along of the places its triggers use (ADR 0267): `points`, or `names` while its person has them
    off. An hz from before says nothing, so nothing."""
    nameless: Annotated[list[SessionId], Field(max_length=MOST_PEOPLE)] = Field(default_factory=list[str])
    """Who lives there, too, but its name was written after a read and is not told here: whoever heard it from that
    Heinzel itself can still answer it."""
    chats: bool = False
    """Whether its chats may be opened from here (ADR 0243); an hz that does not know of it says nothing, so no."""
    skills: Hash | None = None
    """What its skills are now, in one hash; None while the person does not share them with the one who asks. An hz from
    before says nothing, so nobody knocks at a door it does not have."""
    behind: Annotated[list[Behind], Field(max_length=MOST_BEHIND)] = Field(default_factory=list[Behind])
    """The other Macs that get the skills, too."""
    facts: JsonValue = None
    """How that workspace is (`_workspace_facts.Facts`, ADR 0265). Read apart from the rest: rubbish here costs the
    facts and never the connection."""


class Record(Wire):
    """One thing that is handed over once: its id, its kind and what the kind says."""

    id: RecordId
    kind: Annotated[str, Field(pattern=r"^[a-z][a-z-]{0,31}$")]
    made: Annotated[float, Field(ge=0)]
    body: dict[str, JsonValue]


class Taken(Wire):
    """What became of a record at the other side."""

    id: RecordId
    fate: Literal["arrived", "refused"]
    why: Annotated[str, Field(max_length=300)] = ""
    left_out: Annotated[list[SessionId], Field(max_length=MOST_PEOPLE)] = Field(default_factory=list[SessionId])
    """Of a message that arrived: those it was for as well, and who don't get it. `why` says it for them."""


class NoteName(Wire):
    """A note by its file name and the hash of what stands in it."""

    path: Annotated[str, Field(min_length=4, max_length=200)]
    sha256: Hash
    size: Annotated[int, Field(ge=0, le=MOST_NOTE)]


class NoteNames(Wire):
    """All notes this connection shares, so what is missing here is gone there."""

    notes: Annotated[list[NoteName], Field(max_length=MOST_NOTES)]


class WantNotes(Wire):
    """Which notes to send, by their hash; as many as have room come back."""

    want: Annotated[list[Hash], Field(min_length=1, max_length=200)]


class NoteText(Wire):
    """What stands in one note."""

    sha256: Hash
    text: Annotated[str, Field(max_length=MOST_NOTE)]


class NoteTexts(Wire):
    """The notes that had room."""

    notes: Annotated[list[NoteText], Field(max_length=200)]


class Hello(Wire):
    """A workspace says how the connection stands on its side, and asks who is there."""

    state: Literal["asked", "joined"]
    notes: Hash | None = None
    """What its notes are now, in one hash, so the other side knows whether to ask for them."""
    hz: Version = ""
    chats: bool = False
    """Whether its chats may be opened from there (ADR 0243)."""
    skills: Hash | None = None
    """The same of its skills."""
    behind: Annotated[list[Behind], Field(max_length=MOST_BEHIND)] = Field(default_factory=list[Behind])
    """The other Macs that get the skills, too."""


class Does(Wire):
    """One thing the person does in the chat of a Heinzel that lives there (ADR 0243)."""

    heinzel: SessionId
    method: Literal["GET", "POST"]
    path: Annotated[str, Field(pattern=r"^[a-z][a-z/-]{1,99}$")]
    query: Annotated[dict[str, Annotated[str, Field(max_length=2_000)]], Field(max_length=10)] = Field(
        default_factory=dict[str, str]
    )
    body: Annotated[str, Field(max_length=MOST_BODY)] = ""


class Begins(Wire):
    """The first part of the answer to it: how it went and what kind of text follows."""

    status: Annotated[int, Field(ge=200, le=599)]
    media: Literal["application/json", "text/event-stream"]


class Nothing(Wire):
    """A question that needs no word."""


# What the person and the other files of hz see ------------------------------------------------------------------------


class Neighbour(BaseModel):
    """A Heinzel of another workspace, as that one said last."""

    id: SessionId = Field(description="The Heinzel, as its own workspace names it.")
    name: str = Field(description="What it is called there.")
    workspace: str = Field(description="The workspace it lives in.")
    connection: ConnectionId = Field(description="The connection to that workspace.")
    role: str = Field(description="What it is there for, in its own words; empty when that is not shared.")
    jobs: list[Job] = Field(description="Its jobs and when they run.")
    wakes: list[str] = Field(
        default_factory=list[str], description="When it wakes itself, a line for each entry of its own schedule."
    )
    look: HeinzelAppearance | None = Field(description="How it looks; none when hz here does not know the look.")
    mood: str = Field(description="How it is, in a few words; empty when that is not shared.")
    because: str = Field(description="Why it is so, in its own words.")
    tags: list[str] = Field(description="The tags it gave itself.")
    follows: list[str] = Field(description="The tags of notes it wants to hear of.")
    page: str = Field(
        description="Its page about itself: the file among the notes of its workspace; empty without one."
    )
    home: str = Field(description="The address of the workspace it lives in; signing in there is for the app.")
    path: str = Field(description="Where its chat is at that address.")
    as_of: datetime = Field(description="When that workspace said so, in UTC.")
    there: bool = Field(description="Whether that workspace answered when it was asked last.")
    heard: datetime | None = Field(default=None, description="When that workspace was last heard, in UTC.")
    chats: bool = Field(default=False, description="Whether its chat opens here, answered by its own workspace.")


class Neighbours(BaseModel):
    """The Heinzels of the other workspaces."""

    heinzels: list[Neighbour] = Field(description="Each with the workspace it lives in.")


type Together = Literal["skills", "heinzels"]
"""What a person can switch off for a workspace that shares everything: the same skills, and Heinzels that move."""


class WorkspaceView(BaseModel):
    """A connection as the person sees it."""

    id: ConnectionId = Field(description="The connection.")
    name: str = Field(description="What the other workspace is called.")
    address: str = Field(description="Where it is reached.")
    shares: Shares = Field(description="What both sides share.")
    state: Stand = Field(description="How the connection stands.")
    there: bool = Field(description="Whether it answered when it was asked last.")
    heard: datetime | None = Field(description="When it was last heard, in UTC.")
    waiting: int = Field(description="How many messages wait for it.")
    heinzels: int = Field(description="How many of its Heinzels are known here.")
    notes: int = Field(description="How many of its notes are here.")
    until: datetime | None = Field(description="Until when the code or the press that is missing has time.")
    problem: str = Field(description="What is wrong though it answers, such as an hz that needs an update; else empty.")
    handed_heinzels: list[str] = Field(description="The Heinzels of this workspace you handed over to it.")
    handed_notes: list[str] = Field(description="The notes of this workspace you handed over to it.")
    moves_heinzels: bool = Field(description="Whether a Heinzel can move there and come from there.")
    shares_skills: bool = Field(description="Whether you share your skills with it.")
    skills_there: bool = Field(description="Whether it shares its skills with this one, as heard last.")
    skills_also: list[str] = Field(description="The Macs behind it that get them, too.")
    shown: str = Field(description="Names what this says, for the press on it.")
    lets_chats: bool = Field(
        description="Whether you may open the chats of this workspace from there; only you say so."
    )
    chats_used: datetime | None = Field(description="When a chat here was last used from there, in UTC.")
    chats: Literal["closed", "open", "shut"] = Field(
        description="The chats of that workspace here: `closed` there, `open`, or `shut` by you here."
    )
    kept: int = Field(description="How many messages of yours for its Heinzels wait here.")
    facts: WorkspaceFacts | None = Field(
        default=None, description="Its version and how it does, as it said last; null before both sides said yes."
    )


class KeptMessage(BaseModel):
    """A message of yours for a Heinzel of another workspace that waits here (ADR 0243)."""

    request_id: str = Field(description="The message.")
    text: str = Field(description="What you wrote.")
    at: datetime = Field(description="When you wrote it, in UTC.")
    why: str = Field(description="Why it will not go; empty while it waits.")


class KeptMessages(BaseModel):
    """What waits here for one Heinzel of another workspace."""

    messages: list[KeptMessage] = Field(description="The messages, the oldest first.")


class Workspaces(BaseModel):
    """This workspace and the ones it is connected to."""

    name: str = Field(description="What this workspace is called at the others.")
    address: str = Field(description="Where others reach it; empty when they can't.")
    only_here: bool = Field(description="Whether only an hz on this very computer reaches that address.")
    problem: str = Field(description="Why no connection can be made now; empty when one can.")
    connections: list[WorkspaceView] = Field(description="The connections, the newest first.")
    facts: WorkspaceFacts | None = Field(default=None, description="The version of this workspace and how it does.")


class Invitation(BaseModel):
    """A code for the other workspace. It is shown once; hz keeps only what checks it."""

    id: ConnectionId = Field(description="The connection it begins.")
    code: str = Field(description="What to put into the other workspace.")
    until: datetime = Field(description="Until when it can be used, in UTC.")


class Offer(BaseModel):
    """What a code says, before anything is sent."""

    name: str = Field(description="The workspace that made it.")
    address: str = Field(description="Where it is reached.")
    shares: Shares = Field(description="What it wants to share.")
