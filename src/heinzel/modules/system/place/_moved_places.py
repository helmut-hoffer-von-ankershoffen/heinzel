"""Places that come with a Heinzel from another workspace of the same person (ADR 0267).

What is here already is never written over. If a place of the same name is here, the trigger goes by that one: hz notes
its id beside the one the trigger knows, and nothing of the point that came.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Collection, Mapping, Sequence
from typing import override

from heinzel import HeinzelError, Settings
from heinzel.modules.system.place._moved_ids import MovedIds, Noted
from heinzel.modules.system.place._named_kept import Everything, KeptPlace
from heinzel.modules.system.place._named_places import LEAST_KM, MOST, MOST_KM, NamedPlaceService
from heinzel.spec._moved_places import Came, MovedPlaces, called, looks
from heinzel.spec._named_places import NamedPlace
from heinzel.spec._place import zone_of
from heinzel.spec._text import clean_text


class MovedPlaceService(NamedPlaceService, MovedPlaces):
    """The person's own places, as a Heinzel that moves needs them."""

    def __init__(self, hz: Settings) -> None:
        """Beside the file of the places."""
        super().__init__(hz)
        self._ids = MovedIds(hz.state_dir)

    @override
    def can(self) -> bool:
        """Whether “Places you name” is on, and it is the person or their own Heinzels who ask."""
        return not self._shut()

    @override
    def full(self) -> bool:
        """Whether one has to go before another one can be named."""
        return len(self.all()) >= MOST

    @override
    def also(self, heinzel: str) -> dict[str, str]:
        """The other ids; none of them says where anything is."""
        if not (its := self._ids.read().get(heinzel)):
            return {}
        places = self.all()
        return {at: here.id for at, each in its.items() if (here := each.means(places)) is not None}

    @override
    def names(self, heinzel: str) -> dict[str, str]:
        """As they came."""
        return {at: each.name for at, each in self._ids.read().get(heinzel, {}).items()}

    @override
    def left(self, heinzel: str) -> None:
        """Forget the ids and names it brought along.

        Raises:
            HeinzelError: If the file can't be written now.
        """
        if heinzel not in self._ids.read():
            return
        with self._file.held(self.clock()):
            notes = self._ids.read()
            notes.pop(heinzel, None)
            self._ids.write(notes)

    @override
    def take(self, heinzel: str, places: Sequence[NamedPlace], names: Mapping[str, str], used: Collection[str]) -> Came:
        """Name those that are missing here, all at one stroke.

        Raises:
            HeinzelError: If the file can't be written now.
        """
        taken, elsewhere = set[str](), set[str]()
        points = self.can()
        coming = {each.id: each for each in places} if points else {}
        with self._file.held(self.clock()) as kept:
            # By the words for the same only what was here before: two that come are two.
            before, notes = [each.place for each in kept.places], self._ids.read()
            its = {at: each for at, each in notes.get(heinzel, {}).items() if at in used}
            for at, name in (dict(names) | {each.id: each.name for each in places}).items():
                here = _here(kept, before, its.get(at), at, name)
                place = coming.get(at)
                if place is not None and here is None:
                    here = self._name(kept, place)
                elif place is not None and here is not None and _point(here) != _point(place):
                    elsewhere.add(at)
                if place is not None and self._fits(name):
                    taken.add(at)
                if plain := " ".join(clean_text(name).split()):  # it is shown to the person as it stands here
                    its[at] = Noted(plain, here.id if here is not None else "")
            # Before the places: a note without its place finds one by its name; a place without its note is lost to it.
            self._ids.write(notes | {heinzel: its})
        return Came(frozenset(taken), frozenset(elsewhere), points)

    def _fits(self, name: str) -> bool:
        """Whether a place can be called so, whatever others there are."""
        try:
            for each in (looks(name), name):  # a word that means something else is one in any spelling
                self._new_name(Everything(), each)
        except HeinzelError:
            return False
        return True

    def _name(self, kept: Everything, place: NamedPlace) -> NamedPlace | None:
        """Name it here; None when its name is no name for a place, or there are too many."""
        if not self._fits(place.name) or len(kept.places) >= MOST:
            return None
        name = self._new_name(kept, place.name)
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
        return new


def _here(kept: Everything, before: Sequence[NamedPlace], noted: Noted | None, at: str, name: str) -> NamedPlace | None:
    """The place it is here already: the one its trigger went by when it lived here before, else by id, else by name."""
    for known in (noted.own if noted is not None else "", at):
        if (there := kept.one(known)) is not None:
            return there.place
    return called(before, name) or called((each.place for each in kept.places), name, words=False)


def _point(place: NamedPlace) -> tuple[float, float]:
    return round(place.latitude, 2), round(place.longitude, 2)


__all__ = ["MovedPlaceService"]
