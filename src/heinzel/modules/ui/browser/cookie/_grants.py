"""The grant of the app's own dialog and the checked shapes of a cookie hand-over (ADR 0173).

The cookie service's `forward` uses these: a consent goes to the app's dialog and its grant is kept in the book
of this process's bridge; an import or a removal passes only with the live grant of its purpose and only for the
granted sites. The grant to show lists is never in the book: only the app and the caller it was given to know it.
"""

__lazy_modules__ = [
    "heinzel.modules.ui.browser.cookie._app_list",
    "heinzel.modules.ui.browser.cookie._sites",
]

import re
import secrets
import threading
import time
import weakref
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import BaseModel, JsonValue, ValidationError

from heinzel.kernel import HeinzelError
from heinzel.kernel._browser import BrowserBridge
from heinzel.modules.ui.browser.cookie._app_list import ProfilesRequest, ShowRequest, SitesRequest
from heinzel.modules.ui.browser.cookie._sites import category_of, host_in_site, site_of
from heinzel.modules.ui.browser.cookie._wire import (
    DIALOG_SITES,
    GRANT,
    ConsentRequest,
    EndRequest,
    ImportRequest,
    RemoveRequest,
)

ACTOR: Final = "cookie-import"
GRANT_SECONDS: Final = 300.0
"""How long a grant from the dialog lives if its hand-over never ends it."""
GRANT_TOKEN: Final = re.compile(GRANT)
NO_HAND_OVER: Final = "This is not a cookie hand-over."
"""What a process says to a command it does not know, so also an hz from before the command (`CookieImport._list`)."""
WRONG_SHAPE: Final = "This cookie hand-over has the wrong shape."
"""What an hz from before the question about lists says to it."""
NO_GRANT: Final = "This cookie hand-over carries no grant from the app's own dialog for these sites, so it is refused."


class NotGrantedError(HeinzelError):
    """A cookie hand-over the person did not allow in the app's dialog, or for other sites."""


@dataclass(frozen=True, slots=True)
class Grant:
    token: str
    purpose: Literal["import", "remove"]
    sites: frozenset[str]
    until: float


class GrantBook:
    """The one live grant the app's dialog gave through this process's bridge."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._grant: Grant | None = None

    def keep(self, grant: Grant) -> None:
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


_BOOKS: Final[weakref.WeakKeyDictionary[BrowserBridge, GrantBook]] = weakref.WeakKeyDictionary()
_BOOKS_LOCK: Final = threading.Lock()


def book_of(bridge: BrowserBridge) -> GrantBook:
    with _BOOKS_LOCK:
        return _BOOKS.setdefault(bridge, GrantBook())


def url_host(url: str) -> str:
    return url.split("://", 1)[1].split("/", 1)[0]


def hosts(request: RemoveRequest | ImportRequest) -> list[str]:
    if isinstance(request, ImportRequest):
        return list(request.sites)
    return [url_host(cookie.url) for cookie in request.cookies]


def parse(action: str, arguments: dict[str, JsonValue]) -> BaseModel | None:
    """The checked request of one hand-over; None for the probe.

    Raises:
        HeinzelError: If it is no cookie hand-over, or not of its shape.
    """
    if action == "cookies_probe" and not arguments:
        return None
    models: dict[str, type[BaseModel]] = {
        "cookies_consent": ShowRequest if arguments.get("purpose") == "list" else ConsentRequest,
        "cookies_profiles": ProfilesRequest,
        "cookies_sites": SitesRequest,
        "cookies_import": ImportRequest,
        "cookies_remove": RemoveRequest,
        "cookies_end": EndRequest,
        "cookies_ack": EndRequest,  # the same shape: the grant of the import whose undo record is written
    }
    model = models.get(action)
    if model is None:
        raise HeinzelError(NO_HAND_OVER)
    try:
        return model.model_validate(arguments)
    except ValidationError:
        raise HeinzelError(WRONG_SHAPE) from None


def shown(request: ConsentRequest) -> dict[str, JsonValue]:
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
        msg = "A site in this question is no registrable domain, so the app is not asked."
        raise HeinzelError(msg)
    sites: list[JsonValue] = [
        {"site": item.site, "cookies": item.cookies, "kind": category_of(item.site)}
        for item in sorted(request.sites, key=lambda item: (category_of(item.site) is None, item.site))
    ]
    shown: dict[str, JsonValue] = {"purpose": request.purpose, "sites": sites, "seconds": request.seconds}
    if request.profile is not None:
        shown["profile"] = request.profile
    return shown
