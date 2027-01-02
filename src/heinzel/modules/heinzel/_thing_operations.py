"""Adding a file, a photo or a folder to a chat: what its person does before they send (ADR 0214).

Only the person uses these, never an agent: a list of folders and what is in a file are nobody else's business. (An
agent that may read a chat sees with a message what its files are called, of what kind and how large they are.) A file
goes to the AI only with the message that takes it along, and a folder is read only after that.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._picture_destination",
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._thing_fence",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._user_chat",
]

import base64
import binascii
from pathlib import Path
from typing import Annotated, Final

from pydantic import Field, JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._picture_destination import (
    CLAUDE_FILES,
    UNKNOWN,
    DestinationId,
    ExpectedDestination,
    PictureDestination,
    may_read_picture,
)
from heinzel.modules.heinzel._repository_copy import can_be_copied
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._thing_fence import can_open
from heinzel.modules.heinzel._thing_folder import Seen, beginning, look, machine, why_closed
from heinzel.modules.heinzel._thing_journal import ThingJournal, added, tidy_all
from heinzel.modules.heinzel._thing_models import (
    AT_ONCE,
    LARGE,
    MOST_BYTES,
    SMALL,
    Added,
    AddedFiles,
    Adding,
    FileView,
    Folder,
    FolderGiven,
    Folders,
    FoldersGiven,
    Thing,
    ThingId,
    switched_on,
)
from heinzel.modules.heinzel._user_chat import UserChatService

HEADS: Final = frozenset({"web"})
"""The app only: at a terminal nothing waits above a field."""
Identity = Annotated[SessionId, Field(description="The Heinzel whose chat it is.")]
_ENCODED: Final = 4 * (MOST_BYTES // 3 + 1)
_BODY: Final = _ENCODED + 4096
_PICTURES: Final = ("image/jpeg", "image/png", "image/webp")
_TEXTS: Final = (
    ".txt .md .markdown .csv .tsv .json .yaml .yml .toml .xml .html .css .ini .log .tex .srt .ics "
    ".py .js .ts .tsx .jsx .swift .java .kt .c .h .cpp .cs .go .rs .rb .php .sh .sql .r"
)
_OFF: Final = "Files in a chat are switched off; you switch them on in Settings, Heinzels"
_NOT_A_MAC: Final = "hz can open photos and PDFs only on a Mac so far; texts and tables work here"
_NO_AI: Final = "No AI works here now, so nobody would look at it. Settings, AI access shows what is missing."


def _person_only(current: CurrentUser) -> None:
    """Hold to the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you add files to your chats and see what is in them, and no agent does it for you"
        raise HeinzelError(msg) from None


def _for_its_person(current: CurrentUser) -> None:
    """Hold to the switch, and to the person whose hz it is.

    Raises:
        HeinzelError: If files are switched off, or somebody else asks.
    """
    if not switched_on():
        raise HeinzelError(_OFF)
    _person_only(current)


def _mine(current: CurrentUser, service: SessionCrud, session: str) -> ThingJournal:
    """The files of one of the person's own Heinzels."""
    _for_its_person(current)
    return ThingJournal(service, session)


def _with_preview(files: ThingJournal, thing: Thing) -> Added:
    try:
        return added(thing, files.picture(thing, 1, SMALL) if thing.kind in {"pdf", "picture"} else None)
    except HeinzelError:
        return added(thing)  # its text can be read, and only the small picture of it is missing


def _company(chat: UserChatService, session: str) -> "tuple[PictureDestination, str]":
    """The company whose AI answers in this chat now, or why none does."""
    try:
        if (plugin := chat.plugin_selected(session)) is not None:
            return plugin.destination, ""
        return (CLAUDE_FILES, "") if chat.claude_level(session) is not None else (UNKNOWN, _NO_AI)
    except HeinzelError as exc:
        return UNKNOWN, str(exc)


def _whole(content: str) -> bytes:
    """The bytes of an added file.

    Raises:
        HeinzelError: If it did not arrive whole.
    """
    try:
        return base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError):
        msg = "The file did not arrive whole. Add it again."
        raise HeinzelError(msg) from None


