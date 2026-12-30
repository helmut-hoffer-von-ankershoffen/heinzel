"""What a person does with the files a note links: look at one, save it, and pick one for a note (ADR 0266).

Only the person whose hz it is, in the app; no agent. A page names a file by its way in `Files`, and hz opens nothing
outside of that folder. A picture is drawn anew, as every picture the app shows, so the page never gets the file itself.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_file_links",
    "heinzel.modules.heinzel._note_files",
    "heinzel.modules.heinzel._point_index",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_journal",
]

import base64
import time
from typing import Annotated, Final, cast

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_file_links import PICTURES, as_typed
from heinzel.modules.heinzel._note_files import SharedFiles
from heinzel.modules.heinzel._point_index import Names, best, kept
from heinzel.modules.heinzel._shared_space import FILES, NOTES
from heinzel.modules.heinzel._thing_journal import open_file, told_by_its_bytes
from heinzel.modules.heinzel._thing_models import LARGE, FileView, SavedFile
from heinzel.spec._model import BaseModel

HEADS: Final = frozenset({"web"})
IN_A_NOTE: Final = 1_200
"""The longer side of a picture as it stands in a note, in pixels."""
_WAIT: Final = 1.0
FilePath = Annotated[str, Field(min_length=1, max_length=1_000, description="The file, from `Files` on.")]


class FileToLink(BaseModel):
    """A file that can go into a note."""

    path: str = Field(description="Where it is, from `Files` on.")
    name: str = Field(description="What it is called.")
    folder: str = Field(description="The folder it is in, from `Files` on; empty for `Files` itself.")
    picture: bool = Field(description="Whether a note shows it as a picture.")
    link: str = Field(description="What to write into the note.")


class FilesToLink(BaseModel):
    """Files that can go into a note."""

    files: list[FileToLink] = Field(description="The best match first; without words the newest.")
    more: bool = Field(description="Whether hz still looks through the folders; ask again then.")


def _book(current: CurrentUser, kernel: Kernel) -> NoteBook:
    """The notes of the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you open the files in your notes, and no agent does it for you"
        raise HeinzelError(msg) from None
    return NoteBook(kernel)


def _seen(raw: bytes, name: str, path: str, page: int, longest: int) -> FileView:
    """One page of a file, drawn anew or as text.

    Raises:
        HeinzelError: If there is no such page, or hz can't open such a file.
    """
    view = FileView(id=path, name=name, page=page, pages=1)
    try:
        kind = told_by_its_bytes(raw, name)
        if kind in {"text", "table"}:
            pages = open_file(raw, name).pages()
            if page <= len(pages):
                return view.model_copy(update={"pages": len(pages), "text": pages[page - 1]})
            msg = "It has no such page"
            raise HeinzelError(msg)
        if kind == "pdf":
            count, drawn = fence.pdf_text(raw)[0], fence.pdf_page(raw, page, longest)
        else:
            count, drawn = 1, fence.picture(raw, cast("fence.Opens", kind), longest)
    except fence.UnreadableError as exc:
        msg = f"hz can't show this file: {exc}"
        raise HeinzelError(msg) from None
    picture = base64.b64encode(drawn.jpeg).decode("ascii")
    seen = {"pages": count, "picture": picture, "width": drawn.width, "height": drawn.height}
    return view.model_copy(update=seen)


def register_note_file_operations(module: Module) -> None:
    """Declare how a person sees and picks the files in their notes."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def note_file(
        current: CurrentUser,
        kernel: Kernel,
        path: FilePath,
        page: Annotated[int, Field(ge=1, description="Which page.")] = 1,
        large: Annotated[bool, Field(description="Large, to look at it alone; else as it stands in a note.")] = False,
    ) -> FileView:
        """Show one page of a file that a note links, as a picture hz drew anew, or as text."""
        raw, name = SharedFiles(_book(current, kernel).folder.root).opened(path)
        return _seen(raw, name, path, page, LARGE if large else IN_A_NOTE)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def note_file_whole(current: CurrentUser, kernel: Kernel, path: FilePath) -> SavedFile:
        """Give a file that a note links whole, to save it on this device."""
        raw, name = SharedFiles(_book(current, kernel).folder.root).opened(path)
        return SavedFile(name=name, content=base64.b64encode(raw).decode("ascii"))

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def note_files(
        current: CurrentUser,
        kernel: Kernel,
        words: Annotated[str, Field(max_length=100, description="Words of the name; none for the newest.")] = "",
        note: Annotated[str, Field(max_length=100, description="The note it is for; empty for a new one.")] = "",
        limit: Annotated[int, Field(ge=1, le=50, description="How many at most.")] = 30,
    ) -> FilesToLink:
        """List shared files by name, each with the link that puts it into a note."""
        book = _book(current, kernel)
        if book.folder.root.name != NOTES:
            return FilesToLink(files=[], more=False)
        here = book.folder.own
        if note:
            with book.looking() as look:
                here = book.open(look, note).note.folder
        top = (book.folder.root.parent / FILES).resolve()
        names = kept(("files", top), lambda: Names(top))
        names.begin()
        more = names.wait(time.monotonic() + _WAIT)
        there = [each for each in names.entries if not each.folder]
        found = list[FileToLink]()
        for _, each in best(there, words, limit):
            picture = each.name.rpartition(".")[2].lower() in PICTURES
            found.append(
                FileToLink(
                    path=each.path,
                    name=each.name,
                    folder=each.path.rpartition("/")[0],
                    picture=picture,
                    link=as_typed(each.path, here, shows=picture),
                )
            )
        return FilesToLink(files=found, more=more)


__all__ = ["register_note_file_operations"]
