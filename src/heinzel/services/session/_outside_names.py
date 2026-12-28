"""What an outside agent on this computer is called, and the key that its tasks and rights stand under (ADR 0247).

The name stands between quotation marks in what hz says. So it has none itself: it could end the quotation with one and
go on in hz's voice. At first hz kept a name as it came, marks and all. What was written down then is read under the
name as it is now: else an agent the person sent away would be let in again, and would not find its tasks.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
import unicodedata
from typing import Final

_HERE: Final = "here:"
"""What the key of an agent on this computer begins with; the name of a token is the person's own word."""
_QUOTATION: Final = frozenset({"Pi", "Pf"})
"""The categories Unicode has for quotation marks that open and close; many others stand elsewhere."""
_MORE: Final = re.compile(
    '["\u00a8\u02ba\u02dd\u02ee\u02f5\u02f6\u05f4\u201a\u201e\u2033\u2034\u2036\u2037\u2057\u275b-\u2760\u276e\u276f'
    "\u2e42\u3003\u300a-\u300f\u301d-\u301f\ufe3d\ufe3e\ufe41-\ufe44\uff02\uff62\uff63\U0001f676-\U0001f678]"
)
"""What else is one or looks like one: straight and low ones, primes, corner brackets, ornaments, the ditto mark."""
_SIMPLE: Final = "['`\u00b4\u02b9\u02bb-\u02bd\u02ca\u02cb\u055a\u05f3\u2019\u2032\u2035\ua78c\uff07\uff40]"
_NO_APOSTROPHE: Final = re.compile(rf"(?<!\w){_SIMPLE}|{_SIMPLE}(?!\w)")
"""A simple mark is an apostrophe only inside a word; elsewhere it closes something, and two look like a double one."""
_ON_NOTHING: Final = re.compile("(?<![^ ])[\u0308\u030b\u030e\u030f]+")
"""Two strokes that belong above a letter, and have none."""


def without_quotation_marks(name: str) -> str:
    """The name on one line, with no sign that looks like a quotation mark; an apostrophe inside a word stays.

    What one look takes away can leave a mark at the end of a word, so it looks until nothing changes: a name that
    was cleaned stays the same when it is read again.
    """
    while (cleaned := _cleaned(name)) != name:
        name = cleaned
    return name


def _cleaned(name: str) -> str:
    plain = "".join(each if each.isprintable() else " " for each in name)
    plain = "".join(each for each in _MORE.sub("", plain) if each == "\u2019" or not _is_quotation(each))
    return " ".join(_ON_NOTHING.sub("", _NO_APOSTROPHE.sub("", plain)).split())


def _is_quotation(sign: str) -> bool:
    return unicodedata.category(sign) in _QUOTATION


def as_now(key: str, name: str) -> tuple[str, str]:
    """The key and the name of an agent in a record, as hz would give them today."""
    plain = without_quotation_marks(key.removeprefix(_HERE)) if key.startswith(_HERE) else ""
    return (f"{_HERE}{plain}", plain) if plain else (key, name)


__all__ = ["as_now", "without_quotation_marks"]
