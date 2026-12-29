"""The places a person has named: home, work, the gym, as many as they like (ADR 0264).

One kind of thing for all of them: nothing in hz has a field called home or work. A place has an id that stays, a name
in the person's own words, a point rounded to two decimals and a distance that counts as near. Its exact point stays
on the person's own device, which tells only when they crossed a line around it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.spec._model import BaseModel


class NamedPlace(BaseModel):
    """One place the person named."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=40, description="Stays the same when the place is called something else.")
    name: str = Field(min_length=1, max_length=60, description="What the person calls it, in their own words.")
    latitude: float = Field(ge=-90, le=90, description="Rounded to two decimals.")
    longitude: float = Field(ge=-180, le=180, description="Rounded to two decimals.")
    km: float = Field(default=1.0, ge=0.1, le=100, description="How near counts as being there, in kilometres.")
    zone: str = Field(default="", description="The time zone there, like Europe/Lisbon; empty when nobody told it.")


class Standing(BaseModel):
    """How the person stands to a line around a place, as their own device told it last."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inside: bool | None = Field(default=None, description="Whether they are inside; none when it is not known.")
    km: float | None = Field(default=None, description="How far they are from the place, from rounded points.")
    since: AwareDatetime | None = Field(default=None, description="Since when it is so, where a device told that.")
    why: str = Field(default="", description="Why it is not known, in words.")


class Crossed(BaseModel):
    """That the person crossed the line so many kilometres around a place."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(description="This crossing; the same id is the same one.")
    km: float = Field(description="Which line.")
    inside: bool = Field(description="Whether they came in.")
    at: AwareDatetime = Field(description="When, by the device.")
    late: bool = Field(
        default=False, description="Whether the device found it only later, so it was then at the latest."
    )


class NamedPlaces:
    """The person's own places. `system.place` registers the service; a module gets it by its type.

    Whoever leads from outside is told none of it: ask `heinzel.spec._place.from_outside` first.
    """

    def all(self) -> list[NamedPlace]:
        """Every place the person named, in the order they named them.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def standing(self, place: str, km: float) -> Standing:
        """Whether the person is within `km` of the place with this id, and how far away they are.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def crossed(self, place: str, after: datetime) -> list[Crossed]:
        """The crossings around this place that a device told of after `after`, the oldest first by their own time.

        One that was told late has an `at` from before; so whoever asks remembers the ids it knows.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def one(self, said: str) -> NamedPlace | None:
        """The place with this id, or with this name, large or small letters alike."""
        places, wanted = self.all(), " ".join(said.split()).casefold()
        found = next((each for each in places if each.id == said), None)
        return found or next((each for each in places if each.name.casefold() == wanted), None)


__all__ = ["Crossed", "NamedPlace", "NamedPlaces", "Standing"]
