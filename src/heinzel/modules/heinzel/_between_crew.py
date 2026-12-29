"""What the notes say about the Heinzels of all workspaces: how each is, its tags, and what it follows (ADR 0218, 0219).

A Heinzel has a page about itself among the notes. The page of one that lives elsewhere came as a copy, so it can be
read while that workspace is off. What stands in it is that Heinzel's word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._topics",
]

import sqlite3
from collections.abc import Iterable
from typing import TYPE_CHECKING, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._between import Crew, Page  # an older hz in memory holds them there
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._topics import Topics, followed_by

if TYPE_CHECKING:
    from heinzel import Kernel


class NotesCrew(Crew):
    """The pages of the Heinzels, of this workspace and of the others."""

    def __init__(self, kernel: "Kernel") -> None:
        """Nothing is read before somebody asks."""
        self._kernel = kernel

    @override
    def pages(self) -> list[Page]:
        """Every page; none while the notes can't be read, for the list of the Heinzels is there without them."""
        try:
            return [
                Page(
                    workspace=each.workspace,
                    session=each.session,
                    path=each.file.removeprefix(f"{each.workspace}/"),
                    mood=str(each.facts.get("mood") or ""),
                    because=str(each.facts.get("because") or ""),
                    tags=tuple(each.tags),
                    marked=each.marked,
                )
                for each in Profiles(self._kernel).all()
            ]
        except (HeinzelError, OSError, sqlite3.Error):
            return []

    @override
    def follows(self, heinzel: str) -> list[str]:
        """The tags a Heinzel of this workspace wants to hear of; none while its page can't be read."""
        try:
            return Topics(self._kernel).follows(heinzel)
        except (HeinzelError, OSError, sqlite3.Error):
            return []

    @override
    def all_follow(self, heinzels: Iterable[str]) -> dict[str, list[str]]:
        """The same of many: every page is opened once, instead of looking all notes through for each."""
        wanted = list(heinzels)
        try:
            pages, found = Profiles(self._kernel), dict[str, list[str]]()
            for page in pages.all():
                if page.mine:
                    found.setdefault(page.session, followed_by(page.facts))
        except (HeinzelError, OSError, sqlite3.Error):
            return super().all_follow(wanted)  # one page can't be read: the others still say what theirs do
        return {each: found.get(each, []) for each in wanted}


__all__ = ["NotesCrew"]
