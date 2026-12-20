"""The import done by the signed Mac app itself (bead ei58y, flag `app_cookie_import`).

With the flag on, this process never asks the Keychain and never sees a cookie value. After the person's grant it
sends `cookies_import {grant, profile, sites}`; the signed Mac app reads Chrome's Safe Storage password (macOS binds
"Always Allow" to that app's signature, not to a Python interpreter), decrypts the chosen sites' cookies, writes them
into its browser and answers counts and the ledger: names, domains and paths. An answer with any other field (a
`value`), with a cookie outside the asked sites, or whose counts do not match its ledger is refused whole, and nothing
of it is remembered. Whoever holds the bridge so learns site names only, which Chrome's cookie file shows anyway.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._models", "heinzel.modules.ui.browser.cookie._sites"]

from collections.abc import Callable
from typing import Final

from pydantic import JsonValue, ValidationError

from heinzel.kernel import HeinzelError, Settings, feature_enabled
from heinzel.modules.ui.browser.cookie._models import CookieImportResult, SiteImport
from heinzel.modules.ui.browser.cookie._sites import site_of
from heinzel.modules.ui.browser.cookie._wire import ImportAnswer, LedgerEntry

FEATURE: Final = "app_cookie_import"
REFUSED: Final = "The Mac app's answer to the cookie import is not counts and names alone, so it is not used."
NO_VALUES: Final = (
    "The signed Mac app imports these cookies itself; a hand-over with cookie values is refused (bead ei58y)."
)

Send = Callable[[str, dict[str, JsonValue]], dict[str, JsonValue]]


def app_decrypts(settings: Settings) -> bool:
    """Whether the signed Mac app, not this process, reads Chrome's key and decrypts."""
    return feature_enabled(settings, FEATURE)


def app_import(
    send: Send, profile: str, sites: list[str], grant: str
) -> tuple[CookieImportResult, dict[str, list[LedgerEntry]]]:
    """Ask the app to import `sites` under `grant`; its checked result and the ledger entries per site.

    Raises:
        HeinzelError: If the answer has a field beyond counts and names, a cookie outside `sites`, or counts that do
            not match its ledger.
    """
    answer = send("cookies_import", {"grant": grant, "profile": profile, "sites": list[JsonValue](sites)})
    try:
        checked = ImportAnswer.model_validate(answer)
    except ValidationError:
        raise HeinzelError(REFUSED) from None
    asked = set(sites)
    entries: dict[str, list[LedgerEntry]] = {site: [] for site in sites}
    for entry in checked.ledger:
        host = entry.url.split("://", 1)[1].split("/", 1)[0]
        site = site_of(host)
        if site not in asked or site_of(entry.domain.lstrip(".")) != site:
            raise HeinzelError(REFUSED)
        entries[site].append(entry)
    counts = {item.site: item for item in checked.sites}
    if set(counts) - asked or any(
        len(entries[site]) != (counts[site].imported if site in counts else 0) for site in sites
    ):
        raise HeinzelError(REFUSED)
    result = [
        SiteImport(
            site=site,
            imported=len(entries[site]),
            skipped=counts[site].skipped if site in counts else 0,
        )
        for site in sites
    ]
    imported = sum(item.imported for item in result)
    return CookieImportResult(
        profile=profile, sites=result, imported=imported, skipped=sum(item.skipped for item in result)
    ), entries
