"""A web page a Heinzel wants to be woken for, and what about it, as its schedule keeps it (ADR 0258).

Records and words only, no effects. The address is kept in its one form, so a card and a line show the very page hz
looks at. What a tool is told of a page is here too, so that the tool of the schedule stays small.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._said_language",
]

from typing import TYPE_CHECKING, Annotated, Final, Literal, get_args

from pydantic import ConfigDict, Field, model_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_models import OneLine
from heinzel.modules.heinzel._page_address import PageAddress, page_address, site_words
from heinzel.modules.heinzel._said_language import quotation
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

PageTurns = Literal["changed", "says", "says_not", "down", "up"]
"""What about a page can wake a Heinzel; a closed list, and hz tells each of them without an AI."""
PAGE_EVERY: Final = 15
"""How many minutes lie between two looks at one page at least."""
PAGE_FIELDS: Final[frozenset[str]] = frozenset({"page", "page_is", "page_says"})
_BY_WORDS: Final = frozenset({"says", "says_not"})
_MOST_WORDS: Final = 80
_IN_WORDS: Final[dict[PageTurns, tuple[str, str]]] = {
    "changed": ("when {site} changes", "wenn sich {site} ändert"),
    "says": ("when {site} says {words}", "wenn auf {site} {words} steht"),
    "says_not": ("when {site} no longer says {words}", "wenn auf {site} nicht mehr {words} steht"),
    "down": ("when {site} is down", "wenn {site} nicht mehr antwortet"),
    "up": ("when {site} is there again", "wenn {site} wieder antwortet"),
}
"""In English and in German."""


class OwnPage(BaseModel):
    """A page hz looks at by itself, and what must turn so before the Heinzel wakes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    address: PageAddress = Field(description="The page; anybody can read it without a sign-in.")
    turns: PageTurns = Field(
        default="changed",
        description="What wakes the Heinzel: any word is `changed`; it `says`, or `says_not` any more, the words; it "
        "is `down`; or it is `up` again.",
    )
    words: Annotated[str, OneLine] = Field(
        default="", max_length=_MOST_WORDS, description="With `says` and `says_not`: the words, large or small."
    )

    @model_validator(mode="after")
    def words_where_they_count(self) -> "OwnPage":
        """Words stand where something is held against them, and nowhere else.

        Raises:
            ValueError: If they are missing, or stand where nobody reads them.
        """
        if (self.turns in _BY_WORDS) != bool(self.words.strip()):
            msg = "says and says_not go with the words to look for, and nothing else does"
            raise ValueError(msg)
        return self


def page_of(when: object) -> OwnPage | None:
    """The page of an entry's times; an hz that has replaced its files while it runs holds times without it."""
    return getattr(when, "page", None)


def watches(when: object) -> bool:
    """Whether hz looks at each of these times whether something has turned so, and wakes nobody else."""
    return getattr(when, "it_is", None) is not None or page_of(when) is not None


def page_words(page: OwnPage, language: str = "") -> str:
    """“when larch-garden.org says “sold out””."""
    line = _IN_WORDS[page.turns][language == "German"]
    return line.format(site=site_words(page.address), words=quotation(language, page.words))


def with_times(page: OwnPage, times: str, language: str = "") -> str:
    """The same with the times hz looks, which are in `language` already."""
    times = " ".join(times.replace("from 00:00 to 23:55", "").replace("von 00:00 bis 23:55", "").split())
    return f"{page_words(page, language)}, {'nachgesehen' if language == 'German' else 'looked at'} {times}"


class PageWish(BaseModel):
    """What the tool of its schedule takes about a page."""

    page: str | None = Field(default=None, max_length=500)
    page_is: PageTurns | None = None
    page_says: Annotated[str, OneLine] | None = Field(default=None, max_length=_MOST_WORDS)

    def watched(self, before: OwnPage | None) -> OwnPage | None:
        """The page it names, on top of the one `before`; None for none.

        Raises:
            HeinzelError: If the address is none hz looks at, or the words to look for are missing.
        """
        if self.page is None and self.page_is is None and self.page_says is None:
            return before
        if self.page is not None and not self.page.strip():
            return None
        if self.page is None and before is None:
            msg = "Say which page: its address goes into page"
            raise HeinzelError(msg)
        try:
            address = page_address(self.page) if self.page is not None else before.address if before else ""
        except ValueError as exc:
            msg = f"Not kept: {exc}"
            raise HeinzelError(msg) from exc
        turns = self.page_is or ("says" if self.page_says else before.turns if before is not None else "changed")
        words = (self.page_says or (before.words if before else "")).strip()
        if turns in _BY_WORDS and not words:
            msg = f"With page_is {turns} say the words to look for in page_says"
            raise HeinzelError(msg)
        return OwnPage(address=address, turns=turns, words=words if turns in _BY_WORDS else "")


def page_schema() -> "dict[str, JsonValue]":
    """How the model sees these fields."""
    return {
        "page": {
            "type": "string",
            "description": "A public web page hz looks at by itself, without you, and wakes you only when page_is "
            "comes true. Its address as your person wrote it; never one behind a sign-in or in the home network. "
            f"every_minutes or at say when hz looks: every {PAGE_EVERY} minutes at most, and that is so without them. "
            "Empty: no page any more.",
        },
        "page_is": {
            "type": "string",
            "enum": list(get_args(PageTurns)),
            "description": "With page: changed, any word is different; says, page_says stands there now; says_not, it "
            "no longer does (“tell me when it is not sold out any more”); down; up, it is there again.",
        },
        "page_says": {
            "type": "string",
            "maxLength": _MOST_WORDS,
            "description": "With says and says_not: the few words, exactly as the page writes them.",
        },
    }


__all__ = [
    "PAGE_EVERY",
    "PAGE_FIELDS",
    "OwnPage",
    "PageTurns",
    "PageWish",
    "page_of",
    "page_schema",
    "page_words",
    "watches",
    "with_times",
]
