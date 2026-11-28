"""The seam between hz and the desktop app's built-in browser, for agents that drive their own tabs (ADR 0162).

Historical import path of `heinzel.services.core._browser`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _browser

BROWSER_MODULE = _browser.BROWSER_MODULE
NEEDS_DESKTOP = _browser.NEEDS_DESKTOP
WEBSITE_NOTICE = _browser.WEBSITE_NOTICE
QUOTED_NOTICE = _browser.QUOTED_NOTICE
CallerKind = _browser.CallerKind
BrowserError = _browser.BrowserError
BrowserCommitError = _browser.BrowserCommitError
BrowserCaller = _browser.BrowserCaller
browser_caller = _browser.browser_caller
current_browser_caller = _browser.current_browser_caller
BrowserCommand = _browser.BrowserCommand
BrowserLink = _browser.BrowserLink
BrowserBridge = _browser.BrowserBridge
PageImage = _browser.PageImage

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _browser
