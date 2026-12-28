"""With what a person writes: the app or browser that sent a request, as it says of itself (ADR 0229).

A claim, never a proof: it shapes an answer, for a phone has no room for a wide table, and decides nothing. A head sets
it for one request; whoever records the message reads it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
from collections.abc import Generator, Mapping
from contextvars import ContextVar
from typing import Final

from heinzel.services.core._recent_clients import parse_client_labels, platform_of

HEADER: Final = "x-heinzel-screen"
"""What the page says of the screen it is on: one of `SCREENS`."""
SCREENS: Final[Mapping[str, str]] = {
    "iphone-app": "the iPhone app",
    "ipad-app": "the iPad app",
    "mac-app": "the Mac app",
    "desktop-app": "the desktop app",
    "phone-browser": "a browser on a phone",
    "browser": "a browser",
}
_APPS: Final[Mapping[str, str]] = {
    "iphone": "iphone-app",
    "ipad": "ipad-app",
    "mac": "mac-app",
    "electron": "desktop-app",
}
_screen: ContextVar[str] = ContextVar("hz_writes_from", default="")


def screen_of(headers: Mapping[str, str]) -> str:
    """The screen a request comes from: what an app says of itself, else what the page says; empty when neither does."""
    labels = parse_client_labels(headers)
    if labels is not None and (app := _APPS.get(platform_of(labels))):
        return app
    said = headers.get(HEADER, "")
    return said if said in SCREENS else ""


@contextlib.contextmanager
def writing_from(screen: str) -> Generator[None]:
    """Scope the screen of one request.

    Yields:
        Nothing; what stood before is restored afterwards.
    """
    token = _screen.set(screen)
    try:
        yield
    finally:
        _screen.reset(token)


def writes_from() -> dict[str, str]:
    """What the record of a message says of the screen it came from; nothing when nobody said."""
    screen = _screen.get()
    return {"screen": screen} if screen else {}
