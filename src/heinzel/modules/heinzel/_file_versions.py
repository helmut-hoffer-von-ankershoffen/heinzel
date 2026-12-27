"""Which of two states of a shared file is the newer one, and what becomes of both when neither is (ADR 0246).

Every Mac that changes a file counts that in the file's version, under its own id. A version that contains another one
came after it. Nothing here touches a disk or a network, and no clock decides whether a file is kept.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Final

from heinzel.modules.heinzel._space_record import STRANGER

type Version = Mapping[str, int]
"""For each Mac that ever changed the file: how often. A file that was set aside also has "=" and a hash."""

_MOST_NAME: Final = 200


@dataclass(frozen=True, slots=True)
class Entry:
    """One shared file as some Mac has it, or that it is gone."""

    path: str
    version: Version
    sha256: str | None
    """None once it is deleted."""
    size: int
    at: float
    """When it was changed; it only decides who keeps the name."""
    mac: str
    """The id of the Mac this was written on."""
    by: str
    """What that Mac is called."""
    mark: int = STRANGER
    """Whose words may be in it."""


@dataclass(frozen=True, slots=True)
class Outcome:
    """What this Mac has to have from now on."""

    here: Entry
    """At the path."""
    beside: Entry | None = None
    """The other one of two that were both changed, under a name of its own; it is written first."""


def contains(one: Version, other: Version) -> bool:
    """Whether `one` came after `other`, or is the same."""
    return all(one.get(mac, 0) >= count for mac, count in other.items())


def both(one: Version, other: Version) -> dict[str, int]:
    """The version of whoever has seen both."""
    return {mac: max(one.get(mac, 0), other.get(mac, 0)) for mac in sorted({*one, *other})}


def changed_here(before: Entry | None, mac: str, now: Entry) -> Entry:
    """`now`, with one more change counted for this Mac."""
    old: Version = before.version if before is not None else {}
    return replace(now, version={**old, mac: old.get(mac, 0) + 1}, mac=mac)


def settled(mine: Entry | None, theirs: Entry) -> Outcome:
    """What follows once this Mac hears of `theirs`; whoever settles the same two gets the same answer."""
    if mine is None:
        return Outcome(theirs)
    newer, older = contains(theirs.version, mine.version), contains(mine.version, theirs.version)
    if mine.sha256 == theirs.sha256:
        # The same content has the higher mark of the two: a mark never gets smaller on the way.
        first = min(mine, theirs, key=_order)
        return Outcome(replace(first, version=both(mine.version, theirs.version), mark=max(mine.mark, theirs.mark)))
    if newer != older:
        return Outcome(theirs if newer else mine)
    version = both(mine.version, theirs.version)
    if mine.sha256 is None or theirs.sha256 is None:
        return Outcome(replace(theirs if mine.sha256 is None else mine, version=version))
    first, second = sorted((mine, theirs), key=_order)
    return Outcome(replace(first, version=version), _set_aside(second))


def _set_aside(entry: Entry) -> Entry:
    """`entry` under its second name, where its version starts anew: counted for this content in this state, no Mac.

    With the version it had, the next one set aside under that name would count as newer and replace it. So two of
    them are strangers to each other and both stay, while the same one is the same on every Mac and, once deleted,
    stays so. When somebody writes the same text again and it is set aside again, that is another state: it comes
    back, for it may be the only copy.
    """
    state = sha256(repr((entry.sha256, sorted(entry.version.items()))).encode()).hexdigest()
    return replace(entry, path=beside(entry), version={f"={state[:32]}": 1})


def beside(entry: Entry) -> str:
    """The name for the second of two files: “offer (from the Mini).txt”, the same on every Mac."""
    path = PurePosixPath(entry.path)
    said = f" (from {entry.by})"
    if path.stem.endswith(said):
        return entry.path.removesuffix(path.name) + f"{path.stem} {(entry.sha256 or '')[:6]}{path.suffix}"
    stem = path.stem
    while len(f"{stem}{said}{path.suffix}".encode()) > _MOST_NAME and stem:
        stem = stem[:-1]
    return entry.path.removesuffix(path.name) + f"{stem}{said}{path.suffix}"


def _order(entry: Entry) -> tuple[float, str, str]:
    return entry.at, entry.sha256 or "", entry.mac


__all__ = ["Entry", "Outcome", "Version", "beside", "both", "changed_here", "contains", "settled"]
