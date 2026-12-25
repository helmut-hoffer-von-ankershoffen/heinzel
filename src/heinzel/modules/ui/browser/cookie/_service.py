"""Chrome's cookies into the built-in browser, for the person only, one chosen site at a time (ADR 0173).

Who may start one: the person at the terminal (`hz ui browser cookie ...` on a terminal) or signed in to the web
app (Settings > Browser). A Heinzel's turn, an MCP client, a token, a paired device, the daemon and a call with no
caller are refused here, whatever head they came through; the operations are also on no MCP head, so no agent ever
sees them as tools. This check cannot hold back code that runs inside a call the person started (a plugin's
operation the person runs from the terminal or the web app): it only says who started the call.

Who decides: the person, in the app's own native dialog. A typed `y` on a terminal and a call with the web session
token can both come from a script, so neither completes anything. Every import and every removal first asks the app
(`cookies_consent`); it shows the sites, their counts and kinds and what it means, and only on the person's click
answers a one-time grant bound to those sites. Each hand-over (`cookies_import`, `cookies_remove`) carries that grant;
this process and the app both refuse a hand-over without a live grant, of the wrong purpose, or with a cookie outside
the granted sites, and the grant ends with the hand-over (`cookies_end`) or after five minutes. A new import or removal
asks again. The grant comes from whoever holds that app's bridge, and a program running as the same macOS user can take
the bridge while the app is not connected (`BridgeSlot`): it then learns site names, and no value.

What happens: a dry run lists the profile's sites from hosts alone. The Mac app lists them (`_app_list`), and hz never
looks at Chrome's folder itself. Site names tell a lot about a person, and what the person allows macOS is the app, not
every program that can reach hz. So the app shows a list only after a press in its own window, on every version of
macOS, and only for the grant of that press. The grant goes back to the page that asked, in the answer to its request,
and to nobody else; this process keeps, stores and logs none, and a terminal command ends its own when it is done.
`status`, which a page may ask at any time, asks the person nothing and looks at nothing of Chrome's.

An import is the app's too (`_app_import`): it asks macOS for Chrome's Safe Storage password (macOS shows its own
prompt and names Heinzel), decrypts only the chosen sites' cookies and writes them into its own built-in browser. hz
reads no key, decrypts nothing and gets no value; there is no command that would hand one over. The ledger
(`ui/browser-cookies-app.json`, mode 0600) keeps site, name, domain and path of each imported cookie, so each site can
be taken out again. What an older hz imported into the desktop app's browser is in a ledger of its own
(`ui/browser-cookies.json`); nothing is added to it, and a removal goes to the app that holds the cookies.

A process without the app's bridge (the terminal) passes the request to the one that has it over the owner-only relay
socket (ADR 0162, ADR 0117); that process checks the grant as above and forwards it to the app. Any local process of
this user can reach that socket, which is why the grant, not the socket, decides.
"""

__lazy_modules__ = [
    "heinzel.modules.ui.browser.cookie._app_import",
    "heinzel.modules.ui.browser.cookie._app_list",
    "heinzel.modules.ui.browser.cookie._grants",
    "heinzel.modules.ui.browser.cookie._sites",
]

import json
import logging
import os
import secrets
import stat
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Final, Literal, cast

from pydantic import ConfigDict, JsonValue, TypeAdapter, ValidationError

