"""Chrome's cookies into the built-in browser, for the person only, one chosen site at a time (ADR 0173).

Who may start one: the person at the terminal (`hz ui browser cookie ...` on a terminal) or signed in to the web
app (Settings > Browser). A Heinzel's turn, an MCP client, a token, a paired device, the daemon and a call with no
caller are refused here, whatever head they came through; the operations are also on no MCP head, so no agent ever
sees them as tools. This check cannot hold back code that runs inside a call the person started (a plugin's
operation the person runs from the terminal or the web app): it only says who started the call.

Who decides: the person, in the desktop app's own native dialog. A typed `y` on a terminal and a call with the web
session token can both come from a script, so neither completes anything. Every import and every removal first asks
the desktop app (`cookies_consent`); its main process shows the sites, their counts and kinds and what the import
means, and only on the person's click answers a one-time grant bound to those sites. Each hand-over (`cookies_set`,
`cookies_remove`) carries that grant; this process and the desktop both refuse a hand-over without a live grant, of
the wrong purpose, or with a cookie outside the granted sites, and the grant ends with the hand-over
(`cookies_end`) or after five minutes. A new import or removal asks again. What this does not hold back: the grant
comes from whoever holds the browser bridge, and a program running as the same macOS user can take the bridge while
no desktop app is connected (`BridgeSlot` refuses it only while one is), and it can cause that moment (a service
restart, ending the app), and answer the consent itself (bead ei58y). With the flag `app_cookie_import` the signed
Mac app reads Chrome's key and decrypts instead (`_app_import`): such a holder then learns site names only, this
module loads neither `_keychain` nor `_crypto`, and a desktop that does not import by itself (the Electron app) is
told so before any dialog.

What happens: a dry run lists the profile's sites from hosts alone. An import asks macOS for Chrome's Safe Storage
password (macOS shows its own prompt), derives the key, decrypts only the chosen sites' cookies, drops the key and
the password, and hands the cookies with their own attributes to the desktop app, which writes them into the built-in
browser's website partition and nowhere else. The values exist in this process between decryption and that hand-over
and are never logged, returned, stored or sent anywhere else. The ledger (`ui/browser-cookies.json`, mode 0600) keeps
site, name, domain and path of each imported cookie, never a value, so each site can be taken out again. It is
written after every batch the desktop took, so a hand-over that fails half way still leaves an undo for what came in.

A process without the desktop's bridge (the terminal) passes the cookies to the one that has it over the owner-only
relay socket (ADR 0162, ADR 0117); that process checks the grant as above and forwards them to the desktop. Any
local process of this user can reach that socket, which is why the grant, not the socket, decides.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._app_import", "heinzel.modules.ui.browser.cookie._sites"]

import json
import logging
import os
import re
import secrets
import stat
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError

from heinzel.kernel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel._browser import NEEDS_DESKTOP, BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._browser_relay import relay
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel._private_control import private_directory
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.ui.browser.cookie import _chrome
from heinzel.modules.ui.browser.cookie._app_import import (
    NO_KEY,
    NO_VALUES,
    ONLY_MAC_APP,
    AnswerRefusedError,
    app_decrypts,
    app_import,
)
from heinzel.modules.ui.browser.cookie._models import (
    ChromeProfileInfo,
    ChromeProfiles,
    CookieImportResult,
    CookieRemoval,
    CookieSite,
    CookieSites,
    ImportedSite,
    ImportedSites,
    SiteImport,
)
from heinzel.modules.ui.browser.cookie._sites import category_of, host_in_site, site_of
from heinzel.modules.ui.browser.cookie._wire import (
    CONSENT_SECONDS,
    DIALOG_SITES,
    GRANT,
    ConsentRequest,
    EndRequest,
    ImportRequest,
    LedgerEntry,
    RemoveRequest,
    SetRequest,
    WireCookie,
)

if TYPE_CHECKING:
    from heinzel.modules.ui.browser.cookie import _crypto

audit = get_logger("browser.cookie")

PERSON_AUTHENTICATIONS: Final = frozenset({"cli", "web-session"})
"""The person at this computer's terminal, or signed in to the web app; never a token or a paired device."""
LEDGER: Final = "browser-cookies.json"
LEDGER_LIMIT: Final = 4 * 1024 * 1024
BATCH_BYTES: Final = 40 * 1024
"""One hand-over to the desktop: below the relay's 64 KiB request."""
SITES_LIMIT: Final = 200
CHROME_MAC: Final = Path("Library/Application Support/Google/Chrome")
ACTOR: Final = "cookie-import"
UNSUPPORTED: Final = {
    "win32": "On Windows, Chrome binds its cookie key to Chrome itself (app-bound encryption): no supported way in.",
    "linux": "On Linux, importing from Chrome is not built yet: hz reads Chrome's key only from the macOS Keychain.",
}
OTHER: Final = "Importing from Chrome works on macOS only."
SAME_SITE: Final = {-1: "unspecified", 0: "no_restriction", 1: "lax", 2: "strict"}
GRANT_SECONDS: Final = 300.0
"""How long a grant from the dialog lives if its hand-over never ends it."""
_GRANT_TOKEN: Final = re.compile(GRANT)
NO_GRANT: Final = (
    "This cookie hand-over carries no grant from the desktop app's own dialog for these sites, so it is refused."
)
AGENTS_ACT: Final = "Heinzels and other agents that use the built-in browser can then act as you on these sites."
"""The consequence the person must be told, word for word in every consent (ADR 0173)."""
ALWAYS_ALLOW: Final = (
    'When macOS asks for Chrome\'s key, choose "Allow", not "Always Allow": "Always Allow" lets the program macOS '
    "names read Chrome's key again without asking you, for any of Chrome's cookies, also outside hz."
)

