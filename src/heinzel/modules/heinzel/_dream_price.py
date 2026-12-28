"""What a night may cost, reckoned before a request is made and not after it (ADR 0223).

The first request of a night is its largest, so its price is asked before it goes out, together with what the questions
after it will probably need. Where the AI has no price list only the tokens hold a night, and what its requests turned
out to cost.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from heinzel.services.ai._spent import price_of

if TYPE_CHECKING:
    from heinzel import UsageEntry

WORST: Final = 3
"""So few letters make one token at the worst."""
USUAL: Final = 4
"""And so many mostly: what comes after a question is reckoned with this, for it can still be made smaller."""
MOST_WRITTEN: Final = 4_000
"""No answer of a night needs more tokens than this: twelve sentences and a line for each day take a quarter of it."""


@dataclass(frozen=True, slots=True)
class Need:
    """What a question needs beside what it is given to read."""

    writes: int = 0
    """So many tokens its answer probably has."""
    later: tuple[tuple[int, int], ...] = ()
    """The questions after it: the letters each is given to read, and the tokens each writes."""

    @property
    def later_tokens(self) -> int:
        """What the questions after it will probably use."""
        return sum(letters // USUAL + writes for letters, writes in self.later)


@dataclass(frozen=True, slots=True)
class Price:
    """The price list of the model a night runs on."""

    model: str = ""
    provider: str | None = None
    """Whose list prices hold; None when nobody says."""

    def of(self, tokens: int, writes: int) -> float | None:
        """The most a request costs that reads so many tokens and writes so many; None when nobody says."""
        both = [price_of(self.model, self.provider, tokens, writes, cached=cached) for cached in (False, True)]
        return max((usd for usd in both if usd is not None), default=None)

    def later(self, need: Need) -> float:
        """What the questions after this one will probably cost."""
        return sum(self.of(letters // USUAL, writes) or 0.0 for letters, writes in need.later)

    def paid(self, use: "UsageEntry") -> float | None:
        """What a request has cost, also when its answer came under a name the price list doesn't have."""
        read = use.input_tokens + use.cache_read_tokens + use.cache_write_tokens
        return use.cost_usd if use.cost_usd is not None else self.of(read, use.output_tokens)

    def buys(self, usd: float) -> int | None:
        """How many tokens can be written for so much; None when nobody says."""
        thousand = self.of(0, 1_000)
        return max(int(usd / thousand * 1_000), 0) if thousand else None


def writing(settings: dict[str, Any], most: int) -> dict[str, Any]:
    """The settings of a request with room for `most` tokens of an answer; thinking that needs more is left out."""
    held: dict[str, Any] = {**settings, "max_tokens": max(min(most, int(settings.get("max_tokens", most))), 1)}
    thinking: dict[str, Any] = held.get("anthropic_thinking") or {}
    if 2 * int(thinking.get("budget_tokens", 0)) > held["max_tokens"]:
        del held["anthropic_thinking"]
    return held


__all__ = ["MOST_WRITTEN", "USUAL", "WORST", "Need", "Price", "writing"]
