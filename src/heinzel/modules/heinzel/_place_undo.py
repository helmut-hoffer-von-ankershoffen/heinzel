"""A place in the list of changes of the Heinzel its person said it to, and how Undo writes it back (ADR 0264).

The record holds the name, the distance and the town in words, never a point: only which point it was. The point itself
stays in hz's own file, for one day after the place became another one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_bodies",
]

import contextlib
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.spec._model import BaseModel
from heinzel.spec._named_places import NamedPlace, NamedPlaces

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import Kernel, SessionWriter
    from heinzel.modules.heinzel._session_crud import SessionCrud

PLACE_SET: Final = "place.set"
PLACE_FORGOTTEN: Final = "place.forgotten"
_ANOTHER: Final = "This place is another one by now, so there is no Undo; look at Settings > Places"
_known: list["Kernel"] = []
"""The kernel of this process, for an Undo that comes without one."""


class SaidPlace(BaseModel):
    """A place as a record holds it."""

    place_id: str
    name: str
    km: float
    where: str = ""
    rough: bool = False
    point: str = Field(default="", description="Which point it was, by an id of its own.")


def remember(kernel: "Kernel | None") -> None:
    """Know the person's places from here on, for Undo and for the line a job hears."""
    if kernel is not None:
        _known[:] = [kernel]


def known_places() -> NamedPlaces | None:
    """The person's places, where this process has heard of them."""
    with contextlib.suppress(HeinzelError):
        if _known and _known[0].provides(NamedPlaces):
            return _known[0].resolve(NamedPlaces)
    return None


def as_said(place: NamedPlace) -> SaidPlace:
    """A place without where it is."""
    return SaidPlace(
        place_id=place.id, name=place.name, km=place.km, where=place.where, rough=place.rough, point=place.point
    )


def town_of(place: SaidPlace | NamedPlace) -> str:
    """The town in words, with how exact it is."""
    if place.rough:
        return f"in {place.where}, only as exact as that town"
    return f"in {place.where}" if place.where else "at a place hz has no town for"


def words_of_place(body: object) -> dict[str, tuple[Any, str]]:
    """Each thing that can be different about a place: as it is kept, and in words."""
    said = SaidPlace.model_validate(body)
    return {  # the same words for what is different as a widget has, where they fit
        "called": (said.name, said.name),
        "reach": (said.km, f"up to {said.km:g} km"),
        "where": (said.point, town_of(said)),
    }


def last_said(crud: "SessionCrud", session: str, place: str) -> SaidPlace | None:
    """How the records of this Heinzel say the place stands; None when they know none, or it was forgotten."""
    for event in reversed(crud.repository.control_read(session).events):
        if event.kind in {PLACE_SET, PLACE_FORGOTTEN} and event.data.get("place_id") == place:
            return SaidPlace.model_validate(crud.read_body(session, event)) if event.kind == PLACE_SET else None
    return None


def write_place(
    writer: "SessionWriter", place: NamedPlace, marks: "Mapping[str, JsonValue]", turn: str | None = None
) -> None:
    """One more record of how a place is."""
    body = immutable_body(writer, "place", as_said(place).model_dump(mode="json"), control=True)
    writer.append(PLACE_SET, turn=turn, data={**body.model_dump(mode="json"), "place_id": place.id, **marks})


def write_change(  # noqa: PLR0913, PLR0917 - whose record, which place, and what is done with it
    crud: "SessionCrud",
    session: str,
    before: NamedPlace | None,
    do: Callable[[], NamedPlace | None],
    marks: "Callable[[SessionWriter], Mapping[str, JsonValue]]",
    turn: str | None,
) -> NamedPlace | None:
    """Do something with a place and write it down, with how it was before where these records don't know that yet."""
    with crud.repository.control_writer(session) as writer:
        now = do()
        if before is not None and last_said(crud, session, before.id) != as_said(before):
            events = crud.repository.control_read(session).events
            known = any(each.data.get("place_id") == before.id for each in events)
            # Set in another chat, it is no change here; one this chat knows was changed in Settings meanwhile.
            write_place(writer, before, {} if known else {"birth": True})
        if now is not None:
            write_place(writer, now, marks(writer), turn)
        elif before is not None:
            writer.append(PLACE_FORGOTTEN, turn=turn, data={"place_id": before.id, **marks(writer)})
    return now


def write_place_back(  # noqa: PLR0913, PLR0917 - where, which place, and what it is again
    crud: "SessionCrud",
    writer: "SessionWriter",
    session: str,
    place: str,
    old: Mapping[Any, Any] | None,
    marks: "dict[str, JsonValue]",
) -> None:
    """Let a place be as it was, or forget it when there was none.

    Raises:
        HeinzelError: If this hz has no places, or somebody else changed it since.
    """
    if (places := known_places()) is None:
        msg = "This hz can't reach your places now; try it in the app"
        raise HeinzelError(msg)
    stands = next((each for each in places.all() if each.id == place), None)
    if (as_said(stands) if stands is not None else None) != last_said(crud, session, place):
        raise HeinzelError(_ANOTHER)
    if old is None:
        places.forget(place)
        writer.append(PLACE_FORGOTTEN, data={"place_id": place, **marks})
        return
    write_place(writer, places.bring_back(place, name=old["called"], km=old["reach"], point=old["where"]), marks)


__all__ = [
    "PLACE_FORGOTTEN",
    "PLACE_SET",
    "SaidPlace",
    "as_said",
    "known_places",
    "last_said",
    "remember",
    "town_of",
    "words_of_place",
    "write_change",
    "write_place_back",
]
