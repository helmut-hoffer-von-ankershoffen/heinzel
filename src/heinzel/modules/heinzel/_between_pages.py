"""What the notes know of the Heinzels, for those who list them (ADR 0219).

Take them from `_between`: an hz up to 0.9.99rc93, still in memory after an update, holds its own ones there.
"""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Page:
    """What the page of a Heinzel says about it, wherever it lives."""

    workspace: str
    session: str
    path: str
    """The file, from the folder of its workspace on."""
    mood: str = ""
    because: str = ""
    tags: tuple[str, ...] = ()
    marked: bool = False
    """Whether somebody else's words or private data may stand in it: then only its file is told."""


class Crew:
    """What the notes know of the Heinzels; without notes it is nothing."""

    def pages(self) -> Iterable[Page]:
        """Every page, those that came from other workspaces too."""
        return ()

    def follows(self, heinzel: str) -> Iterable[str]:
        """The tags a Heinzel of this workspace wants to hear of."""
        del heinzel
        return ()

    def all_follow(self, heinzels: Iterable[str]) -> dict[str, list[str]]:
        """The same of many, for each of them."""
        return {each: list(self.follows(each)) for each in heinzels}
