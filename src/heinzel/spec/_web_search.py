"""Web search provider contracts (ADR 0226): words go out, and what the web has for them comes back.

A service such as Brave Search is an adapter in a plugin. hz decides whether a search may go out, counts it, and takes
what it returned for the one answer it was made for: no result is written down anywhere, for the services forbid it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import Final, Literal, Protocol

from pydantic import Field

from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel

SearchFault = Literal["no-key", "key-refused", "not-in-plan", "refused", "used-up", "too-often", "no-answer"]
"""Why a service did not search. hz has one plain sentence for each, and says none of the service's own words.

`key-refused` is a key that is none, `not-in-plan` a good key whose plan lacks this search, `refused` any other no
of the service. An hz that does not know a code says that the service does not answer.
"""
BILLED: Final[frozenset[SearchFault]] = frozenset({"no-answer"})
"""After which the search may be on the bill all the same."""


class WebSearchError(HeinzelError):
    """The service did not search. Its message is for a log and holds neither the words nor the key."""

    def __init__(self, fault: SearchFault) -> None:
        """Say why by `fault` alone; whatever else the service said stays out."""
        super().__init__(f"The search was not made: {fault}")
        self.fault: SearchFault = fault


class SearchService(BaseModel):
    """What a search service says of itself, without asking anybody."""

    name: str = Field(min_length=1, max_length=60, description="What people call it, e.g. `Brave Search`.")
    key: Literal["kept", "missing", "not-needed"] = Field(
        description="Whether the key it needs is in the keychain; without it hz does not ask the service."
    )
    key_page: str = Field(
        default="", max_length=200, description="The page where a person gets a key, https; empty when it needs none."
    )
    usd_each: float = Field(default=0.0, ge=0, le=1, description="What one search costs, in US dollars.")
    left: int | None = Field(
        default=None,
        ge=0,
        description="How many searches the service itself said are left this month, when it last answered.",
    )


class WebResult(BaseModel):
    """One result. Every word of it is a stranger's: pass it through `clean_text`."""

    title: str = Field(description="The title of the page.")
    address: str = Field(description="The address of the page, http or https.")
    text: str = Field(default="", description="A sentence or two about it, as a result list shows them.")
    passages: list[str] = Field(
        default_factory=list[str], description="Passages of the page itself, when the service brings them."
    )
    age: str = Field(default="", description="When the page was made or last changed, in the service's words.")


class WebSearch(Protocol):
    """A service that searches the web, such as Brave Search (capability `web-search`).

    An adapter whose service needs a key also has `keep_key(key: str)` and `forget_key()`: hz calls them when the
    person types a key in Settings or takes it away. Only the keychain keeps it.
    """

    def service(self) -> SearchService:
        """Who it is and whether it has its key, without a request. Mode: read."""
        ...

    def search(self, words: str, count: int, country: str, language: str, since: str) -> list[WebResult]:
        """What the web has for exactly these words, the best first; empty when it has nothing. Mode: read.

        `count` is how many at most. `country` is two letters (ISO 3166), `language` two letters (ISO 639), `since` the
        oldest day a page may be from, as 2026-12-31; each may be empty. hz calls it from several threads at once. It
        raises `WebSearchError` when nobody searched: an empty list says that there is nothing.
        """
        ...


@dataclass(frozen=True, slots=True)
class WebSearchSource:
    """The bound service with where it comes from: only hz's own trusted code holds it, never a requester."""

    name: str
    """The adapter's name, e.g. `brave-search`."""
    distribution: str
    """The plugin's distribution, e.g. `heinzel-brave`."""
    version: str
    adapter: WebSearch


__all__ = ["BILLED", "SearchFault", "SearchService", "WebResult", "WebSearch", "WebSearchError", "WebSearchSource"]
