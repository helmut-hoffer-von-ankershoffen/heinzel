"""Keeps what a Heinzel made in its control journal: each version is a record, and Undo writes one too (ADR 0238).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._artifact_models import (
    GIVEN,
    MAX_ARTIFACTS,
    MAX_POINTS,
    Artifact,
    Given,
    GivenLine,
    Page,
    Shows,
)
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._native_repeat import stopped
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionWriter

ARTIFACT_SAVED: Final = "artifact.saved"
"""An artifact, new or changed; the newest one of its id counts."""
ARTIFACT_REMOVED: Final = "artifact.removed"
ARTIFACT_VALUE: Final = "artifact.value"
"""Only a new value of one that shows what its Heinzel says: no version, and nothing to undo."""
_REPEATS: Final = "may_repeat"
"""On a version somebody else made of one whose words were written after reading: they are still those words."""
_LOOK: Final = "look"
"""What a page looks like, as a digest: the answer that changed it last is the one it stands below."""
_DRAWN: Final = {"faces", "memory", "paint"}
NO_ARTIFACT: Final = "There is no such widget"


@dataclass(frozen=True, slots=True)
class Kept:
    """An artifact as it stands, and its record."""

    artifact: Artifact
    event: SessionEvent
    version: int
    stored: Artifact
    """As its last version says, without the values said since."""
    since: int
    """The values said after this record count."""
    shown_in: str | None
    """The turn whose answer it stands below: the first one that made it look as it does now."""
    turns: tuple[str, ...]
    """The turns that made or changed it, the oldest first."""
    repeats: bool
    """Whether its words, or a value said since, may be a stranger's or repeat what its Heinzel read (ADR 0193)."""


def words_of_others(event: SessionEvent) -> bool:
    """Whether the words of this version were written after reading; a new size or an Undo doesn't make them clean."""
    return event.data.get("after_reading") is True or event.data.get(_REPEATS) is True


def standing_records(events: Iterable[SessionEvent]) -> dict[str, tuple[SessionEvent, int]]:
    """The newest record of each artifact that is there, and which version it is, the oldest artifact first."""
    found, versions = dict[str, SessionEvent](), dict[str, int]()
    for event in events:
        of = event.data.get("artifact_id")
        if not isinstance(of, str):
            continue
        if event.kind == ARTIFACT_SAVED:
            found[of], versions[of] = event, versions.get(of, 0) + 1
        elif event.kind == ARTIFACT_REMOVED:
            found.pop(of, None)
    return {of: (event, versions[of]) for of, event in found.items()}


def write_artifact(  # noqa: PLR0913 - a version, and what of the one before still counts
    writer: "SessionWriter",
    artifact: Artifact,
    marks: "dict[str, JsonValue]",
    turn: str | None = None,
    *,
    others: bool = False,
    since: int | None = None,
) -> None:
    """One more version, into a journal that is open already.

    `others`: whether it is made of one whose words may be somebody else's. `since`: for an older version that is put
    back, its record; the values said after it still count.
    """
    body = immutable_body(writer, "artifact", artifact.model_dump(mode="json"), control=True)
    data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "artifact_id": artifact.artifact_id, **marks}
    if look := look_of(artifact):
        data[_LOOK] = look
    if others:
        data[_REPEATS] = True
    if since is not None:
        data["values_since"] = since
    writer.append(ARTIFACT_SAVED, turn=turn, data=data)


def look_of(artifact: Artifact) -> str:
    """The digest of how a page or a native widget looks; empty for anything else.

    How often it is read is no part of it.
    """
    page, native = artifact.shows, artifact.native
    if not isinstance(page, Page) and native is None:
        return ""
    of_page = [page.html, page.script] if isinstance(page, Page) else []
    drawn = [native.model_dump(mode="json", include=_DRAWN)] if native is not None else []
    said = json.dumps([artifact.title, *of_page, *drawn], ensure_ascii=False)
    return hashlib.sha256(said.encode()).hexdigest()


