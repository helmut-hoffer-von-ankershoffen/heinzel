"""What a person sees of a Heinzel's searches in the web (ADR 0213, 0226). Records only, no effects.

What a search found is not among them: the services forbid to keep it. Its words stay, who searched, when, and how much
came back; the links an answer rests on stand in the answer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Final, Literal

from pydantic import AwareDatetime, Field

from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel

MOST_SEARCHES: Final = 5
"""How often one turn searches."""
MOST_READ: Final = 5
"""How many of the pages it found hz opens itself after a press."""
MOST_WORDS: Final = 200
"""How long the words of one search are; more is no search, but a letter."""


MOST_ASKED: Final = 2_000
"""How long what stands on a card can be: the words of a search are shorter, a whole address may not be."""

Kind = Literal["search", "page", "pages"]
"""What a card about the web asks for."""


class SearchQuestion(BaseModel):
    """A search, or a page, that waits for your press."""

    id: str = Field(description="The question, as the answer names it.")
    kind: Kind = Field(
        default="search",
        description="What the press allows: `search` a search for these words, `pages` the same and to open what it "
        "finds, `page` to open this address.",
    )
    words: str = Field(
        min_length=1,
        max_length=MOST_ASKED,
        description="Exactly what it would search for, or the address it would open.",
    )
    goes_to: str = Field(description="Who gets these words.")
    asked_at: AwareDatetime = Field(description="When it asked, in UTC.")


class Searched(BaseModel):
    """One search of a Heinzel, without anything it found."""

    words: str = Field(description="Exactly what it searched for.")
    goes_to: str = Field(description="Who searched, and so got these words.")
    found: int = Field(default=0, ge=0, description="How many results came back.")
    why: str = Field(default="", description="Why nothing came back, in hz's words; empty when it worked.")
    instead: str = Field(
        default="", description="Why your search service did not do it, when the Heinzel's own AI did; else empty."
    )
    read: int = Field(default=0, ge=0, description="How many of the pages it opened.")
    at: AwareDatetime | None = Field(default=None, description="When it was made, in UTC.")


class PageRead(BaseModel):
    """One address a Heinzel opened in the web, without anything that stands there."""

    address: str = Field(description="The address it read, after all redirects.")
    why: str = Field(default="", description="Why it was not read, in hz's words; empty when it was.")
    saved: str = Field(default="", description="The name of the file it was saved as in Files; empty for none.")
    at: AwareDatetime | None = Field(default=None, description="When it was opened, in UTC.")


class TurnSearches(BaseModel):
    """What one answer of a Heinzel looked up in the web."""

    turn_id: str = Field(description="The turn that made the answer.")
    searched: list[Searched] = Field(description="Its searches, in their order.")
    read: list[PageRead] = Field(default_factory=list[PageRead], description="The addresses it opened, in their order.")


class HeinzelSearches(BaseModel):
    """What a Heinzel searched for in the web, and what it asks you to allow."""

    session_id: SessionId = Field(description="The Heinzel.")
    question: SearchQuestion | None = Field(description="The search that waits for your press; null when none does.")
    turns: list[TurnSearches] = Field(description="What its newest answers searched for, oldest first.")


class SearchTried(BaseModel):
    """How one try of the key went; nothing that the search found."""

    works: bool = Field(description="Whether the service searched with your key.")
    says: str = Field(description="How it went, in hz's own words.")


class SearchStanding(BaseModel):
    """Who searches the web for your Heinzels, and how much is left this month."""

    service: str = Field(
        description="The search service hz asks first, such as Brave Search; empty when there is none."
    )
    key: Literal["kept", "missing", "not-needed"] | None = Field(
        description="Whether its key is in your keychain; null when there is no service."
    )
    key_page: str = Field(description="The page where you get a key; empty when it needs none.")
    says: str = Field(description="How it stands, in one sentence.")
    used: int = Field(ge=0, description="How often hz asked it this month on this computer.")
    month_max: int = Field(ge=0, description="How often hz may, before it stops until next month.")
    left: int = Field(ge=0, description="How many searches are left this month.")
    usd_each: float = Field(ge=0, description="What one search costs, in US dollars.")
