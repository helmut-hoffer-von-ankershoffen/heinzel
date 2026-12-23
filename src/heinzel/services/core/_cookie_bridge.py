"""The signed Mac app's link for the person's Chrome cookie import, apart from the desktop app's tabs (ADR 0189).

A file of its own: a published hz that has replaced its files still holds its old `_browser` module in memory.
"""

from typing import Final

from heinzel.services.core._browser import BrowserBridge

APP_COOKIES: Final = "cookies-app"
COOKIES: Final = "cookies"
"""The relay's two kinds of cookie request (`_browser_relay`): for the Mac app, and for the desktop app."""


class CookieBridge(BrowserBridge):
    """Where the Mac app takes the person's cookie import, and nothing else.

    It is not the `BrowserBridge` agents open tabs with, so neither app takes the other's place.
    """


__all__ = ["APP_COOKIES", "COOKIES", "CookieBridge"]
