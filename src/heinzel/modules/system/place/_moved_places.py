"""Places that come with a Heinzel from another workspace of the same person (ADR 0267).

What is here already is never written over. If a place of the same name is here, the trigger goes by that one: hz notes
its id beside the one the trigger knows, and nothing of the point that came.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import secrets
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, override

from pydantic import TypeAdapter

from heinzel import HeinzelError, Settings
from heinzel.modules.system.place._named_kept import Everything, KeptPlace
from heinzel.modules.system.place._named_places import LEAST_KM, MOST, MOST_KM, NamedPlaceService
from heinzel.services.core._durable_state import load
from heinzel.spec._moved_places import Fate, MovedPlaces
from heinzel.spec._named_places import NamedPlace, plain_name
from heinzel.spec._place import zone_of
from heinzel.spec._text import clean_text

if TYPE_CHECKING:
    from pathlib import Path

_WHAT: Final = "The list of places that go by another id here"
_ALSO: Final = TypeAdapter(dict[str, str])


class MovedPlaceService(NamedPlaceService, MovedPlaces):
    """The person's own places, as a Heinzel that moves needs them."""

    def __init__(self, hz: Settings) -> None:
        """Beside the file of the places."""
        super().__init__(hz)
        self._also: Path = hz.state_dir / "place" / "moved.json"

    @override
    def can(self) -> bool:
        """Whether “Places you name” is on, and it is the person or their own Heinzels who ask."""
        return not self._shut()

    @override
    def also(self) -> dict[str, str]:
        """The other ids; none of them says where anything is."""
        return load(self._also, _WHAT, _ALSO.validate_json, dict[str, str])

    @override
    def take(self, places: Sequence[NamedPlace]) -> dict[str, Fate]:
        """Name those that are missing here, all at one stroke.

        Raises:
            HeinzelError: If “Places you name” is off here, or the file can't be written now.
        """
        self._refuse_shut()
        fates, now = dict[str, Fate](), self.clock()
        with self._file.held(now) as kept:
            before, also = Everything(places=[*kept.places]), self.also()
            for place in places:
                # By the words for the same only what was here before: two that come are two.
                there = kept.one(place.id)
                here = there.place if there is not None else self._meant(before, place.name) or _called(kept, place)
                if here is None:
                    fates[place.id] = self._name(kept, place)
                    continue
                fates[place.id] = "same" if _point(here) == _point(place) else "own"
                if here.id != place.id:
                    also[place.id] = here.id
            named = {each.place.id for each in kept.places}
            # Before the places: a note without its place is of no use to anybody, a place without its note is.
            self._note({was: own for was, own in also.items() if own in named and was not in named})
        return fates

    def _name(self, kept: Everything, place: NamedPlace) -> Fate:
        try:
            name = self._new_name(kept, place.name)
        except HeinzelError:
            return "no"
        if len(kept.places) >= MOST:
            return "no"
        latitude, longitude = _point(place)
        new = place.model_copy(
            update={
                "name": name,
                "latitude": latitude,
                "longitude": longitude,
                "km": min(max(place.km, LEAST_KM), MOST_KM),
                "zone": place.zone if zone_of(place.zone) is not None else "",
                "where": clean_text(place.where),
            }
        )
        kept.places = [*kept.places, KeptPlace(place=new)]
        kept.revision += 1
        return "new"

    def _note(self, also: dict[str, str]) -> None:
        """Keep the other ids; the caller holds the lock of the places."""
        if also == self.also():
            return
        new = self._also.with_name(f".{self._also.name}-{secrets.token_hex(4)}.tmp")
        opened = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with contextlib.ExitStack() as after:
            after.callback(new.unlink, missing_ok=True)
            with os.fdopen(opened, "w", encoding="utf-8") as file:
                file.write(json.dumps(also))
            new.replace(self._also)


def _point(place: NamedPlace) -> tuple[float, float]:
    return round(place.latitude, 2), round(place.longitude, 2)


def _called(kept: Everything, place: NamedPlace) -> NamedPlace | None:
    """One of exactly this name that came just now by another id."""
    wanted = plain_name(place.name)
    return next((each.place for each in kept.places if plain_name(each.place.name) == wanted), None)


__all__ = ["MovedPlaceService"]
