"""The places the triggers of a Heinzel can mean, by the id they know them by (ADR 0264, 0267).

A Heinzel that came from another workspace may know a place by an id of there: then its trigger goes by the place the
person has here. That is so for this Heinzel alone; for another one the same id can mean another place.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING

from heinzel.spec._moved_places import MovedPlaces
from heinzel.spec._named_places import NamedPlace, NamedPlaces

if TYPE_CHECKING:
    from heinzel import Kernel


def by_id(kernel: "Kernel", heinzel: str) -> dict[str, NamedPlace]:
    """Every place the person named, by its id and by each other id this Heinzel knows it by; none without the service.

    Raises:
        HeinzelError: If the places can't be read now.
    """
    if not kernel.provides(NamedPlaces):
        return {}
    known = {each.id: each for each in kernel.resolve(NamedPlaces).all()}
    if not known or not kernel.provides(MovedPlaces):
        return known
    also = kernel.resolve(MovedPlaces).also(heinzel)
    return known | {at: known[own] for at, own in also.items() if own in known}


__all__ = ["by_id"]