PasswordSource = Callable[[], bytearray]
Confirm = Callable[[list[str]], bool]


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


class NotGrantedError(HeinzelError):
    """A cookie hand-over the person did not allow in the desktop app's dialog, or for other sites."""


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
            "and the desktop app then asks you. Agents, Heinzels, tokens, paired devices and calls without a "
            "caller cannot start it."
        )
        raise NotThePersonError(msg)
    return authentication


def wire_cookie(cookie: _chrome.ChromeCookie, value: str) -> dict[str, JsonValue]:
    """The Electron form of a Chrome cookie, every attribute as Chrome stored it.

    A host-only cookie gets no `domain` (Electron then keeps it host-only); a domain cookie keeps its leading dot.
    A cookie without an expiry stays a session cookie.
    """
    host = cookie.host.lower()
    bare = host.lstrip(".")
    scheme = "https" if cookie.secure else "http"
    wire: dict[str, JsonValue] = {
        "url": f"{scheme}://{bare}{cookie.path}",
        "name": cookie.name,
        "value": value,
        "path": cookie.path,
        "secure": cookie.secure,
        "httpOnly": cookie.http_only,
        "sameSite": SAME_SITE.get(cookie.same_site, "unspecified"),
    }
    if host.startswith("."):
        wire["domain"] = host
    if cookie.expires is not None:
        wire["expirationDate"] = cookie.expires
    return wire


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


@dataclass(frozen=True, slots=True)
class _Grant:
    token: str
    purpose: Literal["import", "remove"]
    sites: frozenset[str]
    until: float


