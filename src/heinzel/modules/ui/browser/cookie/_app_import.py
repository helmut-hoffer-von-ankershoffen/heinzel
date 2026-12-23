"""The import done by the signed Mac app itself (bead ei58y, flag `app_cookie_import`).

With the flag on, this process never asks the Keychain and never sees a cookie value. After the person's grant it
sends `cookies_import {grant, profile, sites}`; the signed Mac app reads Chrome's Safe Storage password (macOS binds
"Always Allow" to that app's signature, not to a Python interpreter), decrypts the chosen sites' cookies, writes them
into its browser and answers counts and the ledger: names, domains and paths. An answer with any other field (a
`value`), with a cookie outside the asked sites, or whose counts do not match its ledger is refused whole: no count of
it is believed. The entries of it that name a cookie of an asked site are still kept (`AnswerRefusedError.named`), so
a cookie the app did write is never left in the browser without its undo. Whoever holds the bridge so learns site
names only, which Chrome's cookie file shows anyway.

The flag is read from the person's own files, never from a project's `hz.toml`: a folder hz is started in can
neither switch the app's import on nor switch hz's own Keychain read back on.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._models", "heinzel.modules.ui.browser.cookie._sites"]

from collections.abc import Callable
from pathlib import Path
from typing import Final

from pydantic import JsonValue, ValidationError

from heinzel import Config
from heinzel.kernel import KERNEL_SECTION, HeinzelError, Settings, feature_enabled
from heinzel.modules.ui.browser.cookie._models import CookieImportResult, SiteImport
from heinzel.modules.ui.browser.cookie._sites import site_of
from heinzel.modules.ui.browser.cookie._wire import ImportAnswer, LedgerEntry

FEATURE: Final = "app_cookie_import"
REFUSED: Final = "The Mac app's answer to the cookie import is not counts and names alone, so it is not used."
NO_VALUES: Final = (
    "The signed Mac app imports these cookies itself; a hand-over with cookie values is refused (bead ei58y)."
)
NO_KEY: Final = (
    "The Heinzel Mac app reads Chrome's key and imports the cookies itself; hz's own programs do not read that key."
)
ONLY_MAC_APP: Final = (
    "Sign-ins from Chrome are imported by the Heinzel Mac app, which reads Chrome's key itself. "
    "Open the Heinzel Mac app and import there."
)
NOT_CONFIRMED: Final = (
    "The Heinzel Mac app did not confirm this import, so it takes these cookies out of its browser again. Try again."
)
OTHER_BROWSER: Final = (
    "The sign-ins of {sites} were imported into the built-in browser of {app}. Remove them there first: "
    "open {app} and use Settings > Browser."
)
MAC_APP: Final = "mac-app"
"""The taker a ledger site names when the Mac app wrote its cookies; none is the desktop app (Electron)."""
NAMED_LIMIT: Final = 5000
"""Entries of a refused answer kept for the undo at most: 25 sites of Chrome's 180 cookies each, and some room."""

Send = Callable[[str, dict[str, JsonValue]], dict[str, JsonValue]]


class AnswerRefusedError(HeinzelError):
    """An answer of the app that is not counts and names of the asked sites alone."""

    def __init__(self, named: dict[str, list[LedgerEntry]]) -> None:
        """Carry the entries that do name a cookie of an asked site, for the undo."""
        super().__init__(REFUSED)
        self.named = named


def _own_settings() -> Settings:
    return Config.load(Path.home()).settings(Settings, KERNEL_SECTION)


def app_decrypts() -> bool:
    """Whether the signed Mac app, not any program of hz, reads Chrome's key and decrypts.

    The person's own files, read afresh: a project's hz.toml can't switch the flag. Off when unreadable.
    """
    try:
        return feature_enabled(_own_settings(), FEATURE)
    except (HeinzelError, OSError, ValueError):
        return False


def _site_of(entry: LedgerEntry) -> str | None:
    """The site both the url and the domain of a ledger entry lie in, or None."""
    site = site_of(entry.url.split("://", 1)[1].split("/", 1)[0])
    return site if site is not None and site_of(entry.domain.lstrip(".")) == site else None


def _named(answer: dict[str, JsonValue], asked: set[str]) -> dict[str, list[LedgerEntry]]:
    """What a refused answer still names: each entry that is one on its own and lies in an asked site."""
    ledger = answer.get("ledger")
    named: dict[str, list[LedgerEntry]] = {}
    for item in (ledger if isinstance(ledger, list) else [])[:NAMED_LIMIT]:
        try:
            entry = LedgerEntry.model_validate(item)
        except ValidationError:
            continue
        site = _site_of(entry)
        if site is not None and site in asked:
            named.setdefault(site, []).append(entry)
    return named


def app_import(
    send: Send, profile: str, sites: list[str], grant: str
) -> tuple[CookieImportResult, dict[str, list[LedgerEntry]]]:
    """Ask the app to import `sites` under `grant`; its checked result and the ledger entries per site.

    Raises:
        AnswerRefusedError: If the answer has a field beyond counts and names, a cookie outside `sites`, or counts
            that do not match its ledger; it carries the entries that still name a cookie of `sites`.
    """
    answer = send("cookies_import", {"grant": grant, "profile": profile, "sites": list[JsonValue](sites)})
    asked = set(sites)
    try:
        checked = ImportAnswer.model_validate(answer)
    except ValidationError:
        raise AnswerRefusedError(_named(answer, asked)) from None
    entries: dict[str, list[LedgerEntry]] = {site: [] for site in sites}
    for entry in checked.ledger:
        site = _site_of(entry)
        if site is None or site not in asked:
            raise AnswerRefusedError(_named(answer, asked))
        entries[site].append(entry)
    counts = {item.site: item for item in checked.sites}
    if set(counts) - asked or any(
        len(entries[site]) != (counts[site].imported if site in counts else 0) for site in sites
    ):
        raise AnswerRefusedError(_named(answer, asked))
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
