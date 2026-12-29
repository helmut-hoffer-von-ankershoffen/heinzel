"""Files in a person's cloud folder (capability `files`, ADR 0248): find, read, make, change, move and trash them.

It stands beside `documents`, which only reads and may be served by several connectors at once: a file that is made or
changed needs one address. No method deletes for good, and none shares a file with anybody.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Literal, Protocol, Self

from pydantic import AwareDatetime, Field, model_validator

from heinzel.spec._model import BaseModel

FileKind = Literal["document", "table", "slides", "text", "folder", "other"]
"""`text` is a plain file; `other` is anything hz can name, move and trash, but not read or write."""
Cell = str | int | float | bool
"""What a cell holds. A model writes words; what a cell held before keeps its type."""


class StoredFile(BaseModel):
    """A file or a folder, without what is in it. Its title may be a stranger's words."""

    ref: str = Field(description="Its id in the adapter's notation; every other method takes it.")
    title: str = Field(description="Its name.")
    kind: FileKind = Field(description="What it is.")
    url: str = Field(description="Where people open it.")
    folder: str | None = Field(default=None, description="The folder it is in; none at the top, or if unknown.")
    updated_at: AwareDatetime | None = Field(default=None, description="When it last changed; none if unknown.")
    revision: str = Field(default="", description="Changes whenever its content does; a change names the one seen.")
    mine: bool = Field(default=False, description="Whether it belongs to the person.")
    others: bool = Field(default=True, description="Whether somebody else can open it; true if unknown.")
    trashed: bool = Field(default=False, description="Whether it is in the trash.")
    changeable: bool = Field(default=False, description="Whether this sign-in may change it.")


class FileContent(BaseModel):
    """What is in a file: text, or the rows of a table. All of it may be a stranger's words."""

    file: StoredFile = Field(description="The file as it was when it was read.")
    text: str = Field(default="", description="A document or slides as Markdown, a plain file as it is.")
    rows: list[list[str]] = Field(default_factory=list[list[str]], description="A table's first sheet, row by row.")
    cut: bool = Field(default=False, description="Whether there is more than was read.")


class FileDraft(BaseModel):
    """A file or a folder to make."""

    title: str = Field(min_length=1, max_length=200, description="Its name.")
    kind: FileKind = Field(description="What it becomes.")
    folder: str | None = Field(default=None, description="The folder it goes into; none for the top.")
    text: str = Field(default="", max_length=60_000, description="Markdown; for slides each `# ` begins the next one.")
    rows: list[list[str]] = Field(default_factory=list[list[str]], max_length=500, description="A table's rows.")

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if self.kind == "other":
            msg = "a file of this kind can't be made"
            raise ValueError(msg)
        if (self.rows and self.kind != "table") or (self.text and self.kind in {"table", "folder"}):
            msg = "a table has rows, a folder has nothing in it, everything else has text"
            raise ValueError(msg)
        return self


class FileChange(BaseModel):
    """One change: its name, its folder, one passage, or some cells. What is not given stays."""

    title: str | None = Field(default=None, min_length=1, max_length=200, description="Its new name.")
    folder: str | None = Field(default=None, description="The folder it moves to; an empty text is the top.")
    find: str = Field(default="", max_length=20_000, description="The passage to replace, exactly; empty: at the end.")
    put: str | None = Field(default=None, max_length=60_000, description="What stands there then; empty removes it.")
    at: str = Field(default="", pattern=r"^(?:[A-Z]{1,3}[1-9][0-9]{0,5})?$", description="The first cell, e.g. `B3`.")
    rows: list[list[Cell]] = Field(
        default_factory=list[list[Cell]], max_length=500, description="Cells from `at` on; without it, new rows below."
    )
    was: list[list[Cell]] = Field(
        default_factory=list[list[Cell]], max_length=500, description="What these cells must hold now; empty: anything."
    )
    exact: bool = Field(
        default=False,
        description="Whether it is written just as it is given, as in the change that takes one back; else a plain "
        "number in words becomes a number, so that a sum counts it. Without `find` the file must be empty then.",
    )

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if self.title is None and self.folder is None and self.put is None and not self.rows:
            msg = "the change changes nothing"
            raise ValueError(msg)
        if self.put is not None and self.rows:
            msg = "change either a passage or cells"
            raise ValueError(msg)
        return self


class FileChanged(BaseModel):
    """What a change made of a file, and the change that takes it back."""

    file: StoredFile = Field(description="The file as it is now.")
    back: FileChange = Field(description="Given to `change`, the file is as it was before, to the last digit.")


class Files(Protocol):
    """The files of a person (capability `files`).

    A change names the `revision` it was decided on, and an adapter refuses with a `HeinzelError` when the file has
    changed since. Without one, what the change says must stand there decides: its passage, or `was`. The change that
    takes a passage back names what stands around it too, so that it fits that one place and does nothing twice; what
    can't be taken back is refused before anything is written. What a change does not name stays byte by byte; an
    adapter that can't keep it so refuses. A `ref` is a
    `StoredFile.ref`, or the address a person sees.
    """

    def find(self, query: str, limit: int, folder: str) -> list[StoredFile]:
        """Files whose name or text has `query`, newest first; with a `folder`, only those in it. Mode: read.

        An empty `query` lists the folder, or the files that changed last.
        """
        ...

    def look(self, ref: str) -> StoredFile:
        """One file without its content. Mode: read."""
        ...

    def content(self, ref: str) -> FileContent:
        """One file with what is in it. Mode: read."""
        ...

    def make(self, draft: FileDraft) -> StoredFile:
        """Make a file or a folder nobody else can open, unless its folder is shared. Mode: write."""
        ...

    def change(self, ref: str, change: FileChange, revision: str) -> FileChanged:
        """Change a file as `change` says, all of it or nothing. Mode: write."""
        ...

    def trash(self, ref: str) -> StoredFile:
        """Put a file or a folder into the trash, from which `untrash` brings it back. Mode: write."""
        ...

    def untrash(self, ref: str) -> StoredFile:
        """Bring it back from the trash. Mode: write."""
        ...


__all__ = ["FileChange", "FileChanged", "FileContent", "FileDraft", "FileKind", "Files", "StoredFile"]
