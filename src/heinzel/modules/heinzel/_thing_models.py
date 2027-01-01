"""A file or a picture as a thing a Heinzel has: a short id, a name, a kind, and where it came from (ADR 0214).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, Field

from heinzel.modules.heinzel._picture_destination import DestinationId, ExpectedDestination
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel
from heinzel.spec._outside_files import ID

FEATURE: Final = "heinzel_things"
MOST_BYTES: Final = 20 * 1024 * 1024
MOST_DAYS: Final = 30
"""How long hz keeps a file nobody asked it to keep."""
UNSENT_HOURS: Final = 24
"""How long a file waits above the field before it goes, if its person sends it to nobody."""
AT_ONCE: Final = 10
"""How many files one message takes along."""
MOST_ABOUT: Final = 300
MOST_UNDER: Final = 120
SMALL: Final = 480
"""The longer side of the small picture a person sees, in pixels."""
LARGE: Final = 1_600
"""The same once they press it."""
_HISTORY: Final = (
    "Whether it is under git and a Heinzel can copy it here: then it reads all that was ever committed to the branch, "
    "also hidden and deleted files."
)
LOOKS: Final = 1_000
"""The longer side of a picture an AI gets, in pixels.

A picture costs (width / 28) x (height / 28) tokens on Claude: a page of paper 936, a photo 972, never more than 1,296.
That is about 0.2 cents on Claude Sonnet 5.6 and 0.01 on Claude Haiku 5.5. A phone's photo as it is would cost 4,784.
"""


def switched_on() -> bool:
    """Whether files are part of a chat here: asked by what the page calls and by what the AI gets.

    Off in an older hz whose files were replaced while it runs: it holds its own list of switches, without this one.
    """
    try:
        return users_feature_enabled(FEATURE)
    except KeyError:
        return False


type Kind = Literal["pdf", "picture", "text", "table", "folder", "file"]
type Place = Literal["chat", "mail", "web", "here"]
"""Where it came from: the person's message, their mail, a web page, or made here."""

ThingId = Annotated[str, Field(pattern=ID, description="The file, as `files` names it.")]


class Thing(BaseModel):
    """One file of a Heinzel."""

    expected_goes_to: ExpectedDestination = None
    expected_destination_id: DestinationId = None
    file: str = Field(description="Its short id.", pattern=ID)
    name: str = Field(description="What it is called.")
    kind: Kind = Field(description="pdf, picture, text, table, folder, or file: one hz can't look into.")
    bytes: int = Field(ge=0, description="How large it is.")
    pages: int | None = Field(default=None, ge=0, description="How many pages it has, if it has any.")
    width: int | None = Field(default=None, ge=1, description="A picture's width in pixels.")
    height: int | None = Field(default=None, ge=1, description="A picture's height in pixels.")
    files: int | None = Field(default=None, ge=0, description="How many files were in the folder when it was given.")
    path: str = Field(default="", description="Where the folder is on this Mac.")
    given: bool = Field(
        default=False, description="Whether the folder is this Heinzel's to use until it is taken back."
    )
    change: bool = Field(default=False, description="Whether it may change what is in the folder, and not only look.")
    says: str = Field(default="", description="What its person should know of it before they send it.")
    came_from: Place = Field(description="Where it came from: chat, mail, web, or here.")
    whose: str = Field(default="", description="More about that in a few words, such as who sent the mail.")
    came_at: AwareDatetime = Field(description="When your Heinzel got it.")
    sent: bool = Field(default=False, description="Whether it went along with a message.")
    shown: bool = Field(default=False, description="Whether it stands beside an answer.")
    kept: bool = Field(default=False, description="Whether it stays; every other file goes after 30 days.")
    about: str = Field(default="", description="What your Heinzel noted about it.")
    private: bool = Field(default=False, description="Whether it is from your mail: read only where mail may be read.")


class Shown(BaseModel):
    """A picture a Heinzel put beside an answer."""

    file: str = Field(description="The file it shows.", pattern=ID)
    page: int = Field(default=1, ge=1, description="Which page of it.")
    name: str = Field(description="What the file is called.")
    under: str = Field(default="", max_length=MOST_UNDER, description="A few words under it.")


class Added(BaseModel):
    """A file, a photo or a folder in a chat, before it is sent or with its message."""

    expected_goes_to: ExpectedDestination = None
    expected_destination_id: DestinationId = None
    id: str = Field(description="Its short id; a message takes it along by this.", pattern=ID)
    kind: Kind = Field(description="picture, pdf, text, table, folder, or file: one hz can't look into.")
    name: str = Field(description="What it is called.")
    bytes: int = Field(ge=0, description="How large it is; 0 for a folder.")
    pages: int | None = Field(default=None, description="How many pages a PDF or a text has.")
    width: int | None = Field(default=None, description="A picture's width in pixels.")
    height: int | None = Field(default=None, description="A picture's height in pixels.")
    files: int | None = Field(default=None, description="How many files the folder holds that can be read.")
    change: bool = Field(default=False, description="Whether your Heinzel may change what is in the folder.")
    says: str = Field(default="", description="One line for its person, such as what is left out; often empty.")
    preview: str = Field(default="", description="A small JPEG in base64; empty for a text, a table and a folder.")
    sent: bool = Field(default=False, description="Whether it went along with a message.")
    here: bool = Field(default=True, description="Whether hz still has it.")
    at: AwareDatetime | None = Field(default=None, description="When it was added.")
    goes_at: AwareDatetime | None = Field(default=None, description="When it goes, if nobody sends it.")


