"""Chrome's cookies into the built-in browser, for the person only, one chosen site at a time (ADR 0172).

Who may: the person at the terminal (`hz ui browser cookies ...` on a terminal) or signed in to the web app
(Settings > Browser). A Heinzel's turn, an MCP client, a token, a paired device, the daemon and a plugin's
operation are refused here, whatever head they came through; the operations are also on no MCP head, so no agent
ever sees them as tools.

What happens: a dry run lists the profile's sites from hosts alone. An import asks macOS for Chrome's Safe Storage
password (macOS shows its own prompt), derives the key, decrypts only the chosen sites' cookies, drops the key and
the password, and hands the cookies with their own attributes to the desktop app, which writes them into the built-in
browser's website partition and nowhere else. The values exist in this process between decryption and that hand-over
and are never logged, returned, stored or sent anywhere else. The ledger (`ui/browser-cookies.json`, mode 0600) keeps
site, name, domain and path of each imported cookie, never a value, so each site can be taken out again.

A process without the desktop's bridge (the terminal) passes the cookies to the one that has it over the owner-only
relay socket (ADR 0162, ADR 0117); that process only forwards them to the desktop.
"""

import json
import os
import secrets
import stat
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Final, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError

from heinzel.kernel import CurrentUser, HeinzelError, Kernel
from heinzel.kernel._browser import NEEDS_DESKTOP, BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._browser_relay import relay
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel._private_control import private_directory
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.ui.browser.cookies import _chrome, _crypto, _keychain
from heinzel.modules.ui.browser.cookies._models import (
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
from heinzel.modules.ui.browser.cookies._sites import category_of, site_of

audit = get_logger("browser.cookies")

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
VALUE_LIMIT: Final = 4096
_ACTIONS: Final = frozenset({"cookies_set", "cookies_remove"})

PasswordSource = Callable[[], bytearray]
Confirm = Callable[[list[str]], bool]


class _WireCookie(BaseModel):
    """A cookie as the desktop's `cookies.set` takes it."""

    model_config = ConfigDict(extra="forbid", strict=True)

    url: Annotated[str, Field(pattern=r"^https?://[a-z0-9.-]{1,253}/", max_length=2048)]
    name: Annotated[str, Field(max_length=VALUE_LIMIT)]
    value: Annotated[str, Field(max_length=VALUE_LIMIT)]
    path: Annotated[str, Field(pattern=r"^/", max_length=1024)]
    domain: Annotated[str, Field(pattern=r"^\.[a-z0-9.-]{1,253}$")] | None = None
    secure: bool
    httpOnly: bool  # noqa: N815 - Electron's name
    sameSite: Literal["unspecified", "no_restriction", "lax", "strict"]  # noqa: N815
    expirationDate: float | None = None  # noqa: N815


class _WireRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    url: Annotated[str, Field(pattern=r"^https?://[a-z0-9.-]{1,253}/", max_length=2048)]
    name: Annotated[str, Field(max_length=VALUE_LIMIT)]


class _SetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    cookies: Annotated[list[_WireCookie], Field(min_length=1, max_length=500)]


class _RemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    cookies: Annotated[list[_WireRemoval], Field(min_length=1, max_length=500)]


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
    """A call that is not the person's own: an agent, a token, a device, the daemon or a plugin."""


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
            "Only you can import or remove browser cookies: in Settings > Browser or on your own terminal. "
            "Agents, Heinzels, tokens, paired devices and plugins cannot."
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


def forward(kernel: Kernel, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """The relay's end: pass one checked hand-over from the terminal to the desktop, nothing else.

    Raises:
        HeinzelError: If the request is not a cookie hand-over of the right shape.
        BrowserError: If no desktop is connected, or it refuses.
    """
    if action == "cookies_probe" and not arguments:
        return {}
    try:
        if action == "cookies_set":
            _SetRequest.model_validate(arguments)
        elif action == "cookies_remove":
            _RemoveRequest.model_validate(arguments)
        else:
            msg = "This is not a cookie hand-over."
            raise HeinzelError(msg)
    except ValidationError:
        msg = "This cookie hand-over has the wrong shape."
        raise HeinzelError(msg) from None
    return kernel.resolve(BrowserBridge).request(
        BrowserCommand(actor=ACTOR, kind="person", action=action, arguments=arguments)
    )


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
        cipher: Callable[[], _crypto.Cipher] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Read Chrome from `chrome` (the person's own Chrome folder by default), with the macOS Keychain and cipher."""
        self._kernel = kernel
        self._chrome = chrome if chrome is not None else Path.home() / CHROME_MAC
        self._system = system or current_system()
        self._password = password or _keychain.chrome_password
        self._cipher = cipher or _crypto.common_crypto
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
        return ChromeProfiles(
            supported=True, profiles=[ChromeProfileInfo(id=item.id, name=item.name) for item in found]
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

        `confirm` asks the person at a terminal; the web app's own dialog is that question there.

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
        self._desktop_ready()
        version, cookies, unreadable = self._decrypt(folder, frozenset(chosen))
        result = self._deliver(profile, chosen, cookies, unreadable)
        log_event(
            audit,
            "browser.cookies.import",
            by=authentication,
            profile=profile,
            sites=len(chosen),
            imported=result.imported,
            skipped=result.skipped,
            version=version,
        )
        return result

    def _decrypt(
        self, folder: Path, chosen: frozenset[str]
    ) -> tuple[int, list[tuple[str, _chrome.ChromeCookie, dict[str, JsonValue]]], dict[str, int]]:
        """Ask macOS for the password, decrypt the chosen sites' cookies, and wipe the key and the password.

        Raises:
            HeinzelError: If the Keychain or CommonCrypto cannot be used; the person's no is a `KeychainRefusedError`.
        """
        try:
            cipher = self._cipher()
            password = self._password()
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
                    _WireCookie.model_validate(wire)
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
    ) -> CookieImportResult:
        wires = [wire for _site, _cookie, wire in cookies]
        accepted: list[bool] = []
        try:
            for batch in _batches(wires):
                answer = self._send("cookies_set", {"cookies": list[JsonValue](batch)})
                failed = answer.get("failed")
                refused: set[int] = (
                    {index for index in failed if isinstance(index, int)} if isinstance(failed, list) else set()
                )
                accepted.extend(index not in refused for index in range(len(batch)))
        finally:
            wires.clear()
        counts = dict.fromkeys(chosen, 0)
        skipped = dict(unreadable)
        entries: dict[str, list[_LedgerCookie]] = {site: [] for site in chosen}
        for (site, cookie, wire), ok in zip(cookies, accepted, strict=False):
            if ok:
                counts[site] = counts.get(site, 0) + 1
                entries.setdefault(site, []).append(
                    _LedgerCookie(url=str(wire["url"]), name=cookie.name, domain=cookie.host, path=cookie.path)
                )
            else:
                skipped[site] = skipped.get(site, 0) + 1
            wire["value"] = ""
        cookies.clear()
        self._remember(profile, entries)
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
        removals: list[dict[str, JsonValue]] = [
            {"url": item.url, "name": item.name} for site in chosen for item in ledger[site].cookies
        ]
        for batch in _batches(removals):
            self._send("cookies_remove", {"cookies": list[JsonValue](batch)})
        with self._lock:
            current = self._read_ledger()
            for site in chosen:
                current.pop(site, None)
            self._write_ledger(current)
        log_event(audit, "browser.cookies.remove", by=authentication, sites=len(chosen), cookies=len(removals))
        return CookieRemoval(sites=chosen, cookies=len(removals))

    # --- the desktop ---

    def _desktop_ready(self) -> None:
        """Refuse before the Keychain is asked when no desktop app could take the cookies.

        Raises:
            BrowserError: If no desktop app is connected, here or to another process of this person.
        """
        if self._kernel.resolve(BrowserBridge).available:
            return
        answer = relay(self._kernel.settings.state_dir, "cookies", "", "cookies_probe", {})
        if answer is None:
            raise BrowserError(NEEDS_DESKTOP, code="unavailable")

    def _send(self, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Hand one batch to the desktop, here or through the process that holds its bridge.

        Raises:
            BrowserError: If no desktop app is connected.
            HeinzelError: If the desktop or the relay refused the batch.
        """
        bridge = self._kernel.resolve(BrowserBridge)
        if bridge.available:
            return bridge.request(BrowserCommand(actor=ACTOR, kind="person", action=action, arguments=arguments))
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