from heinzel.kernel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel._browser import NEEDS_DESKTOP, BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._browser_relay import relay
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel._private_control import private_directory
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.ui.browser.cookie._app_import import (
    NOT_CONFIRMED,
    ONLY_MAC_APP,
    OPEN_FIRST,
    AnswerRefusedError,
    app_import,
)
from heinzel.modules.ui.browser.cookie._app_list import (
    NO_TERMINAL,
    OPEN_APP,
    UPDATE_APP,
    Listing,
    NoChromeError,
    ProfilesRequest,
    ShowRequest,
    app_profiles,
    app_sites,
)
from heinzel.modules.ui.browser.cookie._grants import (
    ACTOR,
    GRANT_SECONDS,
    GRANT_TOKEN,
    NO_HAND_OVER,
    WRONG_SHAPE,
    Grant,
    book_of,
    hosts,
    parse,
    shown,
)
from heinzel.modules.ui.browser.cookie._models import (
    ChromeProfileInfo,
    ChromeProfiles,
    ChromeStatus,
    CookieImportResult,
    CookieRemoval,
    CookieSite,
    CookieSites,
    ImportedSite,
    ImportedSites,
)
from heinzel.modules.ui.browser.cookie._sites import category_of, site_of
from heinzel.modules.ui.browser.cookie._wire import (
    CONSENT_SECONDS,
    DIALOG_SITES,
    ConsentRequest,
    EndRequest,
    ImportRequest,
    LedgerEntry,
    RemoveRequest,
)
from heinzel.services.core._cookie_bridge import APP_COOKIES, COOKIES, CookieBridge
from heinzel.services.core._restart_first import RESTART_FIRST
from heinzel.spec._model import BaseModel

audit = get_logger("browser.cookie")

PERSON_AUTHENTICATIONS: Final = frozenset({"cli", "web-session"})
"""The person at this computer's terminal, or signed in to the web app; never a token or a paired device."""
APP_LEDGER: Final = "browser-cookies-app.json"
"""What the Mac app's built-in browser holds."""
LEDGER: Final = "browser-cookies.json"
"""What an older hz imported into the desktop app's built-in browser; it only gets shorter."""
APPS: Final = {True: "the Heinzel Mac app", False: "the Heinzel desktop app"}
LEDGER_LIMIT: Final = 4 * 1024 * 1024
BATCH_BYTES: Final = 40 * 1024
"""One hand-over to an app: below the relay's 64 KiB request."""
SITES_LIMIT: Final = 200
UNSUPPORTED: Final = {
    "win32": "On Windows, Chrome binds its cookie key to Chrome itself (app-bound encryption): no supported way in.",
    "linux": "On Linux, importing from Chrome is not built yet: hz reads Chrome's key only from the macOS Keychain.",
}
OTHER: Final = "Importing from Chrome works on macOS only."
AGENTS_ACT: Final = "Heinzels and other agents that use the built-in browser can then act as you on these sites."
"""The consequence the person must be told, word for word in every consent (ADR 0173)."""
REMOVE_PYTHON: Final = (
    'macOS then asks for Chrome\'s key and names Heinzel. If you ever chose "Always Allow" for Python there, remove '
    'Python: Keychain Access, login, "Chrome Safe Storage", Access Control.'
)
"""What only the person can do: no program may change who is on the access list of Chrome's key (ADR 0189)."""

Confirm = Callable[[list[str]], bool]
Tell = Callable[[], None]


class _LedgerCookie(BaseModel):
    """Where an imported cookie is, to remove it again; never its value."""

    model_config = ConfigDict(extra="forbid")

    url: str
    name: str
    domain: str
    path: str


class _LedgerSite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: str
    at: datetime
    cookies: list[_LedgerCookie]


_LEDGER = TypeAdapter(dict[str, _LedgerSite])


class NotThePersonError(HeinzelError):
    """A call the person did not start: an agent, a token, a device, the daemon, or one with no caller."""


def require_person(kernel: Kernel) -> str:
    """The person's authentication, `cli` or `web-session`.

    Raises:
        NotThePersonError: For any other caller.
    """
    caller = caller_or_none()
    try:
        authentication = kernel.resolve(CurrentUser).context().authentication
    except HeinzelError:
        authentication = None
    if (
        caller is None
        or caller.kind != "person"
        or caller.id != authentication
        or authentication not in PERSON_AUTHENTICATIONS
    ):
        msg = (
            "Only you can start importing or removing browser cookies: in Settings > Browser or on your own terminal, "
            "and the app then asks you. Agents, Heinzels, tokens, paired devices and calls without a "
            "caller cannot start it."
        )
        raise NotThePersonError(msg)
    return authentication