def _view(files: ThingJournal, file: str, page: int, edge: int) -> FileView:
    """One page of it.

    Raises:
        HeinzelError: If there is no such page.
    """
    thing = files.get(file)
    if thing.kind in {"pdf", "picture"}:
        seen = files.picture(thing, page, edge)
        picture = base64.b64encode(seen.jpeg).decode("ascii")
        whole = FileView(id=file, name=thing.name, page=page, pages=thing.pages or 1)
        return whole.model_copy(update={"picture": picture, "width": seen.width, "height": seen.height})
    if thing.kind in {"folder", "file"}:
        msg = "A folder has no page to show" if thing.kind == "folder" else "hz can't look into this file; save it"
        raise HeinzelError(msg)
    pages = files.opened(thing).pages()
    if page > len(pages):
        msg = "It has no such page"
        raise HeinzelError(msg)
    return FileView(id=file, name=thing.name, page=page, pages=len(pages), text=pages[page - 1])


def _folders(seen: Seen, *, copies: bool) -> Folders:
    return Folders(
        machine=machine(),
        name=seen.name,
        path=seen.path,
        parent=seen.parent,
        files=seen.files,
        folders=[Folder(name=name, path=path) for name, path in seen.folders],
        closed=seen.closed,
        history=copies and not seen.closed and can_be_copied(Path(seen.path)),
    )


def register_thing_operations(module: Module) -> None:
    """Declare what a person adds to a chat."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def adding(current: CurrentUser, chat: UserChatService, session_id: Identity) -> Adding:
        """Say what can be added to this chat now: which files, how large, and which AI company reads them."""
        _person_only(current)
        destination, why = _company(chat, session_id) if switched_on() else (UNKNOWN, _OFF)
        return Adding(
            pictures=not why and can_open(),
            pictures_why=why or ("" if can_open() else _NOT_A_MAC),
            folders=not why,
            folders_why=why,
            most_bytes=MOST_BYTES,
            most_files=AT_ONCE,
            accept=[*(_PICTURES if can_open() else ()), *(["application/pdf"] if can_open() else []), "text/plain"],
            endings=[*([".jpg", ".jpeg", ".png", ".webp", ".pdf"] if can_open() else []), *_TEXTS.split()],
            goes_to=destination.label,
            binds_goes_to=bool(destination.id),
            destination_id=destination.id or None,
            machine=machine(),
        )

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", request_body_limit=_BODY
    )
    def file_add(  # noqa: PLR0913, PLR0917 - the upload and its optional destination
        current: CurrentUser,
        service: SessionCrud,
        chat: UserChatService,
        session_id: Identity,
        name: Annotated[str, Field(min_length=1, max_length=300, description="What the file is called.")],
        content: Annotated[str, Field(max_length=_ENCODED, description="The file in base64.")],
        expected_goes_to: ExpectedDestination = None,
        expected_destination_id: DestinationId = None,
    ) -> Added:
        """Add one file or photo to the next message of this chat; the AI gets it when you send.

        Raises:
            HeinzelError: If the recipient the person chose is missing or has changed.
        """
        files = _mine(current, service, session_id)
        destination = None
        if expected_goes_to is not None or expected_destination_id is not None:
            destination, _ = _company(chat, session_id)
            if destination.label != expected_goes_to or not may_read_picture(expected_destination_id, destination.id):
                msg = "The AI destination changed or could not be verified. Choose the picture again."
                raise HeinzelError(msg)
        files.tidy()
        return _with_preview(files, files.take(_whole(content), name, "chat", destination=destination))

    @module.job(schedule="23 */6 * * *", name="files-tidy", timeout="5m")
    def files_tidy(service: SessionCrud) -> JsonValue:
        """Delete the files nobody sent within a day, and those nobody kept."""
        return {"bytes": tidy_all(service)}

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def file_drop(current: CurrentUser, service: SessionCrud, session_id: Identity, file: ThingId) -> AddedFiles:
        """Take a file, photo or folder away: hz deletes what it kept, and your Heinzel can't open it any more."""
        _person_only(current)  # also once the switch is off again: what is here must not stay for that
        files = ThingJournal(service, session_id)
        if any(each.file == file for each in files.all()):
            files.drop(file)
        return AddedFiles(files=[added(each) for each in files.waiting()])

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def files(
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        unsent: Annotated[bool, Field(description="Only what waits for the next message.")] = False,
    ) -> AddedFiles:
        """List the files, photos and folders of this chat, the newest first."""
        _person_only(current)
        found = ThingJournal(service, session_id)
        return AddedFiles(files=[added(each) for each in (found.waiting() if unsent else found.all())])

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def file_view(  # noqa: PLR0913, PLR0917 - whose, which file, which page, how large
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        file: ThingId,
        page: Annotated[int, Field(ge=1, description="Which page.")] = 1,
        large: Annotated[bool, Field(description="Large, to read it; else small, for a tile.")] = False,
    ) -> FileView:
        """Show one page of a file of this chat, as a picture hz drew anew, or as text."""
        return _view(_mine(current, service, session_id), file, page, LARGE if large else SMALL)