class _GrantBook:
    """The one live grant the desktop's dialog gave through this process's bridge."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._grant: _Grant | None = None

    def keep(self, grant: _Grant) -> None:
        with self._lock:
            self._grant = grant

    def check(self, token: str, purpose: str, hosts: Iterable[str]) -> None:
        """Pass only the live grant of `purpose` whose sites cover every host.

        Raises:
            NotGrantedError: For any other token, purpose or host, and for a grant past its time.
        """
        with self._lock:
            grant = self._grant
            if grant is not None and grant.until <= time.monotonic():
                self._grant = grant = None
        if (
            grant is None
            or not secrets.compare_digest(grant.token, token)
            or grant.purpose != purpose
            or not all(any(host_in_site(host, site) for site in grant.sites) for host in hosts)
        ):
            raise NotGrantedError(NO_GRANT)

    def end(self, token: str) -> None:
        with self._lock:
            if self._grant is not None and secrets.compare_digest(self._grant.token, token):
                self._grant = None


_BOOKS: Final[weakref.WeakKeyDictionary[BrowserBridge, _GrantBook]] = weakref.WeakKeyDictionary()
_BOOKS_LOCK: Final = threading.Lock()


def _book(bridge: BrowserBridge) -> _GrantBook:
    with _BOOKS_LOCK:
        return _BOOKS.setdefault(bridge, _GrantBook())


def _url_host(url: str) -> str:
    return url.split("://", 1)[1].split("/", 1)[0]


def _hosts(request: SetRequest | RemoveRequest | ImportRequest) -> list[str]:
    if isinstance(request, ImportRequest):
        return list(request.sites)
    hosts = [_url_host(cookie.url) for cookie in request.cookies]
    if isinstance(request, SetRequest):
        hosts += [cookie.domain for cookie in request.cookies if cookie.domain is not None]
    return hosts


def _parse(action: str, arguments: dict[str, JsonValue]) -> BaseModel | None:
    """The checked request of one hand-over; None for the probe.

    Raises:
        HeinzelError: If it is no cookie hand-over, or not of its shape.
    """
    if action == "cookies_probe" and not arguments:
        return None
    models: dict[str, type[BaseModel]] = {
        "cookies_consent": ConsentRequest,
        "cookies_set": SetRequest,
        "cookies_import": ImportRequest,
        "cookies_remove": RemoveRequest,
        "cookies_end": EndRequest,
    }
    model = models.get(action)
    if model is None:
        msg = "This is not a cookie hand-over."
        raise HeinzelError(msg)
    try:
        return model.model_validate(arguments)
    except ValidationError:
        msg = "This cookie hand-over has the wrong shape."
        raise HeinzelError(msg) from None


def _parts(sites: list[str]) -> Iterator[list[str]]:
    """The chosen sites in parts of at most one dialog's worth.

    Yields:
        Each part, in order.
    """
    for start in range(0, len(sites), DIALOG_SITES):
        yield sites[start : start + DIALOG_SITES]


def _shown(request: ConsentRequest) -> dict[str, JsonValue]:
    """The consent as the dialog shows it, never on the sender's word.

    Each site a registrable domain, its kind from hz's own list, sensitive sites first, at most one dialog's worth.

    Raises:
        HeinzelError: If a site is no registrable domain, is named twice, or there are more than one dialog shows.
    """
    names = [item.site for item in request.sites]
    if len(names) > DIALOG_SITES or len(set(names)) != len(names):
        msg = f"One question names at most {DIALOG_SITES} different sites."
        raise HeinzelError(msg)
    if any(site_of(name) != name for name in names):
        msg = "A site in this question is no registrable domain, so the desktop app is not asked."
        raise HeinzelError(msg)
    sites: list[JsonValue] = [
        {"site": item.site, "cookies": item.cookies, "kind": category_of(item.site)}
        for item in sorted(request.sites, key=lambda item: (category_of(item.site) is None, item.site))
    ]
    shown: dict[str, JsonValue] = {"purpose": request.purpose, "sites": sites, "seconds": request.seconds}
    if request.profile is not None:
        shown["profile"] = request.profile
    return shown


def forward(kernel: Kernel, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Pass one checked hand-over to this process's desktop: the relay's end and the in-process path alike.

    A consent goes to the desktop's dialog and its grant is kept; a set or a removal passes only with the live grant
    of its purpose and only for the granted sites; the desktop checks the same again.

    Raises:
        HeinzelError: If the request is not a cookie hand-over of the right shape, or the desktop's answer is not one.
        NotGrantedError: If a set or a removal carries no live grant for its sites.
        BrowserError: If no desktop is connected, or it refuses.
    """
    request = _parse(action, arguments)
    if isinstance(request, ConsentRequest):
        arguments = _shown(request)
    if isinstance(request, SetRequest) and app_decrypts():
        raise NotGrantedError(NO_VALUES)
    bridge = kernel.resolve(BrowserBridge)
    book = _book(bridge)
    if isinstance(request, SetRequest | RemoveRequest | ImportRequest):
        book.check(request.grant, "remove" if isinstance(request, RemoveRequest) else "import", _hosts(request))
    elif isinstance(request, EndRequest):
        book.end(request.grant)
    answer = bridge.request(BrowserCommand(actor=ACTOR, kind="person", action=action, arguments=arguments))
    if isinstance(request, ConsentRequest):
        token = answer.get("grant")
        if answer.get("allowed") is not True:
            return {"allowed": False}
        if not isinstance(token, str) or not _GRANT_TOKEN.fullmatch(token):
            msg = "The desktop app's answer to the cookie dialog is not a grant."
            raise HeinzelError(msg)
        sites = frozenset(item.site for item in request.sites)
        book.keep(_Grant(token, request.purpose, sites, time.monotonic() + GRANT_SECONDS))
        return {"allowed": True, "grant": token}
    return answer


