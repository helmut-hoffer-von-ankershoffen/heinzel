"""The look-up a run made before it prepared a change, made once more after the press (ADR 0197).

It goes the way of every look-up of a run, so the same is asked again: the place still stands on the person's yes with
the same program behind it, and the tool is one that only looked then and says so now. The arguments are the ones that
went there before the run had read anything private.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._direct_tools",
    "heinzel.modules.heinzel._job_place_tools",
    "heinzel.modules.heinzel._job_unread",
]

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from heinzel import CurrentUser, Kernel
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._job_place_tools import RunPlaces
from heinzel.modules.heinzel._job_unread import Unread
from heinzel.spec._chat_tool_contracts import AUTHENTICATION

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import Access


class NothingPrivate:
    """The rights of a look nobody watches and no model hears: it reads nothing of the person's own."""

    def refusal(self, _kind: object) -> str:
        """Why nothing private is read here."""
        return "a second look reads nothing of yours"

    def holds(self, _kind: object) -> bool:
        """Never: it was not asked for."""
        return False

    def keeps_in(self) -> bool:
        """It has read nothing private, so it may ask a place outside hz."""
        return False

    def note_read(self, _kind: object) -> None:
        """Nothing private is read."""

    def note_kept_in(self) -> None:
        """Nothing is kept from it."""


def look_again(
    kernel: Kernel, session: str, may: "Callable[[], Access]", place: str, look: tuple[str, Mapping[str, Any]]
) -> str | None:
    """The sign of what the same `look`, a tool and its arguments, answers now; None when there are no tools here.

    Raises:
        ChatToolError: If the look-up is not one a run could make now, or it failed.
    """
    user = kernel.resolve(CurrentUser)
    with user.local_read(AUTHENTICATION):
        owner = user.principal().id
    rights: Any = NothingPrivate()
    if (box := turn_toolbox(kernel, session, owner, attended=False, rights=rights)) is None:
        return None
    places = RunPlaces(kernel, box, rights, may, Unread())
    tool, arguments = look
    places.looked_up(place, tool, dict(arguments))
    return places.looks[place].sign


__all__ = ["NothingPrivate", "look_again"]