class AddedFiles(BaseModel):
    """The files of one chat."""

    files: list[Added] = Field(description="The files, photos and folders, the newest first.")


class MadeVersion(BaseModel):
    """One state of a file an answer left; hz still has it."""

    id: str = Field(description="What `made-back` takes.")
    number: int = Field(ge=1, description="Which one it is, counted from the first in this chat.")
    at: AwareDatetime = Field(description="When it was made.")
    now: bool = Field(default=False, description="Whether the file is this one now, as far as hz changed it.")


class MadeFile(BaseModel):
    """A file that the commands of one answer made, changed or removed (ADR 0232)."""

    id: str = Field(description="What `made-undo` takes.")
    name: str = Field(description="What it is called.")
    where: str = Field(description="The folder it is in, such as `Files / 2026`.")
    what: Literal["made", "changed", "removed"] = Field(description="What became of it in this answer.")
    thing: Added | None = Field(
        default=None, description="The file as this answer left it, to open and to save; none when hz did not keep it."
    )
    can_undo: bool = Field(default=False, description="Whether what it was before this answer can be brought back.")
    undone: bool = Field(default=False, description="Whether its person has brought that back.")
    version: int = Field(default=1, ge=1, description="Which state of the file this is, counted in this chat.")
    versions: list[MadeVersion] = Field(
        default_factory=list[MadeVersion],
        description="All states hz has of it, the newest first; only on its newest card, and only if there are two.",
    )


class SavedFile(BaseModel):
    """A file to save on the device of its person."""

    name: str = Field(description="What it is called.")
    content: str = Field(description="The file in base64.")


class FolderGiven(BaseModel):
    """A folder its person gave to a Heinzel."""

    path: str = Field(description="Where it is on this computer.")
    name: str = Field(description="What it is called.")
    change: bool = Field(description="Whether the Heinzel may change what is in it; else it only looks.")
    why: str = Field(default="", description="Why it can't be used now, such as that it was moved; empty if it can.")
    history: bool = Field(default=False, description=_HISTORY)


class FoldersGiven(BaseModel):
    """The folders one Heinzel was given, in the order they were given."""

    machine: str = Field(description="What the computer is called they are on.")
    folders: list[FolderGiven] = Field(description="The folders.")


class Adding(BaseModel):
    """What can be added to a chat here now, asked once when the menu opens."""

    pictures: bool = Field(description="Whether this chat's AI takes photos, on this computer.")
    pictures_why: str = Field(default="", description="Why not, in a sentence; empty if it does.")
    folders: bool = Field(description="Whether a folder can be added.")
    folders_why: str = Field(default="", description="Why not, in a sentence; empty if one can.")
    most_bytes: int = Field(description="How large one file may be.")
    most_files: int = Field(description="How many things one message takes along.")
    accept: list[str] = Field(description="The media types that can be opened.")
    endings: list[str] = Field(description="The endings of files that can be opened, such as `.pdf`.")
    destination_id: DestinationId = None
    binds_goes_to: bool | None = Field(
        default=None, description="Whether file-add can bind a picture to this named AI destination."
    )
    goes_to: str = Field(description="The company whose AI reads what is sent; empty if none works here now.")
    machine: str = Field(description="What the computer is called whose folders are offered.")


class FileView(BaseModel):
    """One page of a file, for its person."""

    id: str = Field(description="The file.")
    name: str = Field(description="What it is called.")
    page: int = Field(description="Which page this is.")
    pages: int = Field(description="How many there are.")
    picture: str = Field(default="", description="The page as a JPEG in base64, drawn anew by hz; empty for a text.")
    width: int = Field(default=0, description="Its width in pixels.")
    height: int = Field(default=0, description="Its height in pixels.")
    text: str = Field(default="", description="The page of a text or a table.")


class Folder(BaseModel):
    """One folder in a list."""

    name: str = Field(description="What it is called.")
    path: str = Field(description="Where it is.")


class Folders(BaseModel):
    """One folder of this Mac, and the folders in it; never the name of a file."""

    machine: str = Field(description="What the computer is called whose folder this is.")
    name: str = Field(description="What the folder is called.")
    path: str = Field(description="Where it is.")
    parent: str | None = Field(default=None, description="The folder above it; none for the first one.")
    files: int = Field(description="How many files in it can be read, also in the folders below; at most 5,000.")
    folders: list[Folder] = Field(description="The folders in it.")
    closed: str = Field(default="", description="Why it can't be opened, in a sentence; empty if it can.")
    history: bool = Field(default=False, description=_HISTORY)


__all__ = [
    "AT_ONCE",
    "FEATURE",
    "LARGE",
    "LOOKS",
    "MOST_ABOUT",
    "MOST_BYTES",
    "MOST_DAYS",
    "MOST_UNDER",
    "SMALL",
    "UNSENT_HOURS",
    "Added",
    "AddedFiles",
    "Adding",
    "FileView",
    "Folder",
    "Folders",
    "Kind",
    "MadeFile",
    "Place",
    "SavedFile",
    "Shown",
    "Thing",
    "ThingId",
]
