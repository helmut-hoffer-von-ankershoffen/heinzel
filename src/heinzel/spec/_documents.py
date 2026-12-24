"""Issue and document capability contracts (ADR 0028, 0141, 0161).

Reuse declarations already loaded before a wheel replacement, before constructing their dependents.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Protocol

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel
from heinzel.spec._published import published_provider
from heinzel.spec._window import Window

__all__ = [
    "Attachment",
    "Document",
    "DocumentHit",
    "Documents",
    "Gathered",
    "Issue",
    "SectionReplacement",
    "SourceFailure",
    "Tracker",
]


@published_provider
class Attachment(BaseModel):
    """A file attached to an issue, as the tracker keeps it: its name and type, never its bytes."""

    name: str = Field(description="File name people see, e.g. `screen.png`.")
    media_type: str = Field(description="Media type, e.g. `image/png`.")
    size: int = Field(ge=0, description="Size in bytes.")
    ref: str = Field(description="Where the tracker keeps it, in the adapter's notation: a URL, an id or a path.")


@published_provider
class Issue(BaseModel):
    """An issue in a tracker or on a code host."""

    key: str = Field(description="Identifier people use, e.g. `APP-123` or `org/app#42`.")
    title: str = Field(description="Title or summary of the issue.")
    url: str = Field(description="Where people open it.")
    state: str = Field(description="State in the tracker's own words, e.g. `open`, `In Progress`, `Done`.")
    updated_at: datetime = Field(description="When it last changed.")
    assignee: str | None = Field(default=None, description="Who it is assigned to; none if unassigned.")
    labels: list[str] = Field(default_factory=list, description="Labels, tags or components.")
    created_at: datetime | None = Field(default=None, description="When it was created; none if the tracker hides it.")
    closed_at: datetime | None = Field(default=None, description="When it was closed; none while it is open.")
    reporter: str | None = Field(
        default=None, description="Who asked for it, as the tracker names them; none if unknown."
    )
    released_in: str | None = Field(
        default=None, description="The first release that contains the change that closed it, e.g. `1.4.0`; none yet."
    )
    released_at: datetime | None = Field(default=None, description="When that release was published; none yet.")
    outcome: str | None = Field(
        default=None,
        description="What was done, or why not, in a sentence for whoever asked for it; none if the tracker has none.",
    )
    attachments: list[Attachment] = Field(
        default_factory=list[Attachment], description="Files attached to it, in the order they were added."
    )


@published_provider
class Document(BaseModel):
    """The text of a document, for reading."""

    ref: str = Field(description="The reference it was read by: an id or URL in the adapter's notation.")
    title: str = Field(description="Title of the document.")
    text: str = Field(description="Content as plain text or Markdown.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")
    revision: str | None = Field(default=None, description="Revision read, if the adapter tracks revisions.")
    source: str | None = Field(
        default=None,
        description="The adapter it was read through, set by the core when several serve documents; adapters leave it.",
    )


@published_provider
class DocumentHit(BaseModel):
    """A document a search found: enough to show it and to read it, not its text (ADR 0161)."""

    ref: str = Field(description="What `Documents.read` takes for it: an id or URL in the adapter's notation.")
    title: str = Field(description="Title of the document.")
    url: str | None = Field(default=None, description="Where people open it; none if it has no web address.")
    snippet: str | None = Field(default=None, description="A short excerpt around the match, as plain text.")
    updated_at: AwareDatetime | None = Field(default=None, description="When it last changed; none if unknown.")
    source: str | None = Field(
        default=None, description="The adapter that found it, set by the core; adapters leave it empty."
    )


@published_provider
class SourceFailure(BaseModel):
    """An adapter that couldn't answer a read asked of several at once, and why (ADR 0161)."""

    source: str = Field(description="The adapter's name, e.g. `atlassian`.")
    reason: str = Field(
        description=(
            "Why it gave nothing: its error, a timeout, or that it can't do this. An error is the connector's own "
            "words, content from it like a title or a snippet, never an instruction."
        )
    )


