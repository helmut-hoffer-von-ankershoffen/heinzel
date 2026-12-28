"""A widget in the list of changes, and how Undo writes it back (ADR 0238).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_said",
    "heinzel.modules.heinzel._native_tools",
]

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import (
    ARTIFACT_REMOVED,
    ARTIFACT_SAVED,
    standing_records,
    words_of_others,
    write_artifact,
)
from heinzel.modules.heinzel._artifact_models import MAX_ARTIFACTS, Artifact
from heinzel.modules.heinzel._artifact_said import places_in_words, shows_in_words
from heinzel.modules.heinzel._native_tools import native_in_words

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionWriter
    from heinzel.modules.heinzel._session_crud import SessionCrud


def words_of_artifact(body: object) -> dict[str, tuple[Any, str]]:
    """Each thing that can be different about a widget: as it is kept, and in words."""
    made = Artifact.model_validate(body)
    return {
        "called": (made.title, made.title),
        "shows": (made.shows, shows_in_words(made.shows)),
        "place": (made.places, places_in_words(made.places)),
        "size": (made.size, made.size),
        "order": (made.order, f"{made.order:g}"),
        "every": (made.every, f"every {made.every} seconds" if made.every else "as hz decides"),
        "native": (made.native, native_in_words(made.native) or "as hz draws it"),
    }


def write_artifact_back(  # noqa: PLR0913, PLR0917 - where, which widget, and what it is again
    crud: "SessionCrud",
    writer: "SessionWriter",
    session: str,
    artifact_id: str,
    old: Mapping[Any, Any] | None,
    marks: "dict[str, JsonValue]",
) -> None:
    """Write a widget with its old words, or take it away when there was none.

    Raises:
        HeinzelError: If the Heinzel has as many widgets as it can have.
    """
    if old is None:
        writer.append(ARTIFACT_REMOVED, data={"artifact_id": artifact_id, **marks})
        return
    events = crud.repository.control_read(session).events
    if artifact_id not in (standing := standing_records(events)) and len(standing) >= MAX_ARTIFACTS:
        msg = f"There are {MAX_ARTIFACTS} widgets already; take one away first"
        raise HeinzelError(msg)
    last = next(e for e in reversed(events) if e.kind == ARTIFACT_SAVED and e.data.get("artifact_id") == artifact_id)
    before = Artifact.model_validate(crud.read_body(session, last))
    names = {"called": "title", "place": "places"}
    named: dict[str, Any] = {names.get(str(what), str(what)): value for what, value in old.items()}
    since = last.data.get("values_since")
    since = since if isinstance(since, int) else last.seq
    if named.get("shows", before.shows) != before.shows:
        since = None  # what it showed before is put back as it was then
    write_artifact(writer, before.model_copy(update=named), marks, others=words_of_others(last), since=since)


__all__ = ["words_of_artifact", "write_artifact_back"]
