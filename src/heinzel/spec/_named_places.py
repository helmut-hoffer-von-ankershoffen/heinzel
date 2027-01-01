"""The places a person has named: home, work, the gym, as many as they like (ADR 0264).

One kind of thing for all of them: nothing in hz has a field called home or work. A place has an id that stays, a name
in the person's own words, a point rounded to two decimals and a distance that counts as near. Its exact point stays
on the person's own device, which tells only when they crossed a line around it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.spec._model import BaseModel

MOST_NAME: Final = 40
"""How many signs the name of a place has at most."""
_SAID_FOR: Final[tuple[frozenset[str], ...]] = (
    frozenset({"home", "at home", "my home", "zuhause", "zu hause", "daheim", "mein zuhause"}),
    frozenset({"work", "at work", "office", "arbeit", "bei der arbeit", "auf arbeit", "büro", "im büro"}),
)
"""Words that mean the same place, as long as the person gave none of them to another one."""
_ARTICLE: Final = re.compile(r"^(?:the|my|our|der|die|das|den|dem|mein|meine|meinem|meiner|u\x6eser|unsere)\s+")


def plain_name(said: str) -> str:
    """A name as two are compared: small letters, one space, no article in front."""
    words = " ".join(said.split()).casefold()
    return _ARTICLE.sub("", words) or words


def same_words(said: str) -> frozenset[str]:
    """All words that mean the same place as this name: “zuhause” is “home”, too."""
    name = plain_name(said)
    return next((words for words in _SAID_FOR if name in words), frozenset({name}))


class NamedPlace(BaseModel):
    """One place the person named."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(min_length=1, max_length=40, description="Stays the same when the place is called something else.")
    name: str = Field(min_length=1, max_length=60, description="What the person calls it, in their own words.")
    latitude: float = Field(ge=-90, le=90, description="Rounded to two decimals.")
    longitude: float = Field(ge=-180, le=180, description="Rounded to two decimals.")
    km: float = Field(default=1.0, ge=0.1, le=100, description="How near counts as being there, in kilometres.")
    zone: str = Field(default="", description="The time zone there, like Europe/Lisbon; empty when nobody told it.")
    where: str = Field(default="", description="The town it is in, as hz's own list names it.")
    rough: bool = Field(default=False, description="Whether it is only as exact as a town: it was named, not measured.")
    point: str = Field(default="", description="Which point this is; another one each time the place is set anew.")


class Standing(BaseModel):
    """How the person stands to a line around a place, as their own device told it last."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inside: bool | None = Field(default=None, description="Whether they are inside; none when it is not known.")
    km: float | None = Field(default=None, description="How far they are from the place, from rounded points.")
    since: AwareDatetime | None = Field(default=None, description="Since when it is so, where a device told that.")
    why: str = Field(default="", description="Why it is not known, in words.")
    anew: AwareDatetime | None = Field(
        default=None,
        description="When hz last learned this without a crossing: then nobody came or went, it only knows it now.",
    )


class Crossed(BaseModel):
    """That the person crossed the line so many kilometres around a place."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str = Field(description="This crossing; the same id is the same one.")
    km: float = Field(description="Which line.")
    inside: bool = Field(description="Whether they came in.")
    at: AwareDatetime = Field(description="When, by the device.")
    late: bool = Field(
        default=False, description="Whether the device found it only later, so it was then at the latest."
    )
    of: Literal["", "line", "place"] = Field(
        default="",
        description="`place`: they came to the place or left it, which has a band of its own. `line`: only this line.",
    )


class Whereabouts(BaseModel):
    """How the person stands to their places, in one look."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: list[tuple[NamedPlace, AwareDatetime | None]] = Field(
        default_factory=list[tuple[NamedPlace, AwareDatetime | None]],
        description="The places they are at, each with since when, where a device told that.",
    )
    away: list[tuple[NamedPlace, float]] = Field(
        default_factory=list[tuple[NamedPlace, float]],
        description="The others with their distance in kilometres, the nearest first.",
    )
    told: AwareDatetime | None = Field(default=None, description="When it was told, if that is a while ago.")
    on: str = Field(default="", description="The kind of device that told it, such as “an iPhone”.")
    why: str = Field(default="", description="Why nothing is known, in words.")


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

    def standing(self, place: str, km: float | None = None) -> Standing:
        """Whether the person is within `km` of the place with this id, and how far away they are.

        Without `km`: whether they are at the place, by its own distance and the band of that.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def measured_distance(self, place: str) -> tuple[float, datetime] | None:
        """Kilometres from the latest position fix and when it was measured. None without a fix."""
        del place
        return None

    def crossed(self, place: str, after: datetime) -> list[Crossed]:
        """The crossings around this place that a device told of after `after`, the oldest first by their own time.

        One that was told late has an `at` from before; so whoever asks remembers the ids it knows.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def whereabouts(self) -> Whereabouts:
        """How the person stands to all their places now, for whoever tells it in a sentence.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def set_here(self, name: str, km: float | None = None) -> NamedPlace:
        """Set this place, a new one or one that has a point already, to where the person is now.

        That is where the device is that they write from, else where their iPhone is.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def set_town(self, name: str, town: str, km: float | None = None) -> NamedPlace:
        """Set this place to a town, which hz finds in its own list.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def change(self, place: str, *, name: str | None = None, km: float | None = None) -> NamedPlace:
        """Call the place with this id something else, or let another distance count as near.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def forget(self, place: str) -> None:
        """Forget the place with this id; its point stays for a day, for Undo.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def bring_back(self, place: str, *, name: str, km: float, point: str) -> NamedPlace:
        """Undo: the place with this id is again as it was, with the point it had then.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def tasks(self, place: str) -> list[str]:
        """What the tasks are called whose rules ask for this place, as far as the background service has looked.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def needs(
        self, lines: Mapping[str, Sequence[float]], tasks: Mapping[str, Sequence[str]], heard: datetime | None
    ) -> bool:
        """Take from the background service which lines around which place the rules need, in kilometres.

        `tasks`: what the tasks are called that need it, by the place; `heard`: every rule has seen what a device told
        before this moment. Whether a device should be woken, so that it asks what it shall watch.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def told(self, credential: str, body: bytes) -> dict[str, object] | None:
        """Take what an app says of its device and these places, and answer what it shall watch.

        `credential`: the pairing it showed, never what it says itself. None when it says something else than that.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def unpaired(self, credential: str) -> None:
        """Forget what the devices told that came with a pairing that has ended.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def one(self, said: str) -> NamedPlace | None:
        """The place with this id, or with this name, large or small letters alike, or with a word for the same."""
        places, wanted = self.all(), plain_name(said)
        found = next((each for each in places if each.id == said), None)
        found = found or next((each for each in places if plain_name(each.name) == wanted), None)
        return found or next((each for each in places if plain_name(each.name) in same_words(said)), None)


__all__ = [
    "MOST_NAME",
    "Crossed",
    "NamedPlace",
    "NamedPlaces",
    "Standing",
    "Whereabouts",
    "plain_name",
    "same_words",
]
