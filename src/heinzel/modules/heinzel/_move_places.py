"""The places its triggers use go with a Heinzel to another workspace of its person (ADR 0267).

They are no part of its things and lie in no file on the way. The old home hands them over at a door of their own, once
the new home has said that the Heinzel lives there, and only to an hz that said it takes places. So a move that comes
to nothing leaves no point behind, and an older hz never hears of them. What the person should know of it is kept
beside the move, in names and without a point.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rules",
]

import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Wire
from heinzel.modules.heinzel._move_models import MoveId
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_models import HERE, WORKSPACE
from heinzel.modules.heinzel._rules import ruled
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.core import _jobs_changed
from heinzel.services.core._durable_state import read_text
from heinzel.services.core._private_control import private_directory
from heinzel.spec._moved_places import Fate, MovedPlaces
from heinzel.spec._named_places import MOST_NAME, NamedPlace

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

DOOR: Final = "places"
MOST: Final = 100
"""Places in one request; a person names 50 at most."""
_ENDING: Final = "told"


class CarriedPlace(Wire):
    """A place as hz keeps it: its point has two decimals. Neither a log nor an error ever shows that."""

    model_config = ConfigDict(hide_input_in_errors=True)

    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
    name: Annotated[str, Field(min_length=1, max_length=MOST_NAME)]
    latitude: Annotated[float, Field(ge=-90, le=90, repr=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, repr=False)]
    km: Annotated[float, Field(ge=0.1, le=100)]
    zone: Annotated[str, Field(max_length=60)] = ""
    where: Annotated[str, Field(max_length=200)] = ""
    rough: bool = False
    point: Annotated[str, Field(max_length=40)] = ""


class PlacesAsk(Wire):
    """Take these places: the triggers of the Heinzel that has come to live with you by this move use them."""

    model_config = ConfigDict(hide_input_in_errors=True)

    move: MoveId
    heinzel: SessionId
    places: Annotated[list[CarriedPlace], Field(min_length=1, max_length=MOST)]


class PlacesWord(Wire):
    """What became of each, by its id; one that is missing was not taken."""

    fates: Annotated[dict[str, Fate], Field(max_length=MOST)] = Field(default_factory=dict[str, Fate])


type Hand = Callable[[PlacesAsk], PlacesWord | None]
"""Hands places over; None when the other side takes none."""


def used(crud: "SessionCrud", heinzel: str) -> set[str]:
    """The ids of the places that the triggers of this Heinzel ask for, also of a task that is paused.

    Raises:
        HeinzelError: If its record can't be read.
    """
    now = datetime.now(UTC)
    tasks = [each for each in ruled(crud, heinzel, now) if each.own is None or not each.own.over(now)]
    return {str(one.at) for each in tasks for one in each.rule.comparisons} - {str(None), HERE, WORKSPACE}


def _service(kernel: "Kernel") -> MovedPlaces | None:
    """The places of this workspace, while its person has them on."""
    its = kernel.resolve(MovedPlaces) if kernel.provides(MovedPlaces) else None
    return its if its is not None and its.can() else None


def takes(kernel: "Kernel") -> bool:
    """Whether this workspace takes places."""
    return _service(kernel) is not None


def hand_over(kernel: "Kernel", crud: "SessionCrud", move: str, heinzel: str, there: str, hand: Hand) -> str:  # noqa: PLR0913, PLR0917 - who, by which move, where to and how
    """Give the new home the places its triggers use; what its person should know of that, empty when all is well.

    `there`: what the new home is called.

    Raises:
        NotThereError: If it does not answer; it is asked again.
    """
    if _service(kernel) is None:
        return ""
    wanted = used(crud, heinzel)
    its = {at: each for at, each in by_id(kernel).items() if at in wanted}
    if not its:
        return ""
    carried = [_carried(at, place) for at, place in its.items()][:MOST]
    word = hand(PlacesAsk(move=move, heinzel=heinzel, places=carried))
    fates = word.fates if word is not None else {}
    return _says(its, fates, there)


def _carried(at: str, place: NamedPlace) -> CarriedPlace:
    return CarriedPlace(
        id=at,
        name=place.name[:MOST_NAME],
        latitude=round(place.latitude, 2),
        longitude=round(place.longitude, 2),
        km=place.km,
        zone=place.zone[:60],
        where=place.where[:200],
        rough=place.rough,
        point=place.point[:40],
    )


def take(kernel: "Kernel", crud: "SessionCrud", asked: PlacesAsk, here: str) -> tuple[PlacesWord, str]:
    """Name those here that the triggers of this Heinzel use and that are missing, and what its person should know.

    The caller has checked that it came by this move and lives here. `here`: what this workspace is called.

    Raises:
        HeinzelError: If they can't be written now.
    """
    if (service := _service(kernel)) is None:
        return PlacesWord(), ""
    wanted = used(crud, asked.heinzel)
    coming = {each.id: NamedPlace.model_validate(each.model_dump()) for each in asked.places if each.id in wanted}
    fates = service.take(list(coming.values()))
    _jobs_changed.tell(kernel.settings.state_dir)  # the service looks at its triggers, and devices hear their circles
    return PlacesWord(fates=fates), _says(coming, fates, here)


def _says(its: dict[str, NamedPlace], fates: dict[str, Fate], there: str) -> str:
    missing = _names(each for at, each in its.items() if fates.get(at, "no") == "no")
    own = _names(each for at, each in its.items() if fates.get(at) == "own")
    said = list[str]()
    if missing:
        said.append(f"Its tasks ask for {missing}, which {there} doesn't know: name that there")
    if own:
        said.append(f"{there} had {own} already, at another point: its tasks go by what {there} has")
    return ". ".join(said)


def _names(places: Iterable[NamedPlace]) -> str:
    names = [f"“{name}”" for name in dict.fromkeys(each.name for each in places)]
    return " and ".join(filter(None, (", ".join(names[:-1]), *names[-1:])))


class PlacesTold:
    """What the person should know of the places that went along, for each move, until the Heinzel is deleted for good.

    It names places, so only the person hears it. `_move_forget` removes it with all that a move left.
    """

    def __init__(self, folder: Path) -> None:
        """`folder`: where the moves are kept."""
        self._folder = folder

    def _file(self, move: str) -> Path:
        return self._folder / f"{move}.{_ENDING}"

    def keep(self, move: str, says: str) -> None:
        """Keep it, or nothing when all is well."""
        if not says:
            self._file(move).unlink(missing_ok=True)
            return
        private_directory(self._folder)
        opened = os.open(self._file(move), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(opened, "w", encoding="utf-8") as file:
            file.write(says)

    def of(self, move: str) -> str:
        """What was kept; empty when nothing was, or it can't be read now."""
        try:
            return read_text(self._file(move), "What a move said of your places") or ""
        except HeinzelError:
            return ""


__all__ = [
    "DOOR",
    "CarriedPlace",
    "Hand",
    "PlacesAsk",
    "PlacesTold",
    "PlacesWord",
    "hand_over",
    "take",
    "takes",
    "used",
]
