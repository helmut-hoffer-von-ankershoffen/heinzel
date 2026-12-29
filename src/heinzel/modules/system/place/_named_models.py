"""What the person sees of the places they named (ADR 0264).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pydantic import AwareDatetime, Field

from heinzel.spec._model import BaseModel


class NamedPlaceView(BaseModel):
    """One place the person named."""

    id: str = Field(description="Stays the same when the place is called something else.")
    name: str = Field(description="What you call it.")
    km: float = Field(description="How near counts as being there, in kilometres.")
    where: str = Field(default="", description="The town it is in; empty when hz has no name for it.")
    rough: bool = Field(description="Whether it is only as exact as a town. Say it once more while you are there.")
    point: str = Field(description="Which point it is, by an id of its own that says nothing of where; for Undo.")
    known: AwareDatetime | None = Field(default=None, description="When you set it to where it is, if hz noted that.")
    held: list[str] = Field(
        default_factory=list[str], description="The kinds of devices that keep its exact middle; hz itself never does."
    )
    near: bool | None = Field(default=None, description="Whether you are there; none when it is not known.")
    away: float | None = Field(default=None, description="How far you are from it, in kilometres, if that is known.")
    since: AwareDatetime | None = Field(default=None, description="Since when, where a device told that.")
    why: str = Field(default="", description="Why it is not known, in words.")
    tasks: list[str] = Field(default_factory=list[str], description="The tasks that need it.")


class NamedTeller(BaseModel):
    """The device that tells now where you are."""

    name: str = Field(description="What kind of device it is.")
    this: bool = Field(description="Whether it is the one you are on.")
    heard: AwareDatetime = Field(description="When it told something last.")
    since: AwareDatetime | None = Field(default=None, description="Since when it is the one that tells.")


class NamedPlacesView(BaseModel):
    """The places you named, and what tells when you come and go."""

    on: bool = Field(description="Whether “Places you name” is switched on.")
    places: list[NamedPlaceView] = Field(description="Your places, in the order you named them.")
    tells: NamedTeller | None = Field(default=None, description="The device that tells now; none when none does.")
    missing: str = Field(default="", description="What is missing, and what to press; empty when all is well.")
    wished: int = Field(default=0, description="How many circles your tasks need.")
    watched: int = Field(default=0, description="How many of them the device watches.")


__all__ = ["NamedPlaceView", "NamedPlacesView", "NamedTeller"]
