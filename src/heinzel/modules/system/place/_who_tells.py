"""Which device tells where the person is: their own one, never one that only stands somewhere (ADR 0264).

The iPhone leads while it reports, for it is in the pocket. Without it, or once it is silent, the Mac or iPad counts
that the person used last. A MacBook keeps its last word when it is closed; a Mac that stays where it is counts only
while somebody sits at it. So a Mac mini at home never says that its person came home.

No effects, and no file. A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

IPHONE: Final = "iphone-app"
IPAD: Final = "ipad-app"
MAC: Final = "mac-app"
APPS: Final = frozenset({IPHONE, IPAD, MAC})
"""The apps that can tell a crossing; a browser can't."""
SILENT: Final = timedelta(hours=12)
"""An iPhone that may tell with its app closed has nothing to say all night; after this it is asked."""
NOTHING_MORE: Final = timedelta(hours=24)
"""After this nobody knows any more whether the last word still holds."""
_WHILE_OPEN: Final = timedelta(minutes=30)
"""How long the word of an iPhone or iPad counts that tells only while its app is open."""
_SITS_THERE: Final = timedelta(minutes=15)
"""How long after a touch somebody still sits at a Mac: its app looks every five minutes."""


@dataclass(frozen=True, slots=True)
class Candidate:
    """One device with the app, as far as the choice needs it."""

    key: str
    screen: str
    may: str
    """What its system allows: `always`, `open` (while the app is open), or something that says why nothing comes."""
    heard: datetime
    touched: datetime | None = None
    """A Mac: when somebody last touched it while it was unlocked."""
    portable: bool = False

    @property
    def used(self) -> datetime:
        """When the person last had it in their hands, as far as hz can tell."""
        return (self.touched or datetime.min.replace(tzinfo=self.heard.tzinfo)) if self.screen == MAC else self.heard


def _within(moment: datetime | None, now: datetime, much: timedelta) -> bool:
    return moment is not None and now - moment <= much


def _tells(each: Candidate, now: datetime) -> bool:
    if each.may not in {"always", "open"}:
        return False
    if each.screen == MAC:
        return _within(each.touched, now, NOTHING_MORE if each.portable else _SITS_THERE)
    return _within(each.heard, now, SILENT if each.may == "always" else _WHILE_OPEN)


def leading(devices: Iterable[Candidate], now: datetime, before: str = "") -> str:
    """The key of the device whose word counts now; empty when none does. `before`: the one that led until now."""
    known = [each for each in devices if each.screen in APPS]
    fresh = [each for each in known if _tells(each, now)]
    phones = [each for each in fresh if each.screen == IPHONE]
    if any(each.key == before for each in phones):  # two iPhones don't take turns
        return before
    if best := max(phones or fresh, key=lambda each: each.used, default=None):
        return best.key
    late = [e for e in known if e.screen != MAC and e.may == "always" and _within(e.heard, now, NOTHING_MORE)]
    return max(late, key=lambda each: each.used).key if late else ""


__all__ = ["APPS", "IPAD", "IPHONE", "MAC", "NOTHING_MORE", "SILENT", "Candidate", "leading"]