def _batches(items: list[dict[str, JsonValue]]) -> Iterator[list[dict[str, JsonValue]]]:
    batch: list[dict[str, JsonValue]] = []
    size = 0
    for item in items:
        length = len(json.dumps(item))
        if batch and (size + length > BATCH_BYTES or len(batch) >= 500):  # noqa: PLR2004 - the desktop's limit
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += length
    if batch:
        yield batch


def _parts(sites: list[str]) -> Iterator[list[str]]:
    """The chosen sites in parts of at most one dialog's worth.

    Yields:
        Each part, in order.
    """
    for start in range(0, len(sites), DIALOG_SITES):
        yield sites[start : start + DIALOG_SITES]


def forward(kernel: Kernel, action: str, arguments: dict[str, JsonValue], *, app: bool = False) -> dict[str, JsonValue]:
    """Pass one checked hand-over to an app at this process: the relay's end and the in-process path alike.

    `app`: to the Mac app, the only one asked to list or import; else to the desktop app, which only removes what an
    older hz imported there. A consent goes to that app's dialog and its grant is kept; an import or a removal passes
    only with the live grant of its purpose and only for the granted sites; the app checks the same again. The grant to
    show lists is not kept here and not checked here: the app alone does, so nobody else can use it from this process.

    Raises:
        HeinzelError: If the request is not a cookie hand-over of the right shape, or the app's answer is not one.
        NotGrantedError: If an import or a removal carries no live grant for its sites.
        BrowserError: If the app is not connected, or it refuses.
    """
    request = parse(action, arguments)
    if not app and (
        isinstance(request, ShowRequest | ProfilesRequest | ImportRequest)
        or (isinstance(request, ConsentRequest) and request.purpose == "import")
    ):
        raise HeinzelError(ONLY_MAC_APP)
    if isinstance(request, ConsentRequest):
        arguments = shown(request)
    bridge = _bridge(kernel, app=app)
    book = book_of(bridge)
    if isinstance(request, RemoveRequest | ImportRequest):
        book.check(request.grant, "remove" if isinstance(request, RemoveRequest) else "import", hosts(request))
    elif isinstance(request, EndRequest) and action == "cookies_end":
        book.end(request.grant)
    answer = bridge.request(BrowserCommand(actor=ACTOR, kind="person", action=action, arguments=arguments))
    if isinstance(request, ConsentRequest):
        token = answer.get("grant")
        if answer.get("allowed") is not True:
            return {"allowed": False}
        if not isinstance(token, str) or not GRANT_TOKEN.fullmatch(token):
            msg = "The app's answer to the cookie dialog is not a grant."
            raise HeinzelError(msg)
        sites = frozenset(item.site for item in request.sites)
        book.keep(Grant(token, request.purpose, sites, time.monotonic() + GRANT_SECONDS))
        return {"allowed": True, "grant": token}
    return answer


def _bridge(kernel: Kernel, *, app: bool) -> BrowserBridge:
    return kernel.resolve(CookieBridge) if app else kernel.resolve(BrowserBridge)


def current_system() -> str:
    """This computer's system, as `sys.platform` names it."""
    return sys.platform


