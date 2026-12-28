"""One try of the key of the person's search service (ADR 0226).

A file of its own, which no published hz has loaded (ADR 0180): an hz that was updated beneath itself holds the older
`_search_models` and `_search_service`, so what the try is made of stands here, and only its operation asks for it.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._key_total",
    "heinzel.modules.heinzel._search_count",
    "heinzel.modules.heinzel._search_service",
    "heinzel.modules.heinzel._search_ways",
]

import secrets
from typing import TYPE_CHECKING, Final

from pydantic import Field

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._key_limit import first_of_month
from heinzel.modules.heinzel._key_total import KeyTotal
from heinzel.modules.heinzel._search_count import SearchCount
from heinzel.modules.heinzel._search_service import fault_of, standing_of
from heinzel.modules.heinzel._search_ways import bound, month_max
from heinzel.spec._model import BaseModel
from heinzel.spec._web_search import BILLED

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._web_search import SearchFault

TRIAL_WORDS: Final = "what is a larch"
"""The words of a try of the key: fixed and harmless, nothing of the person."""
_TRIED: Final[dict["SearchFault | None", str]] = {
    None: "It works: {name} searched.",
    "no-key": "{name} has no key yet.",
    "key-refused": "The key is wrong: {name} did not take it.",
    "not-in-plan": "Your plan at {name} does not include this search. Choose a plan with it there.",
    "refused": "{name} refused this search.",
    "used-up": "Your searches at {name} are used up for this month.",
    "too-often": "{name} was asked too often just now. Try again in a moment.",
    "no-answer": "{name} gave no answer.",
}


class SearchTried(BaseModel):
    """How one try of the key went; nothing that the search found."""

    works: bool = Field(description="Whether the service searched with your key.")
    says: str = Field(description="How it went, in hz's own words.")


def try_key(kernel: Kernel, crud: "SessionCrud") -> SearchTried:
    """Make one search with fixed words and say how it went; what was found is dropped.

    It is a search like any other: it counts in the month's number and in the limit of all Heinzels in dollars.

    Raises:
        HeinzelError: If there is no service.
    """
    if (source := bound(kernel)) is None:
        msg = "There is no search service to try; add one first, such as Brave Search"
        raise HeinzelError(msg)
    service = standing_of(source)
    name, usd, month = service.name, service.usd_each, first_of_month()
    if service.key == "missing":
        return SearchTried(works=False, says=f"{name} has no key yet.")
    count = SearchCount(crud.repository)
    if not count.ask(month, source.name, most := month_max()):
        return SearchTried(works=False, says=f"Not tried: your {most:,} searches of this month are used up.")
    total, request = KeyTotal(crud.repository), secrets.token_hex(16)
    if usd and not total.ask(month, request, usd, crud.costs().all_month_max_usd, {}):
        count.back(month, source.name)
        return SearchTried(works=False, says="Not tried: your limit in dollars for this month is reached.")
    _, fault = fault_of(source, TRIAL_WORDS)
    billed = fault is None or fault in BILLED
    if usd:
        total.paid(month, request, usd if billed else 0)
    if not billed:
        count.back(month, source.name)
    return SearchTried(works=fault is None, says=_TRIED[fault].format(name=name))
