"""Who searches the web for the person's Heinzels, how much of the month is left, and the key of the service (ADR 0226).

A key goes the way of the Claude key (ADR 0159): hz hands it to the plugin, which keeps it in the keychain, and hz
never reads one back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._key_total",
    "heinzel.modules.heinzel._search_claude_code",
    "heinzel.modules.heinzel._search_count",
    "heinzel.modules.heinzel._search_service",
    "heinzel.modules.heinzel._search_source",
    "heinzel.modules.heinzel._search_ways",
    "heinzel.modules.heinzel._user_chat",
]

import secrets
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._key_limit import first_of_month
from heinzel.modules.heinzel._key_total import KeyTotal
from heinzel.modules.heinzel._search_claude_code import GOES_TO
from heinzel.modules.heinzel._search_count import SearchCount
from heinzel.modules.heinzel._search_models import SearchStanding, SearchTried
from heinzel.modules.heinzel._search_service import fault_of, standing_of
from heinzel.modules.heinzel._search_source import who_gets_it
from heinzel.modules.heinzel._search_ways import bound, model_can, month_max
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.ai._sign_in import keep_key
from heinzel.spec._web_search import BILLED

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._web_search import SearchFault

NONE: "SearchStanding" = SearchStanding(
    service="", key=None, key_page="", says="", used=0, month_max=0, left=0, usd_each=0.0
)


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


def own_ai(kernel: Kernel | None, session: str | None = None) -> str:
    """Whose search the AI of this Heinzel, or of a new one, brings; empty when it brings none now."""
    if kernel is None or not kernel.provides(UserChatService):
        return ""
    chat = kernel.resolve(UserChatService)
    try:
        plugin = chat.plugin_selected(session)
        if plugin is not None:
            return who_gets_it(plugin.source) if model_can(plugin.source, plugin.offer) else ""
        chat.selected(session)
    except HeinzelError:
        return ""
    return GOES_TO


def standing(kernel: Kernel, crud: "SessionCrud") -> SearchStanding:
    """How the web search stands now, without asking anybody outside."""
    own = own_ai(kernel)
    other = (
        f"The search of your Heinzels' own AI ({own}) does it." if own else "Your Heinzels can't search the web now."
    )
    if (source := bound(kernel)) is None:
        return NONE.model_copy(update={"says": other})
    service, most = standing_of(source), month_max()
    used = SearchCount(crud.repository).used(first_of_month(), source.name)
    left = max(0, most - used)
    if service.key == "missing":
        says = f"{service.name} has no key yet. {other}"
    elif not left:
        says = f"The {most:,} searches of this month with {service.name} are used up. {other}"
    else:
        says = f"{service.name} searches the web for your Heinzels."
    return SearchStanding(
        service=service.name,
        key=service.key,
        key_page=service.key_page if service.key_page.startswith("https://") else "",
        says=says,
        used=used,
        month_max=most,
        left=left if service.left is None else min(left, service.left),
        usd_each=service.usd_each,
    )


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


def set_key(kernel: Kernel, key: str | None) -> None:
    """Hand the bound service the key the person typed, or with None have it forget the one it keeps.

    Raises:
        HeinzelError: If there is no service, or it can't keep the key; never with the key in the message.
    """
    if (source := bound(kernel)) is None:
        msg = "There is no search service to give a key to; add one first, such as Brave Search"
        raise HeinzelError(msg)
    keep_key(source, key)
