"""What a Heinzel made, in a few words: for the model, for the list of changes and for a terminal (ADR 0238).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._native_tools",
    "heinzel.modules.heinzel._two_places",
]

from typing import TYPE_CHECKING, Final, get_args

from heinzel.modules.heinzel._artifact_models import (
    Artifact,
    Countdown,
    Dates,
    File,
    GivenLine,
    GivenList,
    GivenValue,
    Notes,
    Page,
    Place,
    RandomNumber,
    Report,
    Shows,
    Waiting,
)
from heinzel.modules.heinzel._artifact_pages import goes_on
from heinzel.modules.heinzel._native_tools import native_in_words
from heinzel.modules.heinzel._two_places import day_and_clock

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel.modules.heinzel._artifact_journal import Kept

_PLACES: Final[dict[Place, str]] = {"today": "on Today", "top": "in the top bar", "device": "on their own devices"}


def shows_in_words(shows: Shows) -> str:  # noqa: C901, PLR0911 - one for each kind
    """What a widget shows, in a few words."""
    match shows:
        case RandomNumber(low=low, high=high):
            return f"a random number from {low} to {high}"
        case Countdown():
            return f"the time left until {day_and_clock(shows.until)}"
        case Notes(tag=tag):
            which = f" with #{tag.lstrip('#')}" if tag else ""
            of = {"count": "how many notes there are", "latest": f"the latest {min(shows.many, 8)} notes"}
            return of.get(shows.view, f"how many notes were written on each of the last {shows.many} days") + which
        case Dates(many=many):
            return f"the next {many} dates of the calendar"
        case Report():
            return "the latest report of a job"
        case Waiting():
            return "how many cards wait for your person's answer"
        case File(path=path):
            return f"the file {path}"
        case GivenValue():
            return f"“{shows.value} {shows.unit}".strip() + "”"
        case GivenList(lines=lines):
            return f"a list of {len(lines)}"
        case Page():
            goes = goes_on(shows)
            what = ", ".join(each.name for each in shows.data) or "no data"
            return f"a page with {what}" + (f" ({goes})" if goes else "")
        case GivenLine(points=points):
            return f"a line of {len(points)} values, the last {points[-1].value:g}"


def places_in_words(places: list[Place]) -> str:
    """Where it stands, in a few words."""
    stands = " and ".join(_PLACES[place] for place in get_args(Place) if place in places and place in _PLACES)
    if "chat" not in places:
        return stands or "nowhere now"
    return f"{stands}, and still in the chat" if stands else "below your answer in the chat"


def line_of(artifact: Artifact) -> str:
    """One artifact in one line, for the model."""
    look = native_in_words(artifact.native)
    return (
        f"{artifact.artifact_id}, “{artifact.title}”: {shows_in_words(artifact.shows)}, "
        f"{places_in_words(artifact.places)}, size {artifact.size}" + (f"; {look}" if look else "")
    )


def _read_by(artifact: Artifact) -> set[str]:
    """The tools a page takes its values from."""
    page = artifact.shows
    return {value.read.tool for value in page.data if value.read is not None} if isinstance(page, Page) else set()


def stands_already(kept: "list[Kept]", tools: set[str], *, moves: bool, unsaid: "Callable[[Kept], bool]") -> str:
    """What to do with a page that is there already, for the model; empty when none is.

    `tools`: what the new one would read; `moves`: it shall stand outside the chat; `unsaid`: its title is not for them.
    """
    pages = [each for each in reversed(kept) if isinstance(each.artifact.shows, Page)]
    there = next(
        (each for each in pages if (moves and each.artifact.places == ["chat"]) or tools & _read_by(each.artifact)),
        None,
    )
    if there is None:
        return ""
    one = there.artifact.artifact_id
    named = one if unsaid(there) else f"{one}, “{there.artifact.title}”,"
    return (
        f"{named} stands {'in the chat' if 'chat' in there.artifact.places else 'there'} "
        f"already. To change that one or put it elsewhere, say do=change, widget={one} "
        "and what is new: place, every, data. Only if your person wants another one besides, say make again"
    )


__all__ = ["line_of", "places_in_words", "shows_in_words", "stands_already"]