FolderPath = Annotated[str, Field(min_length=1, max_length=2000, description="The folder, as `folders` names it.")]


def _given(kernel: Kernel, service: SessionCrud, session: str) -> FoldersGiven:
    """What stands on its page; nothing while files are switched off here, for then none of them is open.

    One under git says so here too: it may have been given before Heinzels could make copies (ADR 0224).
    """
    folders, copies = list[FolderGiven](), Commands.able(kernel, service)
    for each in ThingJournal(service, session).folders() if switched_on() else []:
        why = why_closed(each.path)
        history = copies and not why and can_be_copied(Path(each.path))
        folders.append(FolderGiven(path=each.path, name=each.name, change=each.change, why=why, history=history))
    return FoldersGiven(machine=machine(), folders=folders)


def register_folder_operations(module: Module) -> None:
    """Declare how a person gives a folder to a chat."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def folders(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        path: Annotated[
            str | None, Field(max_length=2000, description="Which folder; none for your home folder.")
        ] = None,
    ) -> Folders:
        """List the folders in one folder of this computer; it names no file."""
        _for_its_person(current)
        return _folders(look(path) if path else beginning(), copies=Commands.able(kernel, service))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def folder_add(
        current: CurrentUser,
        service: SessionCrud,
        session_id: Identity,
        path: FolderPath,
        change: Annotated[
            bool, Field(description="Whether it may change what is in there, and not only look.")
        ] = False,
    ) -> Added:
        """Give this Heinzel a folder and add it to the next message; it may use it until you take it back."""
        return added(_mine(current, service, session_id).give(path, change=change))

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def given_folders(kernel: Kernel, current: CurrentUser, service: SessionCrud, session_id: Identity) -> FoldersGiven:
        """List the folders you gave this Heinzel, and what it may do in each."""
        _person_only(current)
        return _given(kernel, service, session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def give_folder(
        kernel: Kernel,
        service: SessionCrud,
        session_id: Identity,
        path: FolderPath,
        change: Annotated[bool, Field(description="Whether it may change what is in there, and not only look.")],
    ) -> FoldersGiven:
        """Say whether this Heinzel may change what is in a folder you gave it, or only look."""
        _mine(kernel.resolve(CurrentUser), service, session_id).let_change(path, change=change)
        return _given(kernel, service, session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def take_folder(
        kernel: Kernel, current: CurrentUser, service: SessionCrud, session_id: Identity, path: FolderPath
    ) -> FoldersGiven:
        """Take back a folder you gave this Heinzel; nothing in the folder changes."""
        _person_only(current)  # also once the switch is off again: what was given must not stay for that
        ThingJournal(service, session_id).take_back(path)
        return _given(kernel, service, session_id)


__all__ = ["register_folder_operations", "register_thing_operations"]
