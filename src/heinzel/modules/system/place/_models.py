"""Models of the place module."""

from typing import ClassVar

from pydantic import AwareDatetime, Field

from heinzel import ModuleSettings, Place
from heinzel.spec._model import BaseModel


class PlaceSettings(ModuleSettings):
    """The `[system.place]` settings."""

    section_title: ClassVar[str | None] = "Where you are"

    workspace: str = Field(
        default="",
        title="Where the workspace is",
        description="The town of the Mac this workspace runs on, such as “Lisbon, Portugal”, or a point such as "
        "“38.72,-9.14”. The Heinzel app on that Mac finds it by itself; set it for a Mac without the app.",
        json_schema_extra={"x-live": True},
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"workspace"})


class PlaceSaid(BaseModel):
    """One of the two places, in words."""

    known: bool = Field(description="Whether hz knows it now.")
    place: Place | None = Field(default=None, description="The place, or the last one known.")
    clock: str = Field(description="Its time zone.")
    time: AwareDatetime = Field(description="What its clock shows now.")
    note: str = Field(description="How it stands, in one sentence.")


class PlaceDevice(BaseModel):
    """A device hz has heard of; never where another one than this is."""

    id: str = Field(description="What `forget` takes.")
    name: str = Field(description="What kind of device it is.")
    this: bool = Field(description="Whether it is the one you are on.")
    used: AwareDatetime | None = Field(default=None, description="When you last used it.")
    know: bool = Field(description="Whether hz may know where it is.")
    jobs: bool = Field(description="Whether jobs and alerts use its place and clock.")


class PlacesView(BaseModel):
    """Where you are and where the workspace is."""

    you: PlaceSaid = Field(description="Where you are, by the device you are on.")
    workspace: PlaceSaid = Field(description="Where the Mac is on which this workspace runs.")
    together: bool = Field(description="Whether both are one place.")
    same_time: bool = Field(description="Whether both clocks show the same now.")
    devices: list[PlaceDevice] = Field(description="The devices hz has heard of, the last used first.")
    tell_others: bool = Field(description="Whether other programs may hear the workspace's town.")
    towns: bool = Field(description="Whether hz has its list of towns, so that it can name one.")


class WorkspaceTown(BaseModel):
    """What another program hears: the workspace's town, and nothing of the person."""

    known: bool = Field(description="Whether it is known and told to other programs.")
    town: str = Field(description="The town; empty when it is not known, or has no name here.")
    country: str = Field(default="", description="The country.")
    clock: str = Field(description="The time zone of the workspace.")