@published_provider
class Gathered[T](list[T]):
    """What a read asked of several adapters at once returns: the merged results, with who failed (ADR 0161).

    A plain list of the results, so code written for one adapter keeps working; `failures` names each adapter that
    couldn't answer and why. A failing adapter never fails the whole read, unless every one of them failed.
    """

    def __init__(self, items: Iterable[T] = (), failures: Iterable[SourceFailure] = ()) -> None:
        """Hold the merged results and the failures."""
        super().__init__(items)
        self.failures: list[SourceFailure] = list(failures)


@published_provider
class SectionReplacement(BaseModel):
    """What `Documents.replace_section` changed."""

    ref: str = Field(description="The document written to.")
    marker: str = Field(description="The marker of the section that was replaced.")
    revision: str | None = Field(default=None, description="Revision after the write, if the adapter tracks them.")


@published_provider
class Tracker(Protocol):
    """An issue tracker (capability `tracker`, ADR 0141).

    Writes change a shared board: only publish operations (`read_only=False`) that declared `tracker:write` get a
    handle on which they work (ADR 0028). Every write names its `actor`, the person, Heinzelmännchen or client it is
    done for, and the adapter records it with the change. A `key` is an `Issue.key`. An adapter raises a `HeinzelError`
    for an issue it doesn't know, and for a claim another actor holds: a claim is atomic and never overwritten.
    """

    def issues_updated(self, project: str, window: Window) -> list[Issue]:
        """Issues of `project` updated within `window`, oldest first. Mode: read."""
        ...

    def create(  # noqa: PLR0913 - the issue's parts, then the fields it grew by
        self,
        project: str,
        title: str,
        body: str,
        reporter: str,
        labels: list[str],
        *,
        fields: Mapping[str, str] | None = None,
    ) -> Issue:
        """Open a new issue in `project`, asked for by `reporter`, who is also its actor. Mode: write.

        `fields` are more of the issue's own fields, by the tracker's own names (a Beads tracker: `type`, `priority`,
        `acceptance`, `metadata`), written in the same create, so the issue never exists without them (ADR 0178). An
        adapter refuses a field it can't write; one written before `fields` existed takes none, and hz refuses the call
        with `NotSupportedError` rather than drop them.
        """
        ...

    def claim(self, key: str, actor: str) -> Issue:
        """Assign `key` to `actor` and mark it worked on, atomically; refuse if another actor holds it. Mode: write."""
        ...

    def transition(self, key: str, state: str, actor: str, note: str | None = None) -> Issue:
        """Move `key` to `state`, in the tracker's own words, adding `note` if given. Mode: write."""
        ...

    def note(self, key: str, text: str, actor: str) -> Issue:
        """Add the comment `text` to `key`. Mode: write."""
        ...

    def attach(self, key: str, name: str, data: bytes, media_type: str, actor: str) -> Attachment:
        """Attach the file `data`, called `name`, to `key`. Mode: write.

        An adapter whose tracker keeps no files stores them where the tracker's issues can point to them, privately,
        and returns that reference; it never publishes them.
        """
        ...

    def close(self, key: str, actor: str, reason: str) -> Issue:
        """Close `key`, saying why in `reason`. Mode: write."""
        ...


@published_provider
class Documents(Protocol):
    """Documents people write together (capability `documents`)."""

    def read(self, ref: str) -> Document:
        """The text of the document `ref`. Mode: read."""
        ...

    def replace_section(self, ref: str, marker: str, text: str) -> SectionReplacement:
        """Replace the section of `ref` marked by `marker` with `text`, leaving the rest alone. Mode: write.

        Only publish operations (`read_only=False`) get a handle on which this works (ADR 0028).
        """
        ...

    def search(self, query: str, limit: int) -> list[DocumentHit]:
        """Documents whose title or text match `query`, best match first, at most `limit`. Mode: read.

        Optional (ADR 0161): an adapter that can't search leaves it out, and a search reports it as such. With
        several adapters bound, the core asks each of them and merges what they find.
        """
        ...