class CookieImport:
    """The dry run, the import, the list and the per-site undo."""

    def __init__(self, kernel: Kernel, *, system: str | None = None, clock: Callable[[], float] = time.time) -> None:
        """For this computer's `system`, as `sys.platform` names it."""
        self._kernel = kernel
        self._system = system or current_system()
        self._clock = clock
        self._lock = threading.Lock()

    # --- what Chrome has, as the Mac app shows it ---

    def _refusal(self) -> str | None:
        if self._system == "darwin":
            return None
        return UNSUPPORTED.get(self._system, OTHER)

    def _supported(self) -> None:
        reason = self._refusal()
        if reason is not None:
            raise HeinzelError(reason)

    def status(self) -> ChromeStatus:
        """Whether an import is possible here; it asks the person nothing and looks at nothing of Chrome's."""
        require_person(self._kernel)
        reason = self._refusal()
        if reason is not None:
            return ChromeStatus(supported=False, reason=reason)
        return ChromeStatus(supported=True, desktop=self._connected(app=True))

    def profiles(self, grant: str | None = None, tell: Tell | None = None) -> ChromeProfiles:
        """Chrome's profiles here, or why there are none. The app asks the person first, unless `grant` is still good.

        `tell` says at a terminal that the app's window waits; without it nobody is there.

        Raises:
            HeinzelError: If a script on a terminal asks.
        """
        shown_to = self._viewer(tell)
        reason = self._refusal()
        if reason is not None:
            return ChromeProfiles(supported=False, reason=reason)
        app = self._app()
        listing = self._listing(grant, shown_to, tell)
        try:
            found = app_profiles(self._able(app, listing))
        except HeinzelError as exc:
            return ChromeProfiles(
                supported=not isinstance(exc, NoChromeError),
                reason=str(exc),
                desktop=app is not None,
                grant=self._handed(listing, shown_to),
            )
        return ChromeProfiles(
            supported=True,
            profiles=[ChromeProfileInfo(id=folder, name=name) for folder, name in found],
            desktop=True,
            grant=self._handed(listing, shown_to),
        )

    def _viewer(self, tell: Tell | None) -> str:
        """Who asks for a list: the person signed in to the web app, or at a terminal and there.

        Raises:
            HeinzelError: For anybody else, and for a script on a terminal, before the app is asked anything.
        """
        authentication = require_person(self._kernel)
        if authentication == "cli" and tell is None:
            raise HeinzelError(NO_TERMINAL)
        return authentication

    def _app(self) -> bool | None:
        """Whether the connected Mac app can show lists; None without one. The question is silent."""
        try:
            return self._send("cookies_probe", {}, app=True).get("lists") is True
        except HeinzelError:
            return None

    @staticmethod
    def _able(app: bool | None, listing: Listing) -> Listing:
        """The listing, if the app can show one.

        Raises:
            BrowserError: If the Mac app is not open, or too old.
        """
        if not app:
            raise BrowserError(OPEN_APP if app is None else UPDATE_APP, code="unavailable")
        return listing

    def _listing(self, grant: str | None, shown_to: str, tell: Tell | None = None) -> Listing:
        """What this caller may be shown. A terminal brings no grant: it would stand in its history."""
        return Listing(self._list, grant if shown_to == "web-session" else None, tell)

    def _handed(self, listing: Listing, shown_to: str) -> str | None:
        """The grant for the page that asked; a terminal's ends here, since its command is done."""
        if shown_to == "web-session":
            return listing.grant
        self._drop(listing)
        return None

    def _drop(self, listing: Listing, brought: str | None = None) -> None:
        """End a grant made here that nobody could bring again. The page still holds the one it brought."""
        if listing.grant is not None and listing.grant != brought:
            self._end(listing.grant, app=True)

    def _list(self, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Ask the Mac app for a list, or for the person's press.

        Raises:
            HeinzelError: If it can't be asked. An older hz that holds the app's bridge has to restart first.
        """
        try:
            return self._send(action, arguments, app=True)
        except HeinzelError as exc:
            if str(exc) in {NO_HAND_OVER, WRONG_SHAPE}:
                raise HeinzelError(RESTART_FIRST) from None
            raise

    def preview(self, profile: str, grant: str | None = None, tell: Tell | None = None) -> CookieSites:
        """The dry run: the profile's sites with their cookie counts, read from hosts alone; no Keychain.

        `grant` and `tell` as for `profiles`.

        Raises:
            HeinzelError: If the person did not allow it, macOS keeps the app out, or a script on a terminal asks.
        """
        shown_to = self._viewer(tell)
        self._supported()
        listing = self._listing(grant, shown_to, tell)
        try:
            counts, skipped = app_sites(self._able(self._app(), listing), profile)
        except HeinzelError:
            self._drop(listing, grant)
            raise
        imported = {*self._read_ledger(app=True), *self._read_ledger(app=False)}
        return CookieSites(
            profile=profile,
            sites=[
                CookieSite(site=site, cookies=count, category=category_of(site), imported=site in imported)
                for site, count in sorted(counts.items())
            ],
            skipped=skipped,
            grant=self._handed(listing, shown_to),
        )

    # --- the import ---

    def import_sites(
        self, profile: str, sites: Iterable[str], confirm: Confirm | None = None, *, grant: str | None = None
    ) -> CookieImportResult:
        """Have the Mac app import the chosen sites' cookies into its built-in browser.

        It counts them first, for which the app asks the person as for any list, unless `grant` is still good.

        `confirm` asks the person at a terminal first, as a courtesy; the web app's own dialog is that question
        there. Neither decides: the Mac app's native dialog does, before it asks macOS for Chrome's key.

        Raises:
            HeinzelError: If a site is not in the profile, the person said no, or macOS refused.
            BrowserError: If the Mac app is not open.
        """
        authentication = require_person(self._kernel)
        self._supported()
        chosen = sorted({str(site).strip().lower() for site in sites})
        if not chosen or len(chosen) > SITES_LIMIT:
            msg = f"Choose between 1 and {SITES_LIMIT} sites to import; the dry run lists them."
            raise HeinzelError(msg)
        if any(site_of(site) != site for site in chosen):
            msg = "Name each site as the dry run lists it, such as example.org."
            raise HeinzelError(msg)
        # Before the app is asked: a script on a terminal brings no window up.
        if authentication == "cli" and (confirm is None or not confirm(chosen)):
            msg = "Nothing was imported."
            raise HeinzelError(msg)
        app = self._app()
        if app is None:
            raise BrowserError(ONLY_MAC_APP, code="unavailable")
        listing = self._listing(grant, authentication)
        try:
            counts, _skipped = app_sites(self._able(app, listing), profile)
        finally:
            self._drop(listing, grant)
        missing = sorted(set(chosen) - set(counts))
        if missing:
            msg = f"This Chrome profile has no cookies to import for {', '.join(missing)}."
            raise HeinzelError(msg)
        # One dialog shows every site it grants, so a longer choice is asked in parts, each its own grant.
        parts: list[CookieImportResult] = []
        for part in _parts(chosen):
            given = self._consent(
                "import", profile, {site: counts[site] for site in part}, done=sum(len(x.sites) for x in parts)
            )
            try:
                parts.append(self._by_app(profile, part, given))
            finally:
                self._end(given, app=True)
        result = CookieImportResult(
            profile=profile,
            sites=[item for each in parts for item in each.sites],
            imported=sum(each.imported for each in parts),
            skipped=sum(each.skipped for each in parts),
        )
        log_event(
            audit,
            "browser.cookie.import",
            by=authentication,
            profile=profile,
            sites=len(chosen),
            imported=result.imported,
            skipped=result.skipped,
        )
        return result

    def _by_app(self, profile: str, part: list[str], grant: str) -> CookieImportResult:
        """Let the signed Mac app import one part and keep the names it answers.

        Raises:
            AnswerRefusedError: If its answer is not counts and names of these sites alone. No count of it is
                believed, but what it names in these sites may be in the browser now, so that undo is kept.
            HeinzelError: If the app did not take the acknowledgement; it then undoes the import itself.
        """
        try:
            result, entries = app_import(partial(self._send, app=True), profile, part, grant)
        except AnswerRefusedError as refused:
            self._remember_app(profile, refused.named)
            raise
        self._remember_app(profile, entries)
        # Only now may the cookies stay: the app takes an import out again that nobody acknowledged (ADR 0189).
        try:
            self._send("cookies_ack", {"grant": grant}, app=True)
        except HeinzelError:
            raise HeinzelError(NOT_CONFIRMED) from None
        return result

    # --- the list and the undo ---

    def imported(self) -> ImportedSites:
        """The sites imported so far."""
        require_person(self._kernel)
        found: dict[str, ImportedSite] = {}
        for app in (False, True):  # a site both browsers hold is one line, as it was imported last
            for site, entry in self._read_ledger(app=app).items():
                held = found[site].cookies if site in found else 0
                found[site] = ImportedSite(
                    site=site, cookies=held + len(entry.cookies), profile=entry.profile, at=entry.at
                )
        return ImportedSites(sites=[found[site] for site in sorted(found)])

    def remove(self, sites: Iterable[str], *, everything: bool = False) -> CookieRemoval:
        """Take the imported cookies of these sites (or of all) out of the built-in browser that holds them.

        Raises:
            HeinzelError: If a site was not imported.
            BrowserError: If an app that holds some of them is not open; nothing is removed then.
        """
        authentication = require_person(self._kernel)
        ledgers = {app: self._read_ledger(app=app) for app in APPS}
        known = {site for ledger in ledgers.values() for site in ledger}
        chosen = sorted(known) if everything else sorted({str(site).strip().lower() for site in sites})
        if not chosen:
            msg = "Name a site to remove, or remove all." if not everything else "No imported cookies to remove."
            raise HeinzelError(msg)
        unknown = [site for site in chosen if site not in known]
        if unknown:
            msg = f"No cookies were imported for {', '.join(unknown)}."
            raise HeinzelError(msg)
        held = {app: [site for site in chosen if site in ledger] for app, ledger in ledgers.items()}
        for app, mine in held.items():  # both are asked before either removes anything
            if mine and not self._connected(app=app):
                raise BrowserError(OPEN_FIRST.format(sites=", ".join(mine), app=APPS[app]), code="unavailable")
        removed = done = 0
        for app, mine in held.items():
            for part in _parts(mine):
                removed += self._remove(part, ledgers[app], app=app, done=done)
                done += len(part)
        log_event(audit, "browser.cookie.remove", by=authentication, sites=len(chosen), cookies=removed)
        return CookieRemoval(sites=chosen, cookies=removed)

    def _remove(self, part: list[str], ledger: dict[str, _LedgerSite], *, app: bool, done: int) -> int:
        """One dialog's worth of sites out of one app's browser and its ledger; how many cookies."""
        removals: list[dict[str, JsonValue]] = [
            {"url": item.url, "name": item.name} for site in part for item in ledger[site].cookies
        ]
        grant = self._consent("remove", None, {site: len(ledger[site].cookies) for site in part}, done=done, app=app)
        try:
            for batch in _batches(removals):
                self._send("cookies_remove", {"grant": grant, "cookies": list[JsonValue](batch)}, app=app)
        finally:
            self._end(grant, app=app)
        with self._lock:
            current = self._read_ledger(app=app)
            for site in part:
                current.pop(site, None)
            self._write_ledger(current, app=app)
        return len(removals)

    # --- the two apps ---

    def _connected(self, *, app: bool) -> bool:
        """Whether that app is connected, here or to another process of this person."""
        try:
            self._send("cookies_probe", {}, app=app)
        except HeinzelError:
            return False
        return True

    def _consent(
        self,
        purpose: Literal["import", "remove"],
        profile: str | None,
        sites: dict[str, int],
        *,
        done: int = 0,
        app: bool = True,
    ) -> str:
        """Ask the person in that app's own dialog; the grant it answers binds the hand-over to `sites`.

        Raises:
            HeinzelError: If the person did not allow it, or the dialog could not be shown.
        """
        request: dict[str, JsonValue] = {
            "purpose": purpose,
            "sites": [
                {"site": site, "cookies": count, "kind": category_of(site)} for site, count in sorted(sites.items())
            ],
            "seconds": CONSENT_SECONDS,
        }
        if profile is not None:
            request["profile"] = profile
        answer = self._send("cookies_consent", request, app=app)
        grant = answer.get("grant")
        if answer.get("allowed") is not True or not isinstance(grant, str) or not grant:
            verb = "imported" if purpose == "import" else "removed"
            msg = (
                f"The first {done} sites were {verb}; the rest was not: you did not allow it in the app."
                if done
                else f"Nothing was {verb}: you did not allow it in the app."
            )
            raise HeinzelError(msg)
        return grant

    def _end(self, grant: str, *, app: bool) -> None:
        """End the grant at that app; one it could not hear ends there after five minutes anyway."""
        try:
            self._send("cookies_end", {"grant": grant}, app=app)
        except HeinzelError as exc:
            log_event(audit, "browser.cookie.grant_not_ended", level=logging.WARNING, error=str(exc))

    def _send(self, action: str, arguments: dict[str, JsonValue], *, app: bool) -> dict[str, JsonValue]:
        """Hand one request to that app, here or through the process that holds its bridge.

        Raises:
            BrowserError: If the app is not connected.
            HeinzelError: If the app or the relay refused it.
        """
        if _bridge(self._kernel, app=app).available:
            return forward(self._kernel, action, arguments, app=app)
        answer = relay(self._kernel.settings.state_dir, APP_COOKIES if app else COOKIES, "", action, arguments)
        if answer is None:
            raise BrowserError(ONLY_MAC_APP if app else NEEDS_DESKTOP, code="unavailable")
        result = answer.get("result")
        if not isinstance(result, dict):
            error = answer.get("error")
            raise HeinzelError(error if isinstance(error, str) else "The app did not take the request.")
        return result

    # --- the ledger: names and places, never values ---

    def _ledger_path(self, *, app: bool) -> Path:
        return self._kernel.settings.state_dir / "ui" / (APP_LEDGER if app else LEDGER)

    def _read_ledger(self, *, app: bool) -> dict[str, _LedgerSite]:
        path = self._ledger_path(app=app)
        try:
            private_directory(path.parent, create=False)
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                msg = "The imported-cookie list is not private to you; hz does not use it."
                raise HeinzelError(msg)
            data = handle.read(LEDGER_LIMIT + 1)
        try:
            document: object = json.loads(data) if len(data) <= LEDGER_LIMIT else None
            sites = cast("dict[str, object]", document).get("sites") if isinstance(document, dict) else None
            return _LEDGER.validate_python(sites)
        except (ValueError, ValidationError):
            msg = "The imported-cookie list cannot be read."
            raise HeinzelError(msg) from None

    def _write_ledger(self, sites: dict[str, _LedgerSite], *, app: bool) -> None:
        path = self._ledger_path(app=app)
        private_directory(path.parent)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w") as handle:
                listed = _LEDGER.dump_python(sites, mode="json", exclude_none=True)
                json.dump({"version": 1, "sites": listed}, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _remember_app(self, profile: str, entries: dict[str, list[LedgerEntry]]) -> None:
        """Keep what the Mac app says it wrote, beside what is known of the same site."""
        at = datetime.fromtimestamp(self._clock(), UTC)
        with self._lock:
            current = self._read_ledger(app=True)
            for site, items in entries.items():
                if not items:
                    continue
                before = current[site].cookies if site in current else []
                merged = {(item.url, item.name): item for item in before}
                merged |= {(item.url, item.name): _LedgerCookie(**item.model_dump()) for item in items}
                current[site] = _LedgerSite(profile=profile, at=at, cookies=list(merged.values()))
            self._write_ledger(current, app=True)
