"""The headings of a chat's sections, given by the person or by the small model of this Mac (ADR 0234).

They stand in the chat's own folder and nowhere else, so they go when the chat goes. They are no record of what was
said: the journal knows nothing of them, a wrong one is written over, and what the person called a section stays.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from pydantic import Field, TypeAdapter, ValidationError

from heinzel import HeinzelError
from heinzel.services.core._heinzel_news import tell
from heinzel.services.session._session_io import child, directory, read_checkpoint
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

LONGEST: Final = 60
"""The most letters of one heading."""
_SHEET: Final = 128
"""So many places share one file: with the longest headings it stays below what one file may hold."""


class Heading(BaseModel):
    """What a section is called."""

    title: str = Field(min_length=1, max_length=LONGEST)
    by: Literal["person", "model"]


_SHEETS: Final = TypeAdapter(dict[int, Heading])


def _name(sheet: int) -> str:
    return f"headings-{sheet}"


def _read(folder: int, sheet: int) -> dict[int, Heading]:
    try:
        kept = read_checkpoint(folder, _name(sheet))
        return _SHEETS.validate_python(kept or {})
    except (HeinzelError, ValidationError):
        return {}  # a damaged sheet costs a few headings, never the chat


@contextmanager
def _folder(crud: "SessionCrud", session: str) -> Generator[int | None]:
    root = crud.repository.owner_store("control", lambda _before, _event: {}, "headings-only").root
    try:
        with directory(root) as top, child(top, session) as folder:
            yield folder
    except FileNotFoundError:
        yield None


def headings_of(crud: "SessionCrud", session: str, places: Iterable[int]) -> dict[int, Heading]:
    """The headings of the sections that begin at `places`. The caller has checked whose chat it is."""
    wanted = set(places)
    found: dict[int, Heading] = {}
    with _folder(crud, session) as folder:
        if folder is not None:
            for sheet in sorted({place // _SHEET for place in wanted}):
                found.update({place: its for place, its in _read(folder, sheet).items() if place in wanted})
    return found


def keep_headings(crud: "SessionCrud", session: str, titles: Mapping[int, str], by: Literal["person", "model"]) -> None:
    """Name the sections that begin at the places of `titles`; an empty title takes the heading away.

    A model never writes over what the person called a section, not even when both write at once.
    """
    sheets: dict[int, dict[int, str]] = {}
    for place, title in titles.items():
        sheets.setdefault(place // _SHEET, {})[place] = " ".join(title.split())[:LONGEST].strip()
    with crud.repository.control_writer(session) as writer:
        for sheet, new in sheets.items():
            kept = _read(writer.folder, sheet)
            for place, title in new.items():
                if by == "model" and place in kept and kept[place].by == "person":
                    continue
                if title:
                    kept[place] = Heading(title=title, by=by)
                else:
                    kept.pop(place, None)
            writer.replace_checkpoint(
                _name(sheet), {str(place): its.model_dump(mode="json") for place, its in sorted(kept.items())}
            )
    tell(Path(crud.repository.search_storage_id), session, "chat")  # it stands in no record
