"""The grant of the desktop app's dialog and the one checked way a cookie hand-over reaches the desktop (ADR 0173).

`forward` is the relay socket's end and the in-process path alike: a consent goes to the desktop's dialog and its
grant is kept here; a set, an import or a removal passes only with the live grant of its purpose and only for the
granted sites. With the flag `app_cookie_import` a hand-over with cookie values is refused outright (ADR 0189).
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._app_import", "heinzel.modules.ui.browser.cookie._sites"]

import re
import secrets
import threading
import time
import weakref
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import BaseModel, JsonValue, ValidationError

from heinzel.kernel import HeinzelError, Kernel
from heinzel.kernel._browser import BrowserBridge, BrowserCommand
from heinzel.modules.ui.browser.cookie._app_import import NO_VALUES, app_decrypts
from heinzel.modules.ui.browser.cookie._sites import category_of, host_in_site, site_of
from heinzel.modules.ui.browser.cookie._wire import (
    DIALOG_SITES,
    GRANT,
    ConsentRequest,
    EndRequest,
    ImportRequest,
    RemoveRequest,
    SetRequest,
)

ACTOR: Final = "cookie-import"
GRANT_SECONDS: Final = 300.0
"""How long a grant from the dialog lives if its hand-over never ends it."""
_GRANT_TOKEN: Final = re.compile(GRANT)
NO_GRANT: Final = (
    "This cookie hand-over carries no grant from the desktop app's own dialog for these sites, so it is refused."
)


class NotGrantedError(HeinzelError):
    """A cookie hand-over the person did not allow in the desktop app's dialog, or for other sites."""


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
