"""What hz keeps of an answer from the map online: a town, checked, and what it was asked for (ADR 0251).

Anybody may write on that map. So a name counts only when it looks like one: Latin letters as in hz's own list, short,
with no digit, link or markup in it. The checks hold again when hz reads its own file.
"""

__lazy_modules__ = ["heinzel.modules.system.place._towns"]

import re
import unicodedata
from typing import Annotated, Final

from pydantic import AfterValidator, AwareDatetime, ConfigDict, Field

from heinzel.modules.system.place._towns import plain
from heinzel.spec._model import BaseModel
from heinzel.spec._place import kilometres

CREDIT: Final = "© OpenStreetMap contributors"
"""What stands wherever a name from there is shown."""
SAME_KM: Final = 2.0
"""Up to here from the point that was asked its answer still holds, so that nobody on the move is asked about twice."""
LONGEST: Final = 60
"""Letters a name has at most."""
_WORDS: Final = 8
_BESIDE_LETTERS: Final = frozenset(" -'()\N{RIGHT SINGLE QUOTATION MARK}\N{MODIFIER LETTER TURNED COMMA}.")
_LINK: Final = re.compile(r"\.\S")
"""A dot with something behind it, as in the address of a site."""

type Point = tuple[float, float]
type Question = str | Point
"""A name somebody typed, or latitude and longitude with two decimals."""


def looks_like_a_name(text: str) -> bool:
    """Whether this can be the name of a town, a region or a country, and holds no link and no markup."""
    if not 0 < len(text) <= LONGEST or len(text.split()) > _WORDS or text != text.strip() or _LINK.search(text):
        return False
    letters = [sign for sign in text if sign not in _BESIDE_LETTERS]
    return bool(letters) and all(sign.isalpha() and "LATIN" in unicodedata.name(sign, "") for sign in letters)


def _named(text: str) -> str:
    text = unicodedata.normalize("NFC", text)  # accents may come as signs of their own
    if not looks_like_a_name(text):
        msg = "no name of a town"
        raise ValueError(msg)
    return text


def _or_nothing(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return text if looks_like_a_name(text) else ""


class OnlineTown(BaseModel):
    """A town as the service online names it."""

    model_config = ConfigDict(frozen=True, extra="ignore", allow_inf_nan=False, strict=True)

    name: Annotated[str, AfterValidator(_named)]
    region: Annotated[str, AfterValidator(_or_nothing)] = ""
    country: Annotated[str, AfterValidator(_or_nothing)] = ""
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    @property
    def point(self) -> Point:
        """Its middle."""
        return self.latitude, self.longitude


class Answer(BaseModel):
    """What the service said to one question; no town means that it knows none."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    at: AwareDatetime
    point: tuple[float, float] | None = None
    """The point that was asked; none for a name."""
    town: OnlineTown | None = None

    def holds_at(self, point: Point) -> bool:
        """Whether it is about this point too."""
        return self.point is not None and kilometres(self.point, point) <= SAME_KM


def may_be_asked(words: str) -> bool:
    """Whether what somebody typed may leave as the name of a town: short, and without a digit, as an address has it."""
    named = 1 < len(words) <= LONGEST and any(sign.isalpha() for sign in words)
    return named and all(sign.isprintable() and not sign.isdigit() for sign in words)


def key_of(words: str) -> str:
    """One name, however it was typed."""
    return " ".join(plain(words).split())
