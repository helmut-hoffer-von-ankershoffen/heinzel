"""How a restart of the Mac app that nobody saw begin says so. A file of its own: an older hz in memory can load it."""

from typing import Final

REOPEN_BEHIND: Final = "HEINZEL_APP_REOPEN_BEHIND"
"""Set to 1 for an `hz app install --restart` nobody saw begin: the app then opens again without coming to the front.

A variable and no option: an hz that does not know it opens the app as before instead of refusing the update.
"""