class ArtifactJournal:
    """Reads and writes the artifacts of one owner's Heinzels. Who may write is decided before."""

    def __init__(self, crud: SessionCrud) -> None:
        """Keep the owner's session store."""
        self._crud, self._marks = crud, JobJournal(crud).marks

    def kept(self, session: str) -> list[Kept]:
        """What there is, the oldest first; one whose text is damaged, or newer than this hz, is left out."""
        events = self._crud.repository.control_read(session).events
        return [] if is_retired(events) else self._readable(session, events)

    def _readable(self, session: str, events: Iterable[SessionEvent]) -> list[Kept]:
        found, events = list[Kept](), list(events)
        said = [each for each in events if each.kind == ARTIFACT_VALUE]
        for event, version in standing_records(events).values():
            try:
                artifact = Artifact.model_validate(self._crud.read_body(session, event))
            except (HeinzelError, OSError, ValidationError):
                continue
            put_back = event.data.get("values_since")
            since = put_back if isinstance(put_back, int) else event.seq
            newer = [each for each in said if each.data.get("artifact_id") == artifact.artifact_id and each.seq > since]
            now = self._with(session, artifact, newer)
            repeats = any(words_of_others(each) for each in (event, *newer))
            mine = [e for e in events if e.kind == ARTIFACT_SAVED and e.data.get("artifact_id") == artifact.artifact_id]
            turns = tuple(dict.fromkeys(each.turn for each in mine if each.turn))
            look = event.data.get(_LOOK)
            shown = next((each.turn for each in mine if look and each.turn and each.data.get(_LOOK) == look), None)
            last = newer[-1] if newer else event
            found.append(Kept(now, last, version, artifact, since, shown, turns, repeats))
        return found

    def _with(self, session: str, artifact: Artifact, said: list[SessionEvent]) -> Artifact:
        """The artifact with the values said since; one that no longer fits what it shows is passed over."""
        for event in said:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                new = GIVEN.validate_python(self._crud.read_body(session, event))
                if new.kind == artifact.shows.kind:
                    artifact = artifact.model_copy(update={"shows": _joined(artifact.shows, new)})
        return artifact

    def say(self, session: str, artifact_id: str, given: Given, author: Author) -> Artifact:
        """A new value of one that shows what its Heinzel says; a line goes on with it.

        Raises:
            HeinzelError: If there is none, or it shows something else.
        """
        given = GIVEN.validate_python(without_unseen(given.model_dump(mode="json")))
        with self._crud.repository.control_writer(session) as writer:
            kept = self._readable(session, self._open(session))
            before = next((each.artifact for each in kept if each.artifact.artifact_id == artifact_id), None)
            if before is None or before.shows.kind != given.kind:
                raise HeinzelError(NO_ARTIFACT)
            body = immutable_body(writer, "artifact", given.model_dump(mode="json"), control=True)
            marks = self._marks(writer, author)
            data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "artifact_id": artifact_id, **marks}
            writer.append(ARTIFACT_VALUE, turn=author.turn, data=data)
        return before.model_copy(update={"shows": _joined(before.shows, given)})

    def make(self, session: str, artifact: Artifact, author: Author = THE_PERSON) -> Artifact:
        """Keep a new one; it stands at once.

        Raises:
            HeinzelError: If the Heinzel is retired, or has as many as it can have.
        """
        artifact = _seen(artifact)
        with self._crud.repository.control_writer(session) as writer:
            there = standing_records(self._open(session))
            if len(there) >= MAX_ARTIFACTS:
                msg = f"There are {MAX_ARTIFACTS} already; take one away first"
                raise HeinzelError(msg)
            write_artifact(writer, artifact, self._marks(writer, author), author.turn)
        return artifact

    def change(
        self, session: str, artifact_id: str, change: Callable[[Artifact], Artifact], author: Author = THE_PERSON
    ) -> Artifact:
        """Change one as it stands under the lock; what changes nothing writes nothing.

        Raises:
            HeinzelError: If there is none.
        """
        with self._crud.repository.control_writer(session) as writer:
            there = self._readable(session, self._open(session))
            kept = next((each for each in there if each.artifact.artifact_id == artifact_id), None)
            if kept is None:
                raise HeinzelError(NO_ARTIFACT)
            after, since = _seen(change(kept.artifact)), None
            if "device" in kept.artifact.places and "device" not in after.places:
                after = stopped(after)
            if kept.repeats and kept.event.kind == ARTIFACT_VALUE and after.shows != kept.artifact.shows:
                after = _unnoted(after, kept.artifact)
            if after != kept.artifact:
                version = after
                if after.shows == kept.artifact.shows:  # the values said since are no part of this change
                    version, since = after.model_copy(update={"shows": kept.stored.shows}), kept.since
                write_artifact(
                    writer, version, self._marks(writer, author), author.turn, others=kept.repeats, since=since
                )
        return after

    def remove(self, session: str, artifact_id: str, author: Author = THE_PERSON) -> None:
        """Take one away; one that is gone already changes nothing. Undo brings it back."""
        with self._crud.repository.control_writer(session) as writer:
            if artifact_id in standing_records(self._open(session)):
                data: dict[str, Any] = {"artifact_id": artifact_id, **self._marks(writer, author)}
                writer.append(ARTIFACT_REMOVED, turn=author.turn, data=data)

    def _open(self, session: str) -> list[SessionEvent]:
        events = list(self._crud.repository.control_read(session).events)
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)
        return events


def _unnoted(after: Artifact, before: Artifact) -> Artifact:
    """A note from before a run said something says nothing of what it said; a new note stands (ADR 0249)."""
    if after.native is None or after.native != before.native:
        return after
    return after.model_copy(update={"native": after.native.model_copy(update={"clean": False})})


def _joined(before: Shows, new: Given) -> Given:
    """A line goes on, and a second value of the same day takes the place of the first; all else is new."""
    if not isinstance(before, GivenLine) or not isinstance(new, GivenLine):
        return new
    points = {each.at: each for each in before.points}
    for each in new.points:
        points.pop(each.at, None)
        points[each.at] = each
    return GivenLine(points=list(points.values())[-MAX_POINTS:], unit=new.unit or before.unit)


def _seen(artifact: Artifact) -> Artifact:
    """The artifact without characters nobody sees.

    Raises:
        HeinzelError: If its title holds nothing else.
    """
    try:
        return Artifact.model_validate(without_unseen(artifact.model_dump(mode="json")))
    except ValidationError:
        msg = "The title holds only characters nobody sees; write it again"
        raise HeinzelError(msg) from None
