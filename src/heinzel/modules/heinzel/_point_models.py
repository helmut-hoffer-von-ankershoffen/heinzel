"""What a person points at with an `@` in a message, and what the list behind the `@` shows (ADR 0232).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Sequence
from typing import Annotated, Final, Literal, NamedTuple

from pydantic import Field

from heinzel import HeinzelError
from heinzel.spec._model import BaseModel
from heinzel.spec._outside_files import ID

MOST_POINTED: Final = 20
"""How many things one message points at."""
SHARED: Final = "files"
"""What the shared space is called where the id of a given folder could stand."""
_REF: Final = re.compile(
    rf"(?P<space>space):(?P<in_space>.+)"
    rf"|(?P<given>given):(?P<folder>{ID[1:-1]}):(?P<in_folder>.*)"
    rf"|(?P<talk>talk):(?P<thing>{ID[1:-1]})"
    r"|(?P<note>note):(?P<title>.+)"
    r"|(?P<heinzel>heinzel):(?P<session>hz-[0-9A-HJKMNP-TV-Z]{26})"
    r"|(?P<place>place):(?P<name>mcp-[0-9a-f]{1,64})"
)

type PointKind = Literal["file", "folder", "note", "heinzel", "connector"]
type Where = Literal["space", "given", "talk", "note", "heinzel", "place"]


class Target(NamedTuple):
    """What a reference means, taken apart; nothing says yet that it is there."""

    where: Where
    id: str = ""
    """Of a given folder, a file of the talk, a Heinzel or a connector."""
    path: str = ""
    """In the shared space, in the folder, or among the notes; `/` between the names."""


class Pointed(BaseModel):
    """One thing a message points at."""

    ref: str = Field(max_length=1200, description="What it is, as `point-list` names it.")
    kind: PointKind = Field(description="file, folder, note, heinzel or connector.")
    name: str = Field(min_length=1, max_length=300, description="Its name, as it stands in the message behind the @.")
    at: int = Field(ge=0, description="Where its @ stands in the message, counted in characters.")


Points = Annotated[
    list[Pointed] | None, Field(description="What the message points at with an @, chosen from the list behind it.")
]


class PointRow(BaseModel):
    """One line of the list behind the `@`."""

    ref: str = Field(description="What a message points at it with.")
    kind: PointKind = Field(description="file, folder, note, heinzel or connector.")
    name: str = Field(description="What it is called.")
    where: str = Field(default="", description="Where it is, such as `Files / 2026`; empty when its kind says it.")
    change: bool = Field(default=False, description="Whether this Heinzel may change it where it is.")


class PointList(BaseModel):
    """What fits the words behind the `@`."""

    rows: list[PointRow] = Field(description="The best first.")
    more: bool = Field(default=False, description="Whether a folder is still being gone through: ask again then.")


def target_of(ref: str) -> Target:
    """Take a reference apart.

    Raises:
        HeinzelError: If it is none.
    """
    found = _REF.fullmatch(ref)
    if found is None or not ref.isprintable():
        msg = "One of the things this message points at is none that can be pointed at"
        raise HeinzelError(msg)
    part = found.groupdict()
    if part["space"]:
        return Target("space", SHARED, _path(part["in_space"]))
    if part["given"]:
        return Target("given", part["folder"], _path(part["in_folder"]) if part["in_folder"] else "")
    if part["talk"]:
        return Target("talk", part["thing"])
    if part["note"]:
        return Target("note", path=_path(part["title"]))
    if part["heinzel"]:
        return Target("heinzel", part["session"])
    return Target("place", part["name"])


def _path(path: str) -> str:
    """A path that stays inside its folder.

    Raises:
        HeinzelError: If it leads out of it.
    """
    if any(part in {"", ".", ".."} for part in path.split("/")):
        msg = "A path in a message can't lead out of its folder"
        raise HeinzelError(msg)
    return path


def checked(text: str, points: Sequence[Pointed] | None) -> list[Pointed]:
    """What a message points at, in the order it stands there, once each `@name` stands where it is said to.

    Raises:
        HeinzelError: If one doesn't, two overlap, or there are too many.
    """
    if not points:
        return []
    if len(points) > MOST_POINTED:
        msg = f"A message points at {MOST_POINTED} things at most"
        raise HeinzelError(msg)
    found, end = sorted(points, key=lambda each: each.at), 0
    for each in found:
        target_of(each.ref)
        word = f"@{each.name}"
        if each.at < end or text[each.at : each.at + len(word)] != word:
            msg = "What this message points at doesn't stand in its text; choose it from the list again"
            raise HeinzelError(msg)
        end = each.at + len(word)
    return found


def places_of(points: Sequence[Pointed]) -> list[str]:
    """The folders and connectors these are in, by their ids: all that the journal's own line says of them."""
    targets = [target_of(each.ref) for each in points]
    return list(dict.fromkeys(each.id for each in targets if each.where in {"space", "given", "place"}))


__all__ = [
    "MOST_POINTED",
    "SHARED",
    "PointKind",
    "PointList",
    "PointRow",
    "Pointed",
    "Points",
    "Target",
    "checked",
    "places_of",
    "target_of",
]
