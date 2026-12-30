"""How much of what was read came from an AI's token cache, over the answers or requests of several AIs.

Some AIs never say what their cache gave. Their zeros are no figures: whoever sums up leaves such an AI out. One that
named a figure once does report them, so its zeros count. A request that was stopped before its AI said a word names no
model, and what it stored is an estimate (`_cut_off`), so it is left out as well.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable
from typing import NamedTuple, Protocol


class Counts(Protocol):
    """What one answer or request read."""

    @property
    def model(self) -> str | None:
        """The model that answered; none when nobody said so."""
        ...

    @property
    def input_tokens(self) -> int:
        """Tokens read anew, without those that went into the cache."""
        ...

    @property
    def cache_read_tokens(self) -> int:
        """Tokens read again from the cache."""
        ...

    @property
    def cache_write_tokens(self) -> int:
        """Tokens read anew and put into the cache."""
        ...


class FromCache(NamedTuple):
    """What the answers of one AI read, or of several."""

    answers: int = 0
    used: int = 0
    """How many of them read something from the cache."""
    cached: int = 0
    new: int = 0
    """All that did not come from the cache, also what was stored in it."""
    stored: int = 0

    def plus(self, one: Counts) -> "FromCache":
        """With one more answer, if its figures are the AI's own."""
        if one.model is None and not one.cache_read_tokens:
            return self
        return FromCache(
            self.answers + 1,
            self.used + (one.cache_read_tokens > 0),
            self.cached + one.cache_read_tokens,
            self.new + one.input_tokens + one.cache_write_tokens,
            self.stored + one.cache_write_tokens,
        )


def told(by_ai: Iterable[FromCache]) -> FromCache:
    """The sum over the AIs that say what their cache gave; without a single answer when none does."""
    saying = [one for one in by_ai if one.cached or one.stored]
    return FromCache(*(sum(column) for column in zip(*saying, strict=True))) if saying else FromCache()