def current_system() -> str:
    """This computer's system, as `sys.platform` names it."""
    return sys.platform


class CookieImport:
    """The dry run, the import, the list and the per-site undo."""

    def __init__(  # noqa: PLR0913 - every seam a test fakes; the module builds it with the real ones
        self,
        kernel: Kernel,
        *,
        chrome: Path | None = None,
        system: str | None = None,
        password: PasswordSource | None = None,
        cipher: Callable[[], "_crypto.Cipher"] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Read Chrome from `chrome` (the person's own Chrome folder by default), with the macOS Keychain and cipher.

        The Keychain and the cipher are loaded only when hz itself decrypts (the flag `app_cookie_import` off).
        """
        self._kernel = kernel
        self._chrome = chrome if chrome is not None else Path.home() / CHROME_MAC
        self._system = system or current_system()
        self._password = password
        self._cipher = cipher
        self._clock = clock
        self._lock = threading.Lock()

    # --- reading Chrome ---

    def _refusal(self) -> str | None:
        if self._system == "darwin":
            return None
        return UNSUPPORTED.get(self._system, OTHER)

    def _supported(self) -> None:
        reason = self._refusal()
        if reason is not None:
            raise HeinzelError(reason)

    def profiles(self) -> ChromeProfiles:
        """Chrome's profiles here, or why this computer cannot import."""
        require_person(self._kernel)
        reason = self._refusal()
        if reason is not None:
            return ChromeProfiles(supported=False, reason=reason)
        try:
            found = _chrome.profiles(self._chrome)
        except HeinzelError as exc:
            return ChromeProfiles(supported=False, reason=str(exc))
        desktop = self._desktop_connected()
        if desktop and app_decrypts() and not self._app_takes():
            # The Electron desktop holds the bridge: it cannot import, so the web app offers no import there.
            return ChromeProfiles(supported=False, reason=ONLY_MAC_APP)
        return ChromeProfiles(
            supported=True,
            profiles=[ChromeProfileInfo(id=item.id, name=item.name) for item in found],
            desktop=desktop,
        )

    def _usable(self, cookie: _chrome.ChromeCookie) -> bool:
        return not cookie.partitioned and (cookie.expires is None or cookie.expires > self._clock())

    def preview(self, profile: str) -> CookieSites:
        """The dry run: the profile's sites with their cookie counts, read from hosts alone; no Keychain."""
        require_person(self._kernel)
        self._supported()
        _version, cookies = _chrome.read(_chrome.profile_folder(self._chrome, profile))
        counts: dict[str, int] = {}
        skipped = 0
        for cookie in cookies:
            site = site_of(cookie.host)
            if site is None or not self._usable(cookie):
                skipped += 1
                continue
            counts[site] = counts.get(site, 0) + 1
        imported = set(self._read_ledger())
        return CookieSites(
            profile=profile,
            sites=[
                CookieSite(site=site, cookies=count, category=category_of(site), imported=site in imported)
                for site, count in sorted(counts.items())
            ],
            skipped=skipped,
        )

    # --- the import ---

    def import_sites(self, profile: str, sites: Iterable[str], confirm: Confirm | None = None) -> CookieImportResult:
        """Import the chosen sites' cookies into the built-in browser.

        `confirm` asks the person at a terminal first, as a courtesy; the web app's own dialog is that question
        there. Neither decides: the desktop app's native dialog does, before the Keychain is asked.

        Raises:
            HeinzelError: If a site is not in the profile, the person said no, macOS refused, or the desktop is gone.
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
        folder = _chrome.profile_folder(self._chrome, profile)
        _version, listed = _chrome.read(folder, sites=frozenset(chosen))
        missing = sorted(set(chosen) - {site_of(cookie.host) for cookie in listed if self._usable(cookie)})
        if missing:
            msg = f"This Chrome profile has no cookies to import for {', '.join(missing)}."
            raise HeinzelError(msg)
        if authentication == "cli" and (confirm is None or not confirm(chosen)):
            msg = "Nothing was imported."
            raise HeinzelError(msg)
        self._desktop_ready(importing=True)
        counts: dict[str, int] = {}
        for cookie in listed:
            site = site_of(cookie.host)
            if site is not None and self._usable(cookie):
                counts[site] = counts.get(site, 0) + 1
        # One dialog shows every site it grants, so a longer choice is asked in parts, each its own grant.
        parts: list[CookieImportResult] = []
        version = 0
        for part in _parts(chosen):
            grant = self._consent(
                "import", profile, {site: counts.get(site, 0) for site in part}, done=sum(len(x.sites) for x in parts)
            )
            try:
                if app_decrypts():  # the signed Mac app decrypts; only names come back
                    parts.append(self._by_app(profile, part, grant))
                    continue
                version, cookies, unreadable = self._decrypt(folder, frozenset(part))
                parts.append(self._deliver(profile, part, cookies, unreadable, grant))
            finally:
                self._end(grant)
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
            version=version,
        )
        return result

    def _by_app(self, profile: str, part: list[str], grant: str) -> CookieImportResult:
        """Let the signed Mac app import one part and keep the names it answers.

        Raises:
            AnswerRefusedError: If its answer is not counts and names of these sites alone. No count of it is
                believed, but what it names in these sites may be in the browser now, so that undo is kept.
        """
        try:
            result, entries = app_import(self._send, profile, part, grant)
        except AnswerRefusedError as refused:
            self._remember_app(profile, refused.named)
            raise
        self._remember_app(profile, entries)
        return result

    def _decrypt(
        self, folder: Path, chosen: frozenset[str]
    ) -> tuple[int, list[tuple[str, _chrome.ChromeCookie, dict[str, JsonValue]]], dict[str, int]]:
        """Ask macOS for the password, decrypt the chosen sites' cookies, and wipe the key and the password.

        Raises:
            HeinzelError: If the Keychain or CommonCrypto cannot be used; the person's no is a `KeychainRefusedError`.
        """
        if app_decrypts():
            raise HeinzelError(NO_KEY)
        from heinzel.modules.ui.browser.cookie import _crypto, _keychain  # noqa: PLC0415 - never with the flag on

        try:
            cipher = (self._cipher or _crypto.common_crypto)()
            password = (self._password or _keychain.chrome_password)()
        except OSError:
            msg = "This Mac's Keychain or CommonCrypto could not be used, so nothing was imported."
            raise HeinzelError(msg) from None
        key = bytearray()
        try:
            key = _crypto.derive_key(password)
            _crypto.wipe(password)
            version, cookies = _chrome.read(folder, sites=chosen, values=True)
            ready: list[tuple[str, _chrome.ChromeCookie, dict[str, JsonValue]]] = []
            unreadable: dict[str, int] = {}
            for cookie in cookies:
                site = site_of(cookie.host) or ""
                if not self._usable(cookie):
                    unreadable[site] = unreadable.get(site, 0) + 1
                    continue
                try:
                    value = (
                        _crypto.decrypt_value(cipher, key, cookie.encrypted, cookie.host, version)
                        if cookie.encrypted
                        else cookie.value
                    )
                    wire = wire_cookie(cookie, value)
                    WireCookie.model_validate(wire)
                except (_crypto.UnreadableValueError, ValidationError):
                    unreadable[site] = unreadable.get(site, 0) + 1
                    continue
                ready.append((site, cookie, wire))
            return version, ready, unreadable
        finally:
            _crypto.wipe(password, key)

    def _deliver(
        self,
        profile: str,
        chosen: list[str],
        cookies: list[tuple[str, _chrome.ChromeCookie, dict[str, JsonValue]]],
        unreadable: dict[str, int],
        grant: str,
    ) -> CookieImportResult:
        """Hand the cookies over batch by batch; each batch the desktop took is in the ledger before the next goes.

        A hand-over that fails half way so still leaves an undo for every cookie that came in.
        """
        counts = dict.fromkeys(chosen, 0)
        skipped = dict(unreadable)
        start = 0
        try:
            for batch in _batches([wire for _site, _cookie, wire in cookies]):
                part = cookies[start : start + len(batch)]
                start += len(batch)
                answer = self._send("cookies_set", {"grant": grant, "cookies": list[JsonValue](batch)})
                batch.clear()
                failed = answer.get("failed")
                refused: set[int] = (
                    {index for index in failed if isinstance(index, int)} if isinstance(failed, list) else set()
                )
                entries: dict[str, list[_LedgerCookie]] = {}
                for index, (site, cookie, wire) in enumerate(part):
                    wire["value"] = ""
                    if index in refused:
                        skipped[site] = skipped.get(site, 0) + 1
                        continue
                    counts[site] = counts.get(site, 0) + 1
                    entries.setdefault(site, []).append(
                        _LedgerCookie(url=str(wire["url"]), name=cookie.name, domain=cookie.host, path=cookie.path)
                    )
                self._remember(profile, entries)
        finally:
            for _site, _cookie, wire in cookies:
                wire["value"] = ""
            cookies.clear()
        sites = [SiteImport(site=site, imported=counts.get(site, 0), skipped=skipped.get(site, 0)) for site in chosen]
        return CookieImportResult(
            profile=profile,
            sites=sites,
            imported=sum(item.imported for item in sites),
            skipped=sum(item.skipped for item in sites),
        )

    # --- the list and the undo ---

    def imported(self) -> ImportedSites:
        """The sites imported so far."""
        require_person(self._kernel)
        return ImportedSites(
            sites=[
                ImportedSite(site=site, cookies=len(entry.cookies), profile=entry.profile, at=entry.at)
                for site, entry in sorted(self._read_ledger().items())
            ]
        )

    def remove(self, sites: Iterable[str], *, everything: bool = False) -> CookieRemoval:
        """Take the imported cookies of these sites (or of all) out of the built-in browser again.

        Raises:
            HeinzelError: If a site was not imported, or the desktop is gone.
        """
        authentication = require_person(self._kernel)
        ledger = self._read_ledger()
        chosen = sorted(ledger) if everything else sorted({str(site).strip().lower() for site in sites})
        if not chosen:
            msg = "Name a site to remove, or remove all." if not everything else "No imported cookies to remove."
            raise HeinzelError(msg)
        unknown = [site for site in chosen if site not in ledger]
        if unknown:
            msg = f"No cookies were imported for {', '.join(unknown)}."
            raise HeinzelError(msg)
        self._desktop_ready()
        removed = 0
        done: list[str] = []
        for part in _parts(chosen):
            removals: list[dict[str, JsonValue]] = [
                {"url": item.url, "name": item.name} for site in part for item in ledger[site].cookies
            ]
            grant = self._consent("remove", None, {site: len(ledger[site].cookies) for site in part}, done=len(done))
            try:
                for batch in _batches(removals):
                    self._send("cookies_remove", {"grant": grant, "cookies": list[JsonValue](batch)})
            finally:
                self._end(grant)
            with self._lock:
                current = self._read_ledger()
                for site in part:
                    current.pop(site, None)
                self._write_ledger(current)
            removed += len(removals)
            done += part
        log_event(audit, "browser.cookie.remove", by=authentication, sites=len(chosen), cookies=removed)
        return CookieRemoval(sites=chosen, cookies=removed)

    # --- the desktop ---

    def _desktop_connected(self) -> bool:
        """Whether a desktop app is connected, here or to another process of this person, to take the cookies."""
        if self._kernel.resolve(BrowserBridge).available:
            return True
        return relay(self._kernel.settings.state_dir, "cookies", "", "cookies_probe", {}) is not None

    def _app_takes(self) -> bool:
        """Whether the connected desktop is the signed Mac app, which imports by itself: its probe says so.

        A program that only claims it learns site names and gets a consent request, as any holder of the bridge does.
        """
        try:
            return self._send("cookies_probe", {}).get("imports") is True
        except HeinzelError:
            return False

    def _desktop_ready(self, *, importing: bool = False) -> None:
        """Refuse before any dialog or Keychain question when no desktop app could take the cookies.

        Raises:
            BrowserError: If no desktop app is connected, here or to another process of this person.
            HeinzelError: For an import with the flag `app_cookie_import` when the desktop is not the Mac app.
        """
        if not self._desktop_connected():
            raise BrowserError(NEEDS_DESKTOP, code="unavailable")
        if importing and app_decrypts() and not self._app_takes():
            raise HeinzelError(ONLY_MAC_APP)

    def _consent(
        self, purpose: Literal["import", "remove"], profile: str | None, sites: dict[str, int], *, done: int = 0
    ) -> str:
        """Ask the person in the desktop app's own dialog; the grant it answers binds the hand-over to `sites`.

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
        answer = self._send("cookies_consent", request)
        grant = answer.get("grant")
        if answer.get("allowed") is not True or not isinstance(grant, str):
            verb = "imported" if purpose == "import" else "removed"
            msg = (
                f"The first {done} sites were {verb}; the rest was not: you did not allow it in the desktop app."
                if done
                else f"Nothing was {verb}: you did not allow it in the desktop app."
            )
            raise HeinzelError(msg)
        return grant

    def _end(self, grant: str) -> None:
        """End the grant at the desktop; one it could not hear ends there after five minutes anyway."""
        try:
            self._send("cookies_end", {"grant": grant})
        except HeinzelError as exc:
            log_event(audit, "browser.cookie.grant_not_ended", level=logging.WARNING, error=str(exc))

    def _send(self, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Hand one request to the desktop, here or through the process that holds its bridge.

        Raises:
            BrowserError: If no desktop app is connected.
            HeinzelError: If the desktop or the relay refused the batch.
        """
        bridge = self._kernel.resolve(BrowserBridge)
        if bridge.available:
            return forward(self._kernel, action, arguments)
        answer = relay(self._kernel.settings.state_dir, "cookies", "", action, arguments)
        if answer is None:
            raise BrowserError(NEEDS_DESKTOP, code="unavailable")
        result = answer.get("result")
        if not isinstance(result, dict):
            error = answer.get("error")
            raise HeinzelError(error if isinstance(error, str) else "The desktop app did not take the cookies.")
        return result

    # --- the ledger: names and places, never values ---

    def _ledger_path(self) -> Path:
        return self._kernel.settings.state_dir / "ui" / LEDGER

    def _read_ledger(self) -> dict[str, _LedgerSite]:
        path = self._ledger_path()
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

    def _write_ledger(self, sites: dict[str, _LedgerSite]) -> None:
        path = self._ledger_path()
        private_directory(path.parent)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w") as handle:
                json.dump({"version": 1, "sites": _LEDGER.dump_python(sites, mode="json")}, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _remember_app(self, profile: str, entries: dict[str, list[LedgerEntry]]) -> None:
        self._remember(
            profile, {site: [_LedgerCookie(**item.model_dump()) for item in items] for site, items in entries.items()}
        )

    def _remember(self, profile: str, entries: dict[str, list[_LedgerCookie]]) -> None:
        at = datetime.fromtimestamp(self._clock(), UTC)
        with self._lock:
            current = self._read_ledger()
            for site, items in entries.items():
                if not items:
                    continue
                before = current[site].cookies if site in current else []
                merged = {(item.url, item.name): item for item in [*before, *items]}
                current[site] = _LedgerSite(profile=profile, at=at, cookies=list(merged.values()))
            self._write_ledger(current)
