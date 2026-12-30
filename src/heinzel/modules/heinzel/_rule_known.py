"""The places a trigger can mean, by the id it knows them by (ADR 0264, 0267).

A Heinzel that came from another workspace may know a place by an id of there while the person has one of that name
here: then its trigger goes by the one that is here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

from heinzel.spec._moved_places import MovedPlaces
from heinzel.spec._named_places import NamedPlace, NamedPlaces

if TYPE_CHECKING:
    from heinzel import Kernel


def by_id(kernel: "Kernel") -> dict[str, NamedPlace]:
    """Every place the person named, by its id and by each other id a trigger knows it by; none without the service.

    Raises:
        HeinzelError: If the places can't be read now.
    """
    if not kernel.provides(NamedPlaces):
        return {}
    known = {each.id: each for each in kernel.resolve(NamedPlaces).all()}
    if not known or not kernel.provides(MovedPlaces):
        return known
    also = kernel.resolve(MovedPlaces).also()
    return {was: known[own] for was, own in also.items() if own in known} | known


__all__ = ["by_id"]
